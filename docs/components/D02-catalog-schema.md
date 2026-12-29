# D02 — Framework catalog

How Sextant learns what a library's API means. Written by people. Read by
[M04](M04-resolver.md).

A call instruction tells you that `RestTemplate.postForObject` was invoked. Nothing in the
bytecode says that this is an outbound HTTP POST whose URL is the first argument. **That
knowledge is per library, and it lives here as data.**

The rule this document exists to enforce: **there is no `if spring … else if micronaut`
anywhere in Sextant.** Engines are generic interpreters; frameworks are catalog files.

---

## 1. A catalog file

```yaml
id: spring-resttemplate
displayName: Spring RestTemplate
style: single_call
protocol: http
direction: outbound

detect:
  coordinates: ["org.springframework:spring-web"]

requires: [call_site, string_constants]

matches:
  owner: org.springframework.web.client.RestTemplate
  methods:
    - { name: postForObject, http_method: POST, url_arg: 0, body_arg: 1, response_arg: 2 }
    - { name: getForObject,  http_method: GET,  url_arg: 0, response_arg: 1 }
```

| Field | Meaning |
|---|---|
| `id` | Stable. Appears in `evidence` and in skip reports. |
| `style` | Which engine interprets `matches`. Required with `matches`; a **declaration-only** file (amended 2026-11-17) carries neither and instead requires `id`, `detect` and a `config_model`, and no engine runs it |
| `protocol`, `direction`, `format` | From [D00](D00-fact-schema.md)'s closed sets. **Defaults** — a match may resolve them differently, see §2c. Omitted only by a NON-WIRE style, below |
| `detect` | Coordinates that make this catalog's framework rule applicable to a module, plus `required`, `satisfied_by` and `superseded_by`. **Read since Phase 2O Task 6 — by two styles, and by any catalog setting `detect.required`; `superseded_by` is read for every catalog that declares it** — see below |
| `measured` | The artifact(s) and version(s) this catalog's rule was verified against, and the probe that verified it — §1a |
| `slice` | The part of its framework's surface this catalog does NOT read, named method by method with the reason — §1e. Optional; a catalog with none claims its framework entire |
| `requires` | Capabilities — scanner-declared or pipeline-declared (below). **If unmet, the catalog does not run and the skip is reported.** |
| `dispatcher` | What serves an inbound catalog's rows inside the module's server, and so which configured path prefixes reach them — §1h. Optional; a catalog naming none takes no configured prefix |
| `matches` | Style-specific |

**`protocol` and `direction` are omitted by a NON-WIRE style, and their absence is a claim**
(Phase 2O design §4, Task 8). Every style before that phase derives into `endpoints`, whose
identity IS `(protocol, direction, method, path)`, so a catalog omitting either is a broken
file. The two non-wire styles — `scheduled_work` and `error_advice` — derive into tables
with no such columns: work started on a clock speaks no protocol, and an exception handler
is not a boundary anyone can address. Writing one of [D00](D00-fact-schema.md)'s protocols
on those catalogs to satisfy a required field would put a wire claim in a shipped file that
nothing reads and every reader believes, which is §5.3's failure introduced deliberately.

So the loader accepts the two keys as absent, **and refuses a value outside the closed set
either way** — a typo is not an absence, and `protocol: htp` must never be read as "no wire
identity". Which styles need one is checked in `application/resolve/passes/endpoints.py`, the one
module that knows: it refuses a wire style declaring neither and a non-wire style declaring
either, naming the file in both messages. That is the same split this document already makes
for `style` itself, and for the same reason — the loader may not import the layer that knows
what an engine does.

**Every type name a catalog writes — `owner`, `fqn`, `type` — is dotted**
(`reactor.core.publisher.Mono`), never the SCIP symbol form the fact stream uses
(`reactor/core/publisher/Mono#`). The dotted notation is sugar for the JVM symbol scheme
specifically: the conversion (`domain/symbols.type_descriptor`) becomes scheme-aware when
the first non-JVM catalog arrives, so this notation is documented as JVM sugar now rather
than ossifying as a universal one.

**Twenty-six type-name keys may name a LIST of dotted types instead of one** (§3.1). A list
means ONE library or annotation reachable under more than one name — held by its interface
(`JmsOperations` beside `JmsTemplate`, `RestOperations` beside `RestTemplate`), or under an
older package. A call site's owner is the DECLARED type, so a codebase writing the interface
produced a call site the catalog did not name and derived nothing at all, silently.

It does **not** mean two libraries: a `javax`/`jakarta` pair is two jars at two versions
needing two measurements and stays two catalogs (§3.3). Every name in a list must be measured
against the library's own bytecode before it is written — `scripts/probes/cp10_catalog_descriptors`
checks each alternate separately, because an interface declaring a SUBSET of the class's
methods would match some call sites and miss the rest.

The keys, by the engine that reads them:

| engine | keys |
|---|---|
| `single_call` | `matches.owner`, `matches.methods[].path_from_argument_type.annotation` |
| `fluent` | `matches.roots[].owner`, `matches.steps[].owner` |
| `annotation_driven` | `matches.type_annotation`, `mapping.prefix_annotation`, `reply.annotation` |
| `interface_implementation` | `matches.interface`, `registration.owner` |
| `injected_client` | `field_annotation` |
| `scheduled_work` | `annotation`, `container` |
| `scheduled_chain` | `matches.roots[].owner`, `matches.steps[].owner` (the chain walk's, and so `for_job[].owner`, `job_identity_step.owner` and `job_root.owner`), `literal_expression.owner`, `pairing[].owner`, `job_key[].owner` |
| `error_advice` | `handler_annotation`, `status_annotation` |
| `supertype_dispatch` | `matches.supertype` |
| `derived_resource` | `no_repository_bean`, `resource_annotation`, `member_annotation` |
| `config_join` | `when.implements`, `rule.annotation` |
| `combinator` | `media_values.owner` |

**`identity_marker` and `supertype_marker` are NOT in this list**, though F2 §3.1 named them.
Neither holds a type name: each is a mapping of CALL specs
(`service_name_call: {owner, method}`), and the type name sits one level down under that
`owner`. Widening the key itself would be widening a mapping. The nested `owner` is a
candidate, and no shipped catalog needs one — the two that declare these keys name gRPC's own
descriptor classes, which have no second spelling.

Nineteen of these are F2 §3.1's own list. Two are not, and the design missed both:
`matches.steps[].owner`, widened because it sits in the same file and the same shape as
`matches.roots[].owner` and leaving one of a pair scalar would have been the inconsistency;
and `matches.methods[].path_from_argument_type.annotation`, which is what let
`spring-ws-template.yml` name both JAXB spellings rather than needing a twin catalog (W12).

The scalar form stays valid and is what almost every shipped catalog writes; this is a
widening, not a migration. `application/resolve/shapes/rooting.catalog_symbols` is the one
place that reads either form, and it refuses anything else — a mapping, a number, an empty
list — naming the file and the key. Where a widened value reaches a consumer, the variable is
PLURAL (`owners`, `handler_fqns`): the rename is what makes a consumer still comparing with
`==` fail loudly instead of comparing a string against a tuple and matching nothing.

### 1b-i. `registration.started_by` — construction is not subscription (`OI-64`)

An `interface_implementation` catalog may declare an ordered chain of calls that must
FOLLOW its registration before the registration is a boundary at all. Each step is
`{owner, method}`, linked to the previous by receiver-to-result within one method.

`google-pubsub-subscriber.yml` is why it exists. It derived a live inbound endpoint from
`Subscriber.newBuilder(subscription, receiver).build()` — construction, which subscribes
to nothing: `Subscriber` is an ordinary start/stop service and delivers no message until
`startAsync()` runs (measured, `scripts/probes/oi64_subscriber_activation.md`). Our own
acceptance fixture built two subscribers, started neither, and had both published as
endpoints the test suite asserted were correct.

**Absent, the style is unchanged**: the registration alone is the evidence, which is
right for a framework whose registration call IS the subscription. The key is opt-in
per catalog because that is a property of the framework, not of the style.

**Three outcomes, not two**, because chain reconstruction is within-method only (D00 §5):

- the chain completes in the same method → a row;
- it does not, and the built object is the method's RETURN type → a
  `registration_activation` open question. A factory that builds and hands back is
  ordinary code whose caller may start it, and answering "no boundary" would trade a
  fabricated row for a silent false negative;
- it does not, and nothing leaves the method → silence. Nobody can start it, so it is
  provably not a boundary (GUIDELINES §8: here the absence genuinely is unambiguous).

### 1e. `slice` — what a catalog does not read (F2 §3.8)

**Catalog presence used to mean completeness, and it never was.** `spring-jms-template`
reads ONE of the 37 methods `JmsTemplate` declares; `aws-sqs-sdk` reads one of
`SqsClient`'s 29 and none of `SqsAsyncClient`'s 28, so an SDK-level SQS consumer is
invisible; `spring-webflux-router` reads **none** of `RouterFunctions$Builder`'s 20, so
the builder DSL — the reference documentation's recommended Java shape since Spring 5.2
— derives nothing at all. None of those files said so, and a consumer reading the
catalog list saw "JMS: supported", "SQS: supported", "WebFlux routing: supported".

`slice.outside` is a list of `{owner, methods, why}`. All three are required, and `why`
is load-bearing rather than decorative: *"this is not a boundary"* and *"this is a
boundary we do not model"* are different claims, and a reader deciding whether a
catalog covers their code needs to know which one they are being told.

**It is checked, not merely written.** `scripts/probes/w19_catalog_surface/run.sh`
enumerates each owner's declared methods out of the jar's own bytecode, cross-references
the catalog as LOADED, and emits every unread method that can address a wire — by taking
a name at argument 0, or by taking a request object the way the AWS SDK does.
`tests/architecture/test_catalog_slice_coverage.py` requires every one of those to
appear in `slice.outside`, and requires the reverse too: an entry naming a method the
enumeration does not list is stale. So a framework release that adds an addressable
method fails the audit **once the probe is re-run and its table pasted back** — the same
arrangement `cp10_catalog_descriptors.md` uses, and the same limit: `scripts/check.sh`
does not resolve jars, so nothing re-reads bytecode on its own. The audit holds the
catalog to the last measurement, not to the current release.

**What the audit cannot check is whether the reason is RIGHT.** Only a reader can tell
whether "not a boundary" was the honest answer. What it holds is that a choice was made,
in the file, for every method — and that the distance between what a catalog claims and
what it reads cannot grow silently.

**`detect.coordinates` is read, and it gates SOME catalogs rather than the whole catalog
set** (Phase 2O Task 6, ruling R9; before it, every shipped catalog declared the key and the
loader ignored it). The value is on the `Catalog` model, and
`application/resolve/base/dependencies.py` applies it to the styles whose framework rule is
CONDITIONAL on the library being present — today `derived_resource` and `config_join`. Most
catalogs need no such gate: their evidence NAMES the framework (an annotation only it
defines, a call to a type only it ships), so the dependency is implied by the match itself.
`derived_resource` is the opposite case — a repository interface mentions no HTTP anywhere
— so without the antecedent there is no consequent to derive. *This paragraph said "ONE
style … today `derived_resource` alone" after `config_join` had joined the set and again
after `detect.required` shipped; it is corrected here rather than left as a document a
reader would have to disbelieve (§5.3).*

**A coordinate is spelled as the module's build records it**: `groupId:artifactId` for a JVM
build, and for a Python one the distribution name as PEP 503 normalizes it (`fastapi`,
`sqlalchemy-utils`), which is how the Python detector writes `dependency_coordinates`. A
distribution name is accepted only where one of the catalog's `measured` rows names it as the
artifact the rule was read from, so a JVM catalog's group-less `spring-boot-starter-web` is
still the missing-group typo it looks like. Any other spelling is refused at load.

**`detect.required` (F2 §3.6) makes the coordinates a conjunct for ONE CATALOG whose style
is not gated.** Style was a proxy for "is this catalog's evidence enough to name its
framework", and `spring-stomp` / `spring-rsocket` are the pair where the proxy fails: both
claim `@MessageMapping`, and Spring's own two handlers scan for it with the identical
`@Controller` bean predicate, so no fact about the class separates them and the build is the
only discriminator there is. Setting it refuses to load without `detect.coordinates` — a
catalog requiring a dependency it does not name gates on nothing and derives nothing, which
is the silent-disable shape rather than a strict one.

**`detect.satisfied_by` names the annotations that answer the dependency question by
themselves**, and is refused without `detect.required` (it would describe a bypass of a gate
that is not there). The gate answers BEFORE any matching runs, so without this key an
annotation only one framework defines could never be the positive evidence §3.6 says it is:
a module whose build recorded no RSocket coordinate — the Maven FALLBACK case, where the
dependency set is the pom's and a starter's own transitives are not in it — derived nothing from a `@ConnectMapping` class
and asked nothing either. Declared per catalog rather than computed as "an annotation only
one catalog claims", because a rule that changes when an unrelated catalog is added is a
rule nobody can read off the file that states it.

**`detect.superseded_by` is `detect.coordinates`' negative twin** (B/C Task 10 fix round 1):
the coordinates whose presence in the module's recorded build means ANOTHER catalog is the
real implementation of THIS catalog's rule, so this one must not run there at all.

```yaml
detect:
  coordinates: ["jakarta.ws.rs:jakarta.ws.rs-api"]
  superseded_by: ["io.quarkus:quarkus-rest", "io.quarkus:quarkus-rest-jackson", …]
```

It exists because two catalogs can read the SAME evidence while their rules genuinely
differ, and D02 §5's own precedent for "two catalogs match one module" — "identical
identities meet the insert-if-absent guard and one row survives" — only holds where the two
catalogs' rules AGREE wherever they overlap (`spring-web.yml`/`spring-mvc.yml`, whose
`request_body` blocks are the same annotation and fallback). `jakarta-jaxrs.yml` and
`quarkus-rest.yml` are the case that breaks it: Quarkus REST implements the JAX-RS
specification with the specification's own `jakarta.ws.rs` annotation classes, so a Quarkus
module's resource methods satisfy BOTH catalogs' matches identically, and the two catalogs'
`request_body` rules (implicit bindings, excludes) genuinely disagree. The merge's
insert-if-absent guard has no notion of which catalog is more specific — only a filename
comparison — so letting both run would leave the WRONG catalog's rule governing a row on the
strength of alphabetical order rather than of which framework the module actually runs.

The framework's own fact settles it: on a module declaring one of Quarkus REST's own
server-side facet coordinates, Quarkus REST IS the JAX-RS implementation there, and Jersey's,
RESTEasy classic's and Helidon's own rules do not apply — so `jakarta-jaxrs.yml` (and
`javax-jaxrs.yml`, defensively) declare `detect.superseded_by` naming every one of
`quarkus-rest.yml`'s own coordinates, and refuse to run wherever the build records one of
them. **Refused unless the catalog also declares `detect.coordinates`** — the
`detect.satisfied_by`/`detect.required` precedent: a catalog that yields to something must
say what it is FOR, or the key describes a bypass of a gate that is not there.

**A superseded catalog is SKIPPED, visibly, through the exact same channel a missing
capability or an unmet dependency already uses** (`resolve/passes/endpoints.py`, the third gate,
after `unmet_dependency`) — `SkippedCatalog(catalog.id, ("superseded by <coordinate>",))` —
never a silent zero. The coordinate read is the SAME one `unmet_dependency` uses
(`declared_coordinates`, `resolve/base/dependencies.py`) rather than a second query, but **the
"could not tell" case resolves to the OPPOSITE consequence from the positive gate** — this is
a negative condition, not `detect.coordinates` restated with the sense flipped. A module
recording no module fact at all makes `unmet_dependency` SKIP the catalog it gates (a
dependency it cannot confirm is present is treated as absent); the same "could not tell" makes
`_superseded_by` return `None` and the catalog RUNS — a coordinate it cannot confirm is
present is never treated as present either, and a catalog is never refused by a question
nothing answered in either direction, which is what keeps every catalog's behaviour
unchanged on a workspace whose facts predate the module fact.

**A gated catalog that does not derive files a question rather than going quiet**, on
either failing branch of the gate: no module fact recorded, and coordinates recorded that
name none of the catalog's. The two are one finding, because where the set is a build
FILE's (`dependency_source: declared`) a dependency reaching a module only as another
artifact's own transitive is absent from it and cannot be told from real absence. The question is `handler_protocol`
([D01](D01-graph-schema.md) §7), it is filed only for classes the catalog's whole match —
`type_annotation` conjunct included — would have claimed and that nothing else derived a row
for, and where two catalogs ask it about one class the rows are folded into one question
carrying both wires as candidates.

The coordinates a module's build declares reach the workspace as [D00](D00-fact-schema.md)
§5's `module` fact (`dependency_coordinates`), with WHO answered beside them
(`dependency_source`). **Their REACH follows the answerer and is not smoothed over**: the
build tool's own resolved compile classpath, transitives included, where Gradle's init
script or Maven's `dependency:build-classpath` answered (spec `2026-10-21-maven-classpath-design.md`);
the POM's declared-and-inherited set where Maven could not be asked — `mvn` absent,
nothing built, or an offline refusal without `--allow-resolve` — which is labelled
`declared` with the reason. A gated catalog whose question cannot be
answered — no module fact recorded, or a starter arriving transitively on Maven — is
SKIPPED and reported, exactly as an unmet capability is. Making this a MODULE-WIDE
activation gate (the "active set" §12 describes) still waits on a resolved classpath under
both build systems: applied today it would deactivate a catalog like `spring-mvc.yml` on
any Maven module that declares only `spring-boot-starter-web`.

**`requires` is the mechanism that keeps degradation visible.** A catalog needing chain
reconstruction simply does not run against a scanner that lacks it, and
[M04](M04-resolver.md) reports which catalogs were skipped and why. Silently finding fewer
endpoints is the failure this prevents.

**Where the line falls, measured** (W47's review). *Fewer endpoints* is the test, and it is
not the same as *less detail on an endpoint*. Withhold a capability and re-resolve: a catalog
whose ROW COUNT changes has lost a boundary and declares the capability; one whose rows all
survive with a column NULL or an address `unresolved` has not, and declares nothing — a row
present and honestly unresolved is the answer this project prefers everywhere else.

`array_arguments` splits exactly there. `spring-stomp-endpoint.yml` declares it because
`addEndpoint("/a", "/b")` collapses into ONE boundary without it and a registered URL
disappears; `spring-mvc-router.yml`, `spring-webflux-router.yml` and `spring-websocket.yml`
read arrays too and declare nothing, because their row counts are unchanged and only a media
column or an address goes NULL.

**The convention in practice is wider than that rule, and saying so is the honest part.**
Thirty catalogs declare `string_constants`, and withholding it changes none of their row
counts — every row survives with a NULL address, which is a strictly worse degradation than
the media column the rule above declines to protect. So those thirty are recording *what this
catalog reads* rather than *what it cannot live without*. Both readings are defensible, the
estate holds both, and `docs/open-issues.md` `OI-78` carries the question — rather than one
reading being applied silently to the other's files, which is how a general rule stated in
either form gets it wrong.

**Capabilities are scanner-declared or pipeline-declared.** Every capability above is
scanner-declared — earned once, up front, by the scanner that produced a module's facts.
`resolved_config` ([D01](D01-graph-schema.md)) is the first pipeline-declared capability:
the pipeline adds it once [M04](M04-resolver.md)'s pass 2 has run, so a catalog naming it
in `requires` does not run — and is reported skipped, the same as any unmet scanner
capability — until that pass has produced it in this run. A config-less run therefore
skips such a catalog visibly, never silently, the guarantee `requires` already gives every
scanner capability above.

---

## 1a. `measured` — the version(s) a rule was verified against

A framework rule is version-scoped, and [GUIDELINES](../../GUIDELINES.md) §5.4 says a
verdict is bounded by what it measured. A catalog is a standing verdict, so it states its
bound:

```yaml
measured:
  - { artifact: org.springframework:spring-webmvc, versions: ["6.1.6", "6.2.15", "7.0.2", "7.0.9"],
      identity: reported, by: scripts/probes/cp11_sweep_round1.md }
```

| Key | Meaning |
|---|---|
| `artifact` | `groupId:artifactId` of the archive the rule was READ OUT OF |
| `versions` | Every version of that artifact the rule was verified against, as strings |
| `identity` | `reported` \| `assumed` — where the version STRING itself came from |
| `by` | The committed probe document that measured it, repository-relative |

**`artifact` is what was opened, not what the module declares.** It is often not the
coordinate `detect` names: `spring-web.yml`'s handler gate is `spring-webmvc`'s own
`isHandler` predicate, and filing the evidence against `spring-web` would name a jar
nobody read.

**`identity` exists because of CP-5.** That probe published eight observation cells under a
version header no process had reported. `reported` means the artifact or the running
process stated the version itself — a manifest's `Implementation-Version`, a
`pom.properties`, a Boot banner — and every probe harness aborts when that self-report
disagrees with the coordinate that resolved it. `assumed` means nothing in the archive
states one at all and the value is the coordinate: Retrofit's two rows are the only
`assumed` ones that ship, because the retrofit jar states a version nowhere. The
vocabulary is closed; a third value is a schema change (NFR-5).

**A version nobody measured is never written here.** A catalog whose rule no probe has
opened declares no block at all and is listed by name in
`tests/architecture/test_catalog_measurement_coverage.py`'s audit list (§8.3), with what it
is waiting on. Writing a plausible number instead is `A-Mi8`'s own defect — a catalog
naming a version because a sibling named two — and it is the failure this block exists to
end, not a shortcut it permits.

**Its consumer is that test**, which is why there is no `Catalog.measured` field: a value
carried into the domain and read by nothing is the `detect.coordinates` defect (§5.3), and
the runtime comparison this block eventually enables — a module's RESOLVED dependency
versions (`metadata.json`'s `module.dependencies`) against the versions its catalogs
measured — is not built. The test reads the shipped YAML, refuses a malformed row, and
refuses a version absent from the version-scope paragraph of the probe the row cites.

---

## 1b. `shape_model` — the payload-type blocks, declared once

Three of the blocks below describe a **payload type** rather than a framework boundary:
§2e's `nullability`, §2f's `serialization` and §2g's `known_types`. They are not framework
knowledge in the way `matches` is — which annotation renames a field is the serialiser's
answer, and the same answer for every framework using that serialiser — and they were
duplicated across **forty-two catalogs**.

The duplication was not cosmetic. Shape expansion (`derive_shapes`) is a GLOBAL,
insert-if-absent pass keyed on the type symbol alone, outside any catalog scoping: a
payload type an HTTP endpoint and a Kafka listener both reach is described once, by
whichever catalog reached it first, and catalogs are read in filename order. **Two copies
that disagree do not produce two answers; they produce one answer chosen by a filename.**
`A-C3` is that live — `{type: java.lang.Void, wire: ""}` in thirty-three catalogs and
absent from nine, so `ResponseEntity<Void>` published an `object` response shape.

So a catalog names a model instead of carrying a copy:

```yaml
shape_model: json
```

and the model is a file in `catalogs/shape-models/`, holding exactly those three blocks
plus an `id`:

```yaml
id: json
serialization: { … }
nullability: { … }
known_types: [ … ]
```

**A shape model is not a catalog.** It declares no `style`, no `matches`, no `protocol`
and no boundary; no engine runs it, and it derives no rows. It lives in a subdirectory for
that reason — thirteen places glob `catalogs/*.yml` expecting every hit to be a catalog,
and none of them has to learn an exception. The two places that DO read the subdirectory
say so where they read it: `api.module_identity.catalog_hash`, so an edit to the model changes the
analysis identity exactly as an edit to a catalog does, and
`tests/architecture/test_known_types_mirror_the_projection.py`, so the wire-type table is
still checked against the extractor's own projection.

**A catalog takes the model or declares its own, never both.** The loader refuses a file
that names a model and declares one of the three beside it, and
`tests/architecture/test_shape_model_is_declared_once.py` refuses a shipped catalog that
declares one with no model named — its allowlist is EMPTY. Between them the two close both
routes back to a private copy. A catalog whose payload-type knowledge genuinely differs
adds a SECOND model and names that; a private copy is `A-C3` waiting for a different
symbol.

**A second model ships for Python: `pydantic.yml`** (plan 2026-11-08-python-fastapi-inbound
N12, N13), which `fastapi.yml` names. Its naming is read off the CALL that made a field's
class-body value rather than off an annotation (§2f's call-read keys), and its `known_types`
carry pydantic's JSON mode and mirror the Python projection's collections (§2g). The loader
checks every shape model's keys (`shape_model_check.check_shape_model`): an unknown key, or a key of
§2f/§2g in another form, is refused naming the file.

**A shape model may also declare `wrappers`** (§2a): a serialiser's envelope (pydantic's
`SkipJsonSchema[X]`, which writes the `X` it holds) is the serialiser's knowledge, so every
catalog naming the model unwraps it, after the catalog's own envelopes (task 9 re-review R2-9).

**This is what makes a Jackson 2 / Jackson 3 split tractable** (Stage 6). `@JsonProperty`
kept its exact FQN across the split, so the two cannot be told apart by annotation
spelling — but `tools.jackson.core:jackson-databind` and
`com.fasterxml.jackson.core:jackson-databind` are different coordinates. On the catalog
estate that is one new file in `shape-models/` rather than eighty-four edited blocks.
**It is not by itself a two-file change**: choosing between two models per module is a
selection rule that does not exist, and nothing here pretends otherwise.

## 1c. `bean_model` — the dependency-injection vocabulary, declared once

A second kind of knowledge that is not a framework boundary and not a payload type: **how
the container names a bean and how a parameter asks for one** (spec 2026-09-21 §3a). Which
annotation declares a factory method, which of its attributes name the bean, which
annotation on a parameter names the one it wants, and which erased types are CHANNEL
references the container never resolves by type. `resolve/base/beans.py` reads these as data and
spells none of them, for the reason the shape models exist: a second container — a .NET DI
registration, Micronaut's `@Factory`/`@Named` — is a second file in `catalogs/bean-models/`,
not a second fold.

```yaml
bean_model: spring
```

names a file in `catalogs/bean-models/` holding, for the dependency-injection vocabulary
(the registration keys follow below):

```yaml
id: spring
declaring_annotation: org.springframework.context.annotation.Bean
name_attrs: [name, value]                    # either present names the bean; else the method name
qualifier_annotation: org.springframework.beans.factory.annotation.Qualifier
primary_annotation: org.springframework.context.annotation.Primary   # the preferred one of several of a type
channel_types:                               # exact membership — the channel INTERFACES
  - org.springframework.messaging.MessageChannel
  - org.springframework.messaging.SubscribableChannel
  - org.springframework.messaging.PollableChannel
```

**The model also carries the container's REGISTRATION vocabulary** (spec
`2026-10-22-conditional-beans-design.md` §2a, §2c): which classes are beans, which
annotations Spring consults when it registers one, and how a bean is named. It is the
container's knowledge and not any one catalog's, so it sits beside `@Bean` and `@Qualifier`
and is read by ONE resolve pass (`resolve/passes/bean_conditions.py`) for every bean, naming no
framework in code. The keys, all in `catalogs/bean-models/spring.yml` but the last (CDI's,
in `catalogs/bean-models/cdi.yml`), each with the probe that read the framework's rule off its
jar (`by:`):

| Key | Holds | Probe |
|---|---|---|
| `stereotypes` | the annotations component scanning registers a class under (eight: `@Component`, `@Service`, `@Repository`, `@Controller`, `@RestController`, `@Configuration`, `@ControllerAdvice`, `@RestControllerAdvice`); each reaches `@Component` itself or through the annotation it is built on. An annotation built on one of them (module-local, or a dependency's whose header was read) counts too | CP-44 row 5 |
| `configuration_annotation` | the annotation making a class a configuration class: a skipped one registers none of its `@Bean`s | CP-44 row 4 |
| `stereotype_name_attrs` | for each stereotype, the attribute that names the bean — `value` on six, `name` on the two advice annotations, whose `value` aliases `basePackages`. A scanned class naming none is called by its simple name uncapitalised | CP-44 row 6 |
| `conditions` | `profile: {annotation, expressions, by}`, `property: {annotation, prefix, names, having_value, match_if_missing, by}` and `other: {annotations, by}` — the conditions evaluated against configuration, and the ones the analysis names and never evaluates (`@Conditional` and the autoconfigure conditions) | CP-42, CP-43 |
| `presence` | `@ConditionalOnMissingBean` / `@ConditionalOnBean`: `missing`, `present`, `type_attrs` (`value` and `type`, one set), `name_attrs`, `annotation_attrs` (a separate criterion), `order_reason` (what a loop holding a `missing` condition says), `present_cycle_reason` (what a loop of `present` conditions alone says) | CP-44 rows 1-3 |
| `qualifier_meta_annotations` | the annotations that make another annotation a QUALIFIER (JSR-330's `@Qualifier`, Jakarta and javax). Read by the dispatch registration reader: an observer whose event parameter also carries a qualifier is kept with no key (§2m). Declared in `catalogs/bean-models/cdi.yml`, which the two CDI event catalogs name; a non-empty list of names, refused at load otherwise | CDI's observer resolution (stated, not probed: CP-59 bounds it) |
| `injection` | how the container matches a parameter to a recipe (spec 2026-11-05 di-recipe-hop §2c): `exact_key` — Dagger's key, the qualifier annotation with all its attributes plus the full type with its type arguments, an unqualified parameter matching an unqualified recipe only, no name rung and no primary; or `candidates` — Spring's ladder (`qualifier_annotation`, the only bean of the type, `primary_annotation`, the name). Required on a model that declares `declaring_annotation`. The ladder keys are required for `candidates` only; `exact_key` requires `qualifier_meta_annotations`. Refused at load otherwise | Dagger: measured on a kapt probe (investigation `oi-304-investigation.md` §2); Spring: CP-27 row 15 |
| `injection: names_recipe` | the third mode (plan 2026-11-08-python-fastapi-inbound N5): a parameter NAMES its recipe, the value a marker call is handed, so there is no key and no candidate. `recipe_calls: [{owner, method, arg}, …]` names the calls (`owner` dotted, `method` as a call site spells it, `<init>` for a construction) and the argument holding the recipe (a position, `{keyword: name}` or `{arg: N, keyword: name}`); a call handed none, or `None`, makes the parameter's written type the recipe. The value walk reads it at walk time (`Parameters.parameter`, ruling R14): the parameter's markers (`parameter_markers`) name the call — the last in its `Annotated` metadata on each path, else its default's — and the recipe, read by the call reader, is called by the call-of-a-value rules: a function's returns (a generator's yields, D00 §5), a class's construction, an instance's class `__call__` return. That is one more path BESIDE the parameter's callers in the module, never before them (a direct call passing an argument stays its own path), and with no caller the only one. The recipe's own parameters are filled the same way. Declares no `declaring_annotation`; refused at load otherwise. In `catalogs/bean-models/fastapi.yml` (`Depends`, `Security`) | FastAPI 0.162.0 `dependencies/utils.py` (`analyze_param`, `solve_dependencies`) |
| `multibinding_annotations` | the annotations that make a recipe add to a collection (`@IntoSet`, `@IntoMap`, `@ElementsIntoSet`). Such a recipe is never a candidate for `T` itself. In `catalogs/bean-models/dagger.yml` | Dagger's multibinding rule (stated) |
| `injecting_annotations` | the annotations marking a constructor whose parameters the container fills (`javax.inject.Inject`, `jakarta.inject.Inject`). In `catalogs/bean-models/dagger.yml` | JSR-330 (stated) |
| `interface_registrations` | a list of `{supertypes, annotation, excluded_by, by}`: an interface assignable to a listed supertype, or carrying `annotation` (itself, a meta-annotation, or an interface it extends), and not carrying `excluded_by` itself, is a bean the framework implements at run time (Spring Data repositories) | CP-46 |

The loader (`bean_model_check.check_bean_model`) refuses a malformed block, naming the file
(`loading model <file>: …`); the pass does not validate. **Every Spring catalog names
`bean_model: spring`**: the vocabulary is the container's, so a catalog whose
`detect.coordinates` names an `org.springframework` artifact, whatever it reads, carries the
line, and `tests/architecture/test_catalog_bean_model.py` fails the suite for one that does
not (44 catalogs). The pass reads the union of the models the module's catalogs name,
deduplicated by model id.

**Migration: `matches.mapping.conditions` is no longer read.** PR #61 declared a controller's
conditions on the two HTTP catalogs (`spring-web.yml`, `spring-mvc.yml`) as
`matches.mapping.conditions`; they moved here when the rule became every bean's. A repo-local
catalog that still carries that block is accepted and IGNORED — nothing reads it, and nothing
warns — so a module whose catalog declared its own condition annotation there must move it to
a bean model's `conditions`.

`bean_of(reference)` answers with the `@Bean` method that built the referenced value, or
`Unresolved(reason)`. The rungs depend on what is referenced. A **channel** reference (a
parameter whose erased type is in `channel_types`) resolves by `@Qualifier`, else by the
parameter's own NAME — when it is a declared bean's name or a channel name the channel index
knows (the container auto-creates a channel under any referenced name) — and never by type:
Spring Integration auto-registers `errorChannel` and `nullChannel`, both of every channel
interface, so the module's single `@Bean MessageChannel` is never the container's unique
candidate. Any **other** reference resolves by `@Qualifier`, else exactly one declared bean of
its erased type, else the one of several marked `@Primary` (the `primary_annotation` — two so
marked fail the injection and read `ambiguous`), else its name — the container's own candidate
order, cited on the model (CP-27 row 15; `@Priority` is not read, a boundary stated there). For
such a reference every rung weighs only the candidates of its type, as the container does: a
bean whose type is the parameter's or a subtype of it (the module's type facts and its
dependencies' class headers, `type_lattice.TypeLattice`). A bean whose hierarchy was not read to the
end may be a candidate, unless no unread type can reach the parameter's type: that type is the
module's own or a reactor sibling's (no dependency extends it), or it was read and the build tool
resolved the classpath (a type with no header is then the platform's, which extends nothing in a
jar or the module). A bean that may be a candidate: the `@Qualifier` rung keeps it (a qualifier
naming a bean that is not assignable fails the container's start), the type and name rungs choose
only a bean known to be of the type, and a lone such bean answers `unread`. A bean of a type known to be unrelated that
shares the name is never one (OI-304 Task 4). Two
candidates on any rung, or none, is `Unresolved`, never a guess; a
parameter compiled without names skips the name rung. The list is the INTERFACES the
framework's beans implement, with exact membership: a parameter declared as a concrete
channel class (`DirectChannel`) has no framework bean beside the module's own and IS unique
by type. The fold runs once per resolve through `workspace.once`, keyed on the model's
values, so two catalogs naming one model share it.

**Bean models are also read estate-wide, like `value-models/` (§1f).** The value walk asks
which value a parameter that the container fills receives (spec 2026-11-05 di-recipe-hop §2):
the value of the one recipe the container chooses for it. That is a fact about the module's
container, not about the catalog that asks, and one catalog cannot name `spring` and `dagger`
at once. So the loader hands every catalog every model by id (`Catalog.bean_models`), and the
walk reads all of them. A catalog's own `bean_model` keeps its uses as before: fluent's
`bean_via`, `scheduled_chain`, `bean_conditions` and the dispatch reader's qualifiers.
`catalogs/bean-models/dagger.yml` is named by no catalog; the walk is its reader. The walk
reads the recipes of the module and of the reactor siblings the detector scans with it, so a
key's uniqueness is decided over those together; a recipe in a jar the analysis does not scan is
not read. It answers a filled parameter with the returns of its one recipe, read in the recipe's own body
(a path step `<recipe> returns <n>`); with `unresolved`, reason `non_enumerable`, where the key
has several recipes in the module; and as before (callers, else `external`) where the module has
no recipe for it.

**A bean model is not a catalog**, for §1b's reasons and with §1b's mechanics: it declares
no `style`, no `matches` and no boundary; a catalog naming an id no file carries is refused
by file; `api.module_identity.catalog_hash` walks the directory so an edit changes the analysis identity.
The `fluent` engine's `bean_via` (§2) is its one consumer by name; a catalog spelling
`bean_via` with no `bean_model` is refused at load. The field ladder's missing bean rung —
the field-held `Publisher`/`WebClient`/`KafkaTemplate` boundaries in COVERAGE — is the named
follow-up (`OI-106`).

## 1d. `step_model` — a builder's members, classified once

The third: **the members of one builder type, classified**, where several catalogs walk the
same builder. Spring Integration's Java DSL flow definition has 34 public members (CP-27 row
2) and the Kafka, AMQP and Pub/Sub catalogs each walk a flow through them; three copies
would be `A-C3` with a different symbol.

```yaml
step_model: spring-integration
```

names a file in `catalogs/step-models/` holding an `id`, a `steps:` list in the `fluent`
style's own step grammar (every entry with an `owner`, and `descriptor:` where a name has
overloads) and, optionally, one `undeclared_steps:` block. **The loader MERGES them into the
catalog's `matches`** — the UNION, the model's steps appended after the catalog's own (a broker
catalog declares the steps on its own specs, `topic`, `exchangeName`, beside the shared
table) — and there is no `Catalog.step_model` field: the engine reads one step table and
nothing else would read the name. Refused by file: an id no model carries; a `(owner, method, descriptor)` declared on
both sides; a catalog declaring `undeclared_steps` beside a model that has one. The shipped
model classifies every member as a pass-through (captures nothing), a channel link
(`channel(String)` → `channel_link`), a handler (`handle(lambda)` → `handler`, by
descriptor — the lambda sits at slot 0 or 1), a discard (`nullChannel` → `handler: none`)
or a divert (`route`, `gateway`, `scatterGather`, … → `poisons: [handler]`, because the
member constructs a router or fan-out and the message may leave the linear chain), and its
`undeclared_steps` makes any member it does not name a divert. `get()` is not a step: every
catalog naming the model declares it a terminal.

---

## 1f. `value-models/` — a producing call's identity, declared once

The fourth, and the one no catalog NAMES. The first three are opt-in — a catalog writes
`shape_model: json` and takes that file's blocks. This one is a single estate-wide table,
because the question it answers has nothing to do with which catalog is asking (the bean
models are also read estate-wide by the value walk for the same reason, §1c):

> **which argument of a call carries the value its result stands for.**

`java.net.URI.create("https://orders/…")` produces a `URI` whose address is argument 0.
That is true for the JDK HTTP client, for Apache HttpClient, for a websocket client and for
every framework not yet written. Declared per consumer it is the same sentence copied once
per catalog that ever reads a `URI`-typed position — `A-C3`'s shape with a different
symbol, and it had already drifted: five catalogs declared `java.net.URI`'s constructor and
two of them declared the `arity: 1` that keeps the type's four multi-argument constructors
(whose argument 0 is a SCHEME) out of the match.

```yaml
# value-models/jdk.yml
identified_by:
  - { owner: java.net.URI, method: create, arg: 0,
      by: scripts/probes/a2t8_http_client_builders.md }
  - { owner: java.net.URI, method: <init>, arg: 0, arity: 1,
      by: scripts/probes/a2t8_http_client_builders.md }
```

**`owner` is OPTIONAL** (spec 2026-09-22 §5a). Go's `nats.Connect(url)` and Python's
`boto3.client("sqs")` are free functions, and `domain/symbols.owner_of` already documents
that an ownerless symbol is an answer here, never an exception; requiring one would bake OO
into a model the fact grammar does not have. `method` and `arg` are required. `arity` and
`descriptor` discriminate overloads exactly as they do in a match row. `arg` carries a
rule as well as an index, in the spellings the hop keys already use (`all_strings`, `last`).

**`by:` is required on every entry**, and it is what keeps this directory from becoming
what spec §7b names: a dumping ground, where entries accumulate because adding one is easy
and nobody measures whether the framework really identifies that value that way. An entry
here is read by every catalog at once, so an unmeasured one is not one framework's mistake.
The loader refuses an entry that cites nothing;
`tests/architecture/test_value_model_probe_rows.py` refuses a shipped one whose citation is
not a committed probe stating what it measured against — the rule §1a's `measured:` rows
already take. No `artifact`/`versions` pair beside it: the first entry's producer lives in
`java.base`, which is not a Maven coordinate, and a coordinate invented to fill the field
would be a plausible-looking value nobody can check.

**The table also HOISTS what the catalogs already say.** Every `channel_via` (§2's
`single_call`), `url_via` (§2's `fluent`), `call_wrappers` (§2h) and `record_wrappers` (§2's
`single_call`) entry is read as an `identified_by` entry — the same three fields, only the
declaration site differs — so no catalog edit is forced and nothing changes behaviour (spec
§2a step 1).
*And the hoist is not a prelude to deleting those keys, which §2a step 2 originally was:
the row's declaration keeps restricting which producers may identify its position, and
`fluent` depends on that (the note at `channel_via` below carries the two guards that
measured it). What the hoist deduplicates is the `arg` — one identity written on 124 rows
is 18 identities, and `java.net.URI.create` alone is written out 26 times across five
catalogs.* The two WRAPPER keys name a type and an argument of its constructor, so they
hoist as that type's `<init>`, one entry per `<name>_ctor_arg` the block declares: a
`record_wrappers` block declares two, and they are two claims about two arguments of one
constructor — and each carries its **role**, read off that key's own prefix (`channel`,
`payload`), because two positions of one constructor are not interchangeable and a pair of
role-free entries cannot say which is the destination and which the payload. A `_via` entry
carries no role: it names one position, and the consuming row's own `channel_arg`/`url_arg`
already says what that position means. Putting a role there would also put the consumer's
meaning on the producer, which §1e forbids — one shipped producer's argument 0 is read as an
address by two catalogs and as a destination by three.

Declared entries come first in the table and hoisted ones after, deduplicated by what an
entry MATCHES on (everything but `by`). **That ordering is a reading convenience, not a
safety property**: `arity` and `descriptor` are part of the match, so a discriminated entry
and a bare one coexist, and a site the discriminated one turns away still matches the bare
one. Where a measured form and an older per-consumer spelling disagreed, what settled it was
editing the catalogs that carried the bare spelling.
The loader builds it once as `YamlCatalogSource.value_model()` and hands **every** `Catalog`
it loads the same list, as `Catalog.value_model`. *This paragraph used to end "there is no
`Catalog.value_model` field, because the table belongs to no catalog", which was true while
nothing consumed the table and stopped being true when something did (spec §3c's first
migration, 2026-09-23).* The field is not a per-catalog declaration and reading it as one is
the mistake to avoid: it is the SOURCE's table, carried on the catalogs because that is the
only thing an engine is handed, and every catalog of one source carries the identical list.
A source that declares no `value-models/` and writes no hop declaration contributes an empty
one, which is the state of a repository's own catalog set (§6) that declares neither.

**`not_hand_offs` — owners whose calls take a value without handing it off** (spec
2026-11-02, the user's ruling of that day; the key itself, as built here, approved by the user
on 2026-11-02). A `value-models/` file may also declare
`not_hand_offs: [{owner, methods?, by}]`, the owner dotted as every catalog spells a type. The value walk's `escapes` window reads every call that takes
a value as a hand-off (rules 1-3 of that spec); a call one entry names is not one. Without
`methods` the entry is the whole owner; **with `methods`** (ruled by the user 2026-11-03,
OI-262, option B) it is those methods of the owner, every overload of each name, and
`methods` is a non-empty list of identifiers, refused at load otherwise (as is any key but
`owner`, `methods` and `by`). The loader spells a whole owner as its type symbol and a method
as that symbol followed by the name. The shipped entries are in
`value-models/compiler-null-checks.yml`: the class a JVM language's compiler calls to check
a parameter or a platform result for null — the compiler, not the author, writes those
calls, and each only checks and throws — and the JDK's own null checks
(`java.util.Objects`' `requireNonNull`, its three overloads, `requireNonNullElse`, `isNull`,
`nonNull`; measured with `javap`), never the class's `equals`, `hashCode`, `hash`,
`toString` or `compare`, which call the value's own methods. `by` is required, as for `identified_by`. The loader
reads it into `Catalog.not_hand_offs` (every catalog of a source carries the same tuple) and
the run's value index reads it off the first (`index_build.shared_index`).

**`hand_off_effects` — what a declared call does to a value handed to it** (spec
2026-11-02 rule 7, ruled by the user that day: "predict the framework's behavior exactly,
including its errors"). A `value-models/` file may declare `hand_off_effects: [{owner,
method, descriptor, arg, binds?, refuses?, by, rows?}]`, the owner dotted, `arg` and every
argument written `argN`:

- `arg` — the argument the value is handed at;
- `binds: {part, to}` — where the value's `part` is not yet bound, the call binds it to the
  value at argument `to`; **no other part of the value changes**;
- `refuses` — when the call throws instead of doing so. A closed set, checked at load:
  `bound_elsewhere`, the `binds` part already bound to another value. It needs `binds`;
- `hands_to: [{owner, method, descriptor, arg}]` — interface methods the call hands the
  value on to, which the module may implement (a listener). Each module body of one is read
  as a lambda's capture is (rule 2): a body that does anything to the parameter at `arg`, or
  bodies that cannot be listed, make the hand-off `escapes`; bodies that do nothing leave it
  stated [ruled by the user 2026-11-02];
- `by` — the probe that measured it, required as `identified_by`'s is (`rows` names its
  rows).

An entry with neither `binds` nor `refuses` states that the call changes nothing of the
value. The loader refuses any other key, an `arg` not written `argN`, a malformed `hands_to`,
and a `refuses` outside the set, naming the file, and reads the entries into `Catalog.hand_off_effects` (every catalog of
a source carries the same tuple); the run's value index reads them off the first (`index_build.shared_index`). The
value walk reads a hand-off one entry states as a step of its path (`Path.stated`), never
`escapes`: the parts the call does not bind are as they were. A reader of the part it binds
applies the statement on that path — the Quartz reader marks a pairing call `refused`
(`scheduled_work.refused`, D01) where an earlier stated call bound the trigger to a job with
another key. A call the value is handed to that no entry states stays unknown (rule 2). The
shipped entries are `value-models/quartz-scheduler.yml`'s `Scheduler.scheduleJob(JobDetail,
Trigger)` at `arg1` (binds the trigger's job; CP-55 rows 24-48) and at `arg0` (changes nothing
of the job, hands it to `SchedulerListener.jobAdded`; rows 27, 32, 35, 49-73).

**What reads it is the walk, not any engine's own rule.** `resolve/values.resolve_site`
takes the table as data and uses it where a value's producer is a call this module could not
read through. The walk has found the call (distance); the table says which of its arguments
is the value (meaning). Two kinds of entry are passed over there, and `CallIdentity.identified`
states both — a ROLED entry, which says something narrower than "this argument IS the value"
and would answer one value twice, and an entry whose `arg` is a rule (`all_strings`, `last`)
rather than a slot, which resolves per site and is not a position a slot-resolving walk can
turn into one. Both remain the consuming engines' to read, exactly as they are today.

**An entry naming a CONSTRUCTOR is reached too, and finding one is an APPROXIMATION with a
measured edge.** **Eleven** of the shipped entries name `<init>`, and **four** of them are
reachable by the walk at all: the seven others carry a `role` (the `call_wrappers` and
`record_wrappers` hoists) or a rule-valued `arg`, both of which the walk passes over for the
reasons above. Three of the four are `_via` entries whose producer happens to be a
constructor; the fourth, `java.net.URI`'s one-string constructor, is a DECLARED
`identified_by` entry in `value-models/jdk.yml` with a `by:` probe row behind it — this
directory's own shape, not a hoist.
A constructed value is recognised by three conjuncts together: it has no `produced_by` edge,
the site is the EARLIEST one the value is the receiver of, and that site produced no value of
its own (D00 §5's "result is null for a void one").

The third is not tidiness. Without it, a value merely HELD somewhere and called here — a
`Session` read from a field, whose first call is the `createQueue` an entry names — was read
as having been constructed by that call, and the queue's name was answered as the identity of
the connection. Pinned by `values.a-construction-hands-nothing-back`.

**What it excludes is a call that hands something back, which is narrower than "is an
initialiser", and the difference is an open gap** (`OI-133`). A void ordinary method also
produces no value, so a field- or parameter-held value whose first call happens to return
nothing is read here as a construction — measured at **395 of the 3,283** values the rule
names, across all 27 corpora. Nothing acts on them today, and the reason is on the catalog
side rather than in the rule: every shipped non-`<init>` entry has a non-null result at every
site it matches. **A new entry naming a void sender or setter would reopen it.** An author adding an entry
must therefore check that the producer it names really hands something back — and if it does
not, that it is genuinely a constructor rather than an ordinary void call.

**`returns_argument` — a library call that hands back one of its arguments** (design
2026-11-06-reading-decorators §3d, §3e, approved). A `value-models/` file may declare
`returns_argument: [{owner, method, <form>: argN, by}]`, exactly one form per entry:

- **`returns: argN`** — the call returns its argument N (`Objects.requireNonNull`).
  **`returns: { arg: N, element: M }`** (approved 2026-11-23) — the same, except where that
  argument is a TUPLE written in the call: then the call returns the tuple's element M.
  `value-models/django.yml` states `include` this way, `{ arg: 0, element: 0 }`: of
  `include((patterns, "app"))` the value is `patterns`, never the app name. An argument that
  is no written tuple is the argument itself (`include(patterns)`, and a written LIST, which
  is one value, never its first member); a written tuple with no element M, or with an
  unpacked member at or before it, is `not_readable`;
- **`result_returns: argN`** — calling the call's RESULT returns that call's argument N: a
  decorator factory whose decorator hands the function back. `value-models/click.yml` states
  click's `option`, `argument`, `password_option` and `version_option`, and
  `value-models/python-wrappers.yml` `functools.wraps`;
- **`result_calls: argN`** — calling the call's result runs the call's OWN argument N with the
  same arguments: a wrapper. `python-wrappers.yml` states `functools.cache` and `lru_cache`,
  `contextlib.contextmanager` and `asynccontextmanager`, and `tenacity.retry`.
- **`result_calls: argN` and `result_returns: argN` on ONE entry, the same N** (ruling R5/A1
  of 2026-11-25, OI-557) — the two uses of a decorator usable bare or with arguments. Where
  the call writes argument N (`login_required(view)`), the entry is read as `result_calls`;
  where it does not (`login_required(login_url="/x")`, `login_required()`), as
  `result_returns`: the call made a decorator, and what that is applied to is the function.
  An argument an unpacked `*` value may be is read as written. `value-models/django.yml`
  states `login_required` and `staff_member_required` this way. No other two forms go
  together, and two different positions are refused.
- **`returns_receiver: true`** — the call returns the object it is called on (ruling 4 of spec
  2026-10-30, the `fluent` step's word, here in a value model; plan 3 R13).
  `value-models/python-clients.yml` states httpx's `Client.__enter__` and
  `AsyncClient.__aenter__` and requests' `Session.__enter__`, so `with … as c` binds `c` to
  the client its construction built. `value-models/django.yml` states `View.as_view`, so
  `Items.as_view()` is the class `Items`.
- **`returns_new: pkg.Type`** — the call returns a new object of that type (ruled 2026-11-30,
  OI-584): for a library call whose body is not read, on a receiver whose type another file
  decides. `value-models/flask-restx.yml` states `Api.namespace`, so in
  `from app.ext import api`, `ns = api.namespace('tags')` the name `ns` is a `Namespace` and
  `@ns.route(...)` has its owner. The answer is the type, as a construction of it answers. The
  value is a dotted type name; any other value is refused. It applies to a call on a subclass
  of its owner too, as `returns` does.

**An entry on the type a call names is read before that method's body** (2026-11-30). A
library class a module class extends has its bodies read; `BaseRouter.urls` then has a body
that builds a list no fact names, and `returns_receiver` on it is the measured statement. A
call on a SUBCLASS is as before: a nearer body wins (below).

`owner` is dotted as every catalog spells a type, a module included (`click.decorators` is the
facts' `click/decorators#`). `by` is required, as `identified_by`'s is; a call stated in two
files, a missing or second form, an unknown key or a form not spelled `argN` is refused naming
the file (`YamlCatalogSource.returns_arguments`, into `Catalog.returns_arguments`, the same on
every catalog). **What reads it is the value walk** (`StatedValues.stated_value`): a value a
stated `returns` call made is that argument; the result of a `__call__` whose receiver a
`result_returns` call made in the same method is that `__call__`'s argument N — a decorator
stack is written beside its `def`, so the receiver is matched there; and for the reader asking
what a CALL of a value runs (`functions`), a wrapper a `result_calls` call made stands for its
argument N where that is a function — the bare spelling `lru_cache(f)`, never the factory
`lru_cache(128)`, whose argument 0 is no function. Receiver binding also walks a `__call__` on a
value whose type the facts name and whose `__call__` no body here has (typeshed types
`@functools.cache`'s name as `_lru_cache_wrapper`), for the functions its receiver is, and the
edge to each is drawn beside the library edge. A position counts positional arguments only.
**A `returns` or `returns_receiver` entry also applies to a call on a SUBCLASS of its owner**
(plan 2026-11-23-python-django-redesign Task 5; `StatedValues._stated_on_ancestor`): the type
the call is made on — its owner, or its receiver read on each path — is searched in its lookup
order (`Dispatch.order_through_headers`) for the first type the entry is stated on, and a type
nearer in that order whose own body of the method was read wins over the entry: that body is
followed, as any call's is. Python modules only (`lookup` `c3`); a JVM call on a subclass is
matched on its owner as written.

**`environment_reads` — a call that reads a deployment-set key by name** (plan 3 Task 3, N1,
approved 2026-11-17). A `value-models/` file may declare `environment_reads: [{owner, method,
name_arg, default_arg?, by}]`; each `*_arg` is an integer or `{keyword: name}` / `{arg: N,
keyword: name}` as elsewhere. A call matching an entry is the expression `${KEY}`, KEY being the
string its `name_arg` stands for; a key that is no string is `unresolved non_enumerable`. **A
literal default the call carries renders into the expression** as `${KEY:-default}` (ruled
2026-11-18): `default_arg` names it, the key is always kept, and `resolved_peers` uses the default
only in an environment where nothing sets the key, the rule the JVM applies to Spring
`${x:default}`. A default that is no literal renders nothing. `value-models/python-environment.yml` states `os.getenv` and `os._Environ`'s
`__getitem__` and `get`, the typeshed symbols; `os.environ`'s owner is the class its header writes
(`environ: _Environ[str]`, ruling R16: a library module's variable is typed from that module's
own text, as plan 2's R17 types a project module's). The entries ride the stated-call table
(`Catalog.returns_arguments`, form `environment_read`) to `StatedValues.environment_read`, which
runs where `_stated_value` does. Refused naming the file: a missing `name_arg` or `by`, an
unknown key, an argument that is no reference, and one call stated twice.

**`key_reads` — an object whose attribute read is a configuration key** (ruling R3 of
2026-11-25, design note approved 2026-11-25). A `value-models/` file may declare `key_reads:
[{owner, by}]`, `owner` the object as the facts name it (the module that binds it, then its
name). A read of an attribute `NAME` on that object is the configuration key `NAME`: the
expression `${NAME}`, read before any write of the name, as a settings field is (the role of
`@Value("${k}")` on the JVM). `value-models/django.yml` states `django.conf.settings` (probe
`django_rules.md`, "Settings reads"): `settings.API_HOST` is `${API_HOST}`, and a text built
from it keeps the hole (`https://${API_HOST}/pay`). No settings module's literal is the answer,
because the deployment selects the module; what each one sets is `resolved_config`, per
environment (§2i `from_module_holding`). The entries ride the stated-call table
(`Catalog.returns_arguments`, form `key_read`) to `Producers.value`. Not read:
`getattr(settings, 'NAME', default)`. A settings module imported directly (`from proj import
settings`) is an ordinary module name to the value walk: a value read of `settings.NAME` is
what that one module writes, and a test the code fixes is decided on it (OI-563 (1)). In a
test that is not decided so (the name has no one value there), a name of a settings module is
the key `NAME` too, and the condition is kind `property` (`registration_conditions.
SettingsReads.objects`: each environment's module is such an object). Refused naming the
file: a missing `owner` or `by`, an unknown key, and one object stated twice.

An edit here moves `api.module_identity.catalog_hash`, like an edit to any of the
other four directories: it is knowledge a run was produced with.

## 1g. `client_model` — a client's base address, declared once

The fifth (spec 2026-10-26 §3g item 2). **Where a client's relative calls are sent is a
property of the CLIENT, and one client issues the calls of several catalogs**: a Ktor
`HttpClient` sends HTTP requests (`ktor-client.yml`, `fluent`), WebSocket connections
(`ktor-websocket-client.yml`, `single_call`) and SSE streams (`ktor-sse-client.yml`,
`single_call`), all through the same `DefaultRequest` plugin. The ladder its base is set
through, the setter, the join, the calls that may move the base and the scheme ports are
therefore declared ONCE:

```yaml
client_model: ktor          # client-models/ktor.yml: the whole of `client_base` but `client_arg`
matches:
  client_base:
    client_arg: 0           # this catalog's own: where the client sits at ITS call
```

names a file in `catalogs/client-models/` holding an `id` and a `client_base:` mapping.
**The loader MERGES the model's `client_base` into the catalog's own `matches.client_base`**
(`model_attachment.with_client_model`), the `step_model` mechanism applied to one key: the catalog
states only what differs per catalog, `client_arg`, and there is no `Catalog.client_model`
field — both engines read one merged `client_base` (§2's `fluent`, "`client_base`"). Refused
by file: an id no model carries; a catalog naming a model and declaring no `client_base`
mapping (nothing says which argument is the client); a key declared on BOTH sides, so a
catalog cannot carry a copy of the ladder that drifts from the model's. Whether the merged key
is complete is refused where it is read, by `shapes/client_base_key.client_base_of`, which both
engines call. An edit to the directory moves `catalog_hash`.

## 1h. `dispatcher` and the server model — which configured prefix reaches a row

Ruling 3 of the 2026-10-30 object-identity design. A configured path prefix
(`server.servlet.context-path`, `spring.mvc.servlet.path`, …) belongs to the SERVER, not to
any catalog, so it is declared once in `catalogs/server-models/*.yml` and applied by
`resolve/passes/path_prefix.py` to the rows every catalog derived. But one server holds several
DISPATCHERS, and probe CP-57 (`scripts/probes/cp57-dispatcher-prefixes/RESULT.md`, Boot
3.5.14) measured them taking different keys: the DispatcherServlet's rows answer under the
context path and the servlet path, a container-registered `@WebServlet`'s under the context
path alone, Jersey's under the context path and `spring.jersey.application-path`. So a key
names the dispatchers it reaches, and a catalog names the dispatcher that serves its rows:

```yaml
# spring-mvc-router.yml
direction: inbound
dispatcher: spring          # one of the server model's `dispatchers`; optional
```

**A catalog without `dispatcher` takes no configured prefix.** That is the right answer for
every framework the server model does not describe (Quarkus, Micronaut, Javalin, Ktor), whose
servers Spring Boot's keys do not configure. A word outside the vocabulary is refused by file
(`server_entries.dispatcher`): read as absent, a typo would silently take the prefix off every
row the catalog derives. On a catalog whose `resolves.direction` turns some rows inbound
(`spring-http-interface`), the key applies to those rows only; an outbound row never takes a
configured prefix.

The vocabulary is DATA, declared in the server model beside the keys, because every word in
it names a framework (`tests/architecture/test_source_rules.py` keeps framework names out of
code). A server model file carries three blocks:

```yaml
id: spring-boot
dispatchers: [spring, servlet, jaxrs]    # the closed set `dispatcher:` and `applies_to` name

stacks:                                  # IN ORDER; the first whose coordinates the module
  - stack: servlet                       # carries is its stack, none of them means no web
    coordinates:                         # stack and no configured prefix at all
      - org.springframework:spring-webmvc
      - org.glassfish.jersey.containers:jersey-container-servlet-core
      - org.springframework.boot:spring-boot-starter-web
      - org.springframework.boot:spring-boot-starter-webmvc
      - org.springframework.boot:spring-boot-starter-jersey
  - stack: reactive
    coordinates:
      - org.springframework:spring-webflux
      - org.springframework.boot:spring-boot-starter-webflux

prefixes:
  - framework: org.springframework.boot
    versions: ">=2.0 <4.0"
    measured: ["2.7.18", "3.5.14"]
    stack: servlet                       # one of `stacks`
    keys:                                # ORDERED, composing left to right per dispatcher
      - { key: server.servlet.context-path, applies_to: [spring, servlet, jaxrs] }
      - { key: spring.mvc.servlet.path, applies_to: [spring] }
      - { key: spring.jersey.application-path, applies_to: [jaxrs] }
    protocols: [http, sse]
```

| Field | Meaning |
|---|---|
| `dispatchers` | The closed set of dispatcher words. A key's `applies_to` and a catalog's `dispatcher` must be among them; the catalog loader accepts the words some key applies to |
| `stacks[].stack`, `stacks[].coordinates` | Which web stack the module runs on, read off its `module_dependencies` coordinates in the listed order — Spring Boot's own `WebApplicationType.deduceFromClasspath` order, so a servlet app carrying WebFlux for its `WebClient` stays a servlet app. The STARTERS are listed beside the artifacts (`spring-boot-starter-web`/`-webmvc`/`-jersey` for servlet, `spring-boot-starter-webflux` for reactive), because a dependency set read off the build file names the starter and none of its transitives. A module matching no stack takes no configured prefix; where it configures one and has rows a dispatcher serves, the unapplied keys are named in one `web_stack` open question per protocol ([D01](D01-graph-schema.md)) |
| `prefixes[].stack` | The stack this entry applies to. Only the module's own stack's entries apply: CP-57 measured a leftover `server.servlet.context-path` doing nothing on a reactive app |
| `prefixes[].keys[].key` | A configuration key whose agreed value is a prefix segment |
| `prefixes[].keys[].applies_to` | The dispatchers that key reaches. A pairing is declared only once a probe has measured it |
| `prefixes[].framework`, `versions`, `measured`, `protocols` | As before: the entry applies where the module's framework version is in `versions` (an unrecorded version admits it), `measured` names the versions whose metadata was read, and `protocols` the wires it prefixes. A configured key the model declares for the module's stack only under ranges that do not admit the module is not applied, and is named in a `prefix_not_measured` open question ([D01](D01-graph-schema.md)) where the module has rows a dispatcher the key applies to serves — on Boot 4, `spring.jersey.application-path` and `spring.webflux.base-path` |

**How a row's prefix is found.** For each entry on the module's stack whose version range
admits it, each dispatcher's prefix is the agreed values of the keys that apply to it,
composed left to right; the first entry to give a dispatcher a prefix for a protocol wins.
A row then takes the prefix of `(its catalog's dispatcher, its protocol)` — the catalog is
found through `endpoints.catalog_id` — followed by any installed per-package prefix
(`class_path_prefixes`), followed by its own path. All three are read and validated by
`YamlCatalogSource.server_model`, which refuses a missing block, an unknown `stack` and an
`applies_to` word outside `dispatchers`.

---

## 2. The styles

A style is a shape of evidence, not a framework. New frameworks reuse a style; only a
genuinely new shape needs a new engine. (Nine as of Phase 2H; `supertype_derived` and
`injected_client`, Phase 2O Task 5, are the tenth and eleventh; `derived_resource`, Task 6,
is the twelfth; `supertype_dispatch`, Task 7b, is the thirteenth; `scheduled_work` and
`error_advice`, Task 8, are the fourteenth and fifteenth; `scheduled_chain`, the Quartz
design of 2026-10-28, is the sixteenth. In-process dispatch (the design of 2026-11-05) is
**no style**: it is a setting and five blocks a catalog of an existing style carries, in its
own section, §2m. The
Akka and Pekko design of 2026-11-04 had built a seventeenth style, `message_handlers`, for
it; the user ruled it framework-specific, and it is gone.)

**Sixteen sections follow, and they are NOT sixteen engines** — §5.3 requires this
document to say which is which rather than let a reader count headings. **Fourteen have an
engine**, each a module of `application/resolve/engines/` that binds an `ENGINE`, listed in
`engines/__init__.py`'s `ENGINES`, which is what a catalog's `style:` is resolved against and
the only place the answer lives. The constant (`engines/engine.py`) states all that is true of
the style: how its catalogs are read, its turn, whether its catalogs mint endpoint rows, whether
it is gated on the module's build, and the questions it files.

**Each word of `matches` has one owner**, the one module that reads the word and refuses a wrong
value of it: `words_of` in the `words.py` of the engine for a word of one style, or a shared
reader (`resolve/rules/`, `resolve/shapes/`) for a word that more than one style has. The owner
gives a frozen record, and every other function takes the record.
Where a rule holds between two words (`mount` needs `router_type`, a `{label}` in a `class_path`
needs `class_label`), an owner may also ask whether the other word is there.
`tests/architecture/test_catalog_word_readers.py` lists the owners. A new word is a field of its
owner's record, with its check, and a line in this document.

The other two are:

- **`protocol_hint` is a resolve PASS, not an engine** — no catalog declares it, and one
  that did would be refused by name. Its own section states this and gives its position in
  the pipeline.
- **`filesystem` is SPECIFIED HERE AND NOT IMPLEMENTED.** No engine exists, no shipped
  catalog declares it, and a catalog that did would abort the resolve by name
  (`passes/declared_catalogs.py::_engine_for`, called for every catalog before a table is emptied, so
  nothing is half-emptied behind it). It is the design
  for the first non-JVM route shape and is written down so a later phase inherits the
  reasoning; nothing in it describes behaviour that runs today. Its section says so again
  at the top, in the `default_produces` model §5.3 names.

The count above therefore reads: fourteen shipped engine styles, one style read by a resolve
pass, one resolve pass, one design. *This heading read "The thirteen styles" and the two non-wire engines had no section
at all until the 2O documentation sweep; the number counted headings, which is exactly the
substitution §5.3 forbids.*

### `annotation_driven`

The declaration is an annotation and its arguments.

```yaml
style: annotation_driven
matches:
  type_annotation: org.springframework.web.bind.annotation.RestController
  request_body: { annotation: "…annotation.RequestBody", fallback: none }
  mapping:
    path_from: [value, path]
    method_from: method
    all_methods: [GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS, TRACE]
    prefix_annotation: "…annotation.RequestMapping"
    class_level: prefix          # or `sibling`; `prefix` is the default
    annotations:
      - { fqn: "…annotation.RequestMapping" }
      - { fqn: "…annotation.GetMapping",    method: [GET] }
      - { fqn: "…annotation.PostMapping",   method: [POST] }
```

**One shape, and each annotation carries only what differs about it.** This mirrors the
framework rather than working around it: `@GetMapping` *is* `@RequestMapping` with the method
pre-set, and its own class file says so — it is meta-annotated
`@RequestMapping(method = [GET])` and declares no `method` attribute of its own.

Five rules follow, and none of them names a framework:

- **`class_level` says whether a class-level address COMPOSES with each method's**, and it is
  the one rule here about the RELATIONSHIP between the two levels rather than about where a
  value is read. Two values, and a value outside them is refused by name:

  - **`prefix`** (the default) composes them. `@RequestMapping("/api")` on the class and
    `@GetMapping("/orders")` on the method address `/api/orders`, and a WebSocket
    `@ServerEndpoint("/live")` whose `@OnMessage` methods carry no address of their own take
    the class's unchanged.
  - **`sibling`** does not. A method that names its own destination is its OWN registration
    and takes its own address whole; a method that names none still takes the class's, which
    is what keeps the handler shape working under either value.

  **Declared, not inferred from the protocol.** Measured per framework in
  `scripts/probes/w14_listener_registration.md`: `@KafkaListener` and `@RabbitListener` are
  `@Target(TYPE, METHOD)`, declare a destination at both levels, and their registrars each
  declare two paths — one taking a `Class`, one a `Method` — with neither excluding the
  other, so a class carrying both registers **two** containers on two topics. Composed, they
  published `orderspayments`, a destination no broker carries, at `resolved`. `@SqsListener`
  is `@Target(METHOD)` only, so the question cannot arise for it at all.

  The distinction the value encodes is **whether the member names a destination of its own**,
  not "messaging versus HTTP". That is why `@KafkaHandler` needs no special case: it declares
  exactly one attribute, `isDefault()`, and no destination, so both values agree about it.

  The default is `prefix` because every catalog written before this key assumed composition;
  making it required would refuse ten shipped files to state a rule nine already follow. A
  messaging catalog must therefore declare `sibling` explicitly rather than rely on anything.
  The value is refused when the catalogs are read (`passes/declared_catalogs.py`), before any
  table is emptied — a check inside the engine's run would not fire at all for a catalog skipped
  on capabilities.

- **`prefix_annotation` names the type-level annotation carrying the path prefix**, and it
  reads `path_from` like everything else. It stays a separate field rather than being inferred
  from position: Spring puts the prefix and the method on one annotation, but JAX-RS does not —
  `@Path` on the type is the prefix and `@GET` on the method is the verb. An engine that
  inferred the role from position alone would serve Spring and no one else.
- **`path_from` lists attributes that alias one another**, first present wins, in the order
  written. Spring's `value` and `path` are `@AliasFor` each other, so only one of them is in
  the bytecode: whichever the author typed. Reading one name and defaulting to empty would
  emit an endpoint with **no path** — wrong output rather than a missing one.
- **The method comes from the attribute if present, else the annotation's declared default,
  else every method in `all_methods`.**
- **An annotation naming no method produces one endpoint per method**, not one endpoint with
  an unresolved method. It is not that the analysis failed; the handler genuinely accepts them
  all. Endpoint identity is minted from the wire contract including the method
  ([D01](D01-graph-schema.md)), so a caller sending `POST` must match an inbound endpoint that
  accepts `POST`. One endpoint with an unresolved method would match every caller and blunt
  the comparison the tool exists to make.

**This table hand-copies what the bytecode already states**, and that is a deliberate,
temporary duplication for *framework-internal* composition (`@GetMapping` = `@RequestMapping`
with the method pre-set) — those class files live in unscanned jars, out of reach until
dependency scanning exists. Recorded in §7.

**A project's own composed annotations resolve for free, as of Phase 2E.** An `@ApiGet` built
from `@RequestMapping` lives in this module's own scanned bytecode, so the effective-annotations
pre-pass (`resolve/rules/effective_annotations.py`, spec §2, §3) widens the mapping-annotation set to
every module-local annotation type transitively meta-annotated with one of the catalog's own
declared fqns, before this table is ever consulted — no catalog author hand-copies a project's
own composition. The jar half above is what remains open — narrowed rather than closed by
Phase 2I: `.sextant.yml` (§4a) scans a NAMED library's own bytecode, so a framework
jar's class files are no longer unreachable in principle, but nothing has been tested
against a framework jar and no shipped catalog stops hand-copying its table.

**Outbound annotation clients generalise the same vocabulary rather than needing a new
style.** Three parts of the shape above, previously assumed constant, become catalog data:

```yaml
matches:
  # Optional: a catalog may declare no type-level gate. Any type containing a
  # matching mapping annotation then participates (a Retrofit interface has no
  # type-level marker at all).
  type_annotation: org.springframework.cloud.openfeign.FeignClient
  # The body rule is catalog data: which annotation marks the payload
  # parameter, and whether the sole unannotated parameter is the fallback.
  request_body: { annotation: org.springframework.web.bind.annotation.RequestBody,
                  fallback: sole_unannotated }   # or: none
  mapping:
    prefix_annotation: org.springframework.cloud.openfeign.FeignClient
    # Type-level and method-level annotations are different roles. On
    # @RequestMapping, value/path are aliases meaning *path*; on @FeignClient,
    # value aliases *name* — the service id — and only path means prefix. One
    # shared alias list conflated the two roles by the luck of @RequestMapping's
    # aliasing; prefix_from and peer_from name them separately.
    prefix_from: [path]
    peer_from: [name, value]
    path_from: [value, path]
    ...
```

- **`type_annotation` is optional.** A Retrofit interface carries no type-level marker at
  all; it is recognised by its `retrofit2.http` method annotations alone. Where the catalog
  declares none, any type containing a matching mapping annotation participates, and the
  controller join — `type_annotation: …RestController` in the opening example — simply
  disappears for that catalog.
- **`request_params` is the same kind of catalog data one level out** (spec 2026-09-19
  §5b): the parameter annotations that bind a header, query parameter or cookie, and what
  the framework's BINDER enforces for each — one `endpoint_metadata` row per annotated
  parameter with `requirement` set. The entry vocabulary and the `binder` rule are in §2k;
  `spring-mvc.yml`/`spring-web.yml`, the three JAX-RS catalogs, `micronaut-http.yml` and
  `quarkus-reactive-routes.yml` declare it.
- **`request_body` is catalog data**, not an engine assumption: which annotation marks the
  payload parameter, and which fallback finds it when none is marked. Spring inbound and
  `@HttpExchange` require `@RequestBody` with no fallback; Retrofit requires `@Body` with no
  fallback; Feign's Spring-flavoured contract accepts `@RequestBody` but falls back to the
  sole unannotated parameter when it is absent. **`annotation` is optional** (spec
  2026-09-18 §4): JAX-RS has no body marker at all, and a catalog for it declares the
  fallback alone. Two fallback words exist:
  - **`sole_unannotated`** — the body is the one parameter carrying NO annotation of any
    kind. This is an approximation of every framework that uses it, and it has a recorded
    defect: kotlinc writes `@org.jetbrains.annotations.NotNull` on every non-null parameter
    and Bean Validation puts `@Valid` on a body, and either one removes the body under this
    word. It stays because every shipped catalog declaring it derives byte-identically with
    it, and none is rewritten in this group; the Feign and Micronaut catalogs carry that
    latent Kotlin defect, `sole_unbound` with each framework's own `bound_by` is its fix, and
    the group's closing task logs it in the register (spec 2026-09-18 §6).
  - **`sole_unbound`** — the body is the one parameter the framework's OWN binding
    annotations do not claim, which is the framework's rule (JAX-RS §3.3.2.1: the entity
    parameter carries none of the specification's parameter annotations). A parameter is
    *bound*, and so not the body, when any of three predicates holds: (1) it carries an
    annotation on **`bound_by`** — the framework's binding annotations, a non-empty list
    REQUIRED with this word, refused beside `sole_unannotated` — or its declared type is on
    `excludes`; (2) `path_variable` is declared and the parameter's name equals a `{name}`
    (or `{name: regex}`, the token before the `:`) in the row's composed path; (3)
    `container` is declared and the parameter's class declares a field or method carrying a
    `bound_by` annotation. **`implicit_bindings: [path_variable, container]`** is a closed
    vocabulary of those two words and `scalar` (below), refused otherwise; absent means
    neither. Only
    `quarkus-rest.yml` declares them, because they are Quarkus REST's own indexer rules
    (`EndpointIndexer.java:1380-1413`); `jakarta-jaxrs.yml` deliberately declares none, since
    under Jersey `byId(String id)` beneath `@Path("/{id}")` IS an entity body. Any other
    annotation on a parameter — `@Valid`, `@NotNull`, Jackson's, Lombok's — is invisible to
    this word, because it is invisible to the framework. Zero or several unbound parameters
    mean no contract, as with `sole_unannotated`.
  - **A framework that marks with a CALL** (plan 2026-11-08-python-fastapi-inbound N4,
    approved): an inbound `fluent` catalog declares `request_body` too, read on each row its
    engine derives, with each parameter's marker call beside its signature (§2k mechanism 4:
    the call that made its default, or the last of the catalog's markers in its `Annotated`
    metadata). **`marker_calls: [<owner>.<method>, …]`** make a parameter the body whatever its
    type (FastAPI's `Body`, `Form`, `File`); a parameter carrying any other marker call the
    catalogs name is bound: a `request_params` entry's (`Query`, `Header`, `Cookie`, `Path`) or
    a bean model's `recipe_calls` (`Depends`, `Security`). `bound_by` or `marker_calls`
    satisfies `sole_unbound`'s non-empty requirement. The implicit
    binding **`scalar`** binds an unmarked parameter whose type is a scalar (the wire projection
    is `string`/`integer`/`number`/`boolean`, a shape-model `known_types` entry with such a
    wire, or an enumeration; a `Literal` form; a union where every member is; the unknown
    type), and one whose
    kind is not read (no wire projection and no `known_types` entry, or an `object` wire on a
    symbol the module neither declares nor holds a type header for: an alias read as a type is
    no class, so its kind is its `known_types` entry's, as pydantic's `UUID4` is a string) —
    FastAPI reads a scalar as a query parameter, and
    a parameter whose kind is unknown is never claimed as the body.
    `list[int]` is an array, so unmarked it is the body. A receiver, and a parameter whose
    markers read differently on two paths, are bound. Among the marked and the unbound
    together, the body is the sole one. **`embed_arg: <reference>`** and **`name_arg:
    <reference>`** (plan 2026-11-08-python-fastapi-inbound Task 7, ruled) say when the framework
    EMBEDS the body (FastAPI's `_should_embed_body_fields`): where there are several body
    parameters, or the one's marker writes `embed_arg` as the literal `True`
    (`Body(1, embed=True)`), or (ruling R26) the one's marker is one of **`embed_markers: {
    calls: [<owner>.<method>, …], unless_subtype_of: [<type>, …] }`** and its type is no
    subtype of those types by the module's type hierarchy (FastAPI's `Form`/`File`: a field of
    the form unless it is a pydantic `BaseModel`), the body is an object with one field per body
    parameter, in declared order, named by the string its marker writes at `name_arg` (the
    alias; NULL where written as anything else) else by the parameter's own name — a descriptor
    with `fields` and no `shape_id` ([D01](D01-graph-schema.md) §3). Each field is `required` or
    `optional` by the request-parameter entry's own keys, written on the block:
    `required_when` and `default_arg` (§2k mechanism 4); an unmarked field
    is `optional` where it declares a default. The loader refuses `marker_calls`,
    `embed_arg`, `name_arg` and `embed_markers` on any style but `fluent`. `fastapi.yml` declares it; no JVM catalog names a
    call.
  - **The block's key set is closed** — `annotation`, `fallback`, `bound_by`, `excludes`,
    `implicit_bindings`, `marker_calls`, `embed_arg`, `name_arg`, `embed_markers`,
    `required_when`, `default_arg`, and nothing else
    (`request_body.py::_REQUEST_BODY_KEYS`, added after the final review). An unknown key is refused by name rather than ignored, because a
    misspelt `excludes` read as absent would make a context type the body, silently. The
    per-type member fold `container` reads (`conditions.member_annotations_by_type`) is
    built only for a run in which some catalog declares `container`; every other run is
    handed an empty map.
- **`prefix_from` and `peer_from` replace the single `path_from` alias list at the type
  level**, because the type-level and method-level annotations play different roles.
  `path_from` still serves method mappings, where it is correct: `@RequestMapping`'s
  `value`/`path` are `@AliasFor` each other, both meaning *path*. But `@FeignClient`'s
  `value` aliases `name` — the service id, sourced through `peer_from` — and only `path`
  means prefix; reading it through the shared list would turn the service name into a URL
  prefix on every Feign endpoint. `prefix_from` and `peer_from` name the two roles
  separately, so `@RequestMapping` declares `prefix_from: [value, path]`, `@FeignClient`
  declares `prefix_from: [path]` and `peer_from: [name, value]`, and `@HttpExchange`
  declares `prefix_from: [value, url]`.
- **`peer_from` is read off `peer_annotation`, which defaults to the prefix annotation**;
  MicroProfile puts the prefix on `@Path` and the peer on `@RegisterRestClient` (CP-22
  row 2, spec §3f). Every catalog above shares one annotation for both roles — Feign's
  `@FeignClient` carries `path` and `name` on the same row — so `peer_annotation` is
  optional and inert everywhere `peer_from`'s own attribute already sits on the prefix
  annotation; `microprofile-rest-client.yml` is the one catalog that declares it.
- **`made_by` says where a client's server address is, when no annotation states it**
  (Android outbound spec M8, approved 2026-11-05). A Retrofit interface states a verb and a
  path; the server is the `baseUrl` of the builder that made the `Retrofit` object, and that
  object makes the client in `create(OrdersApi.class)`:

  ```yaml
  matches:
    made_by:
      owner: retrofit2.Retrofit     # the call that makes the client object …
      method: create
      class_arg: 0                  # … and the argument holding the interface's class literal
      steps:                        # `fluent`'s step words, folded on the object that call is made on
        - { method: baseUrl, owner: retrofit2.Retrofit$Builder, captures: { base: arg0 },
            returns_receiver: true }
  ```

  The engine (`resolve/shapes/made_by.py`) joins three pieces that already exist: every
  `owner.method` call whose `class_arg` is a class literal names the interface it makes; the
  object that call is made on is followed back to the call that made it, through locals,
  fields, parameters and helper returns (`values.producer_paths` with `which_object`, the
  object walk `ObjectKeys` reads for in-process dispatch), keeping the path it took; the
  `steps` fold backward onto that call exactly as `fluent`'s owner-declared steps fold before
  a root (`chains.chain_ends`); and the `base` argument is read on the object's own path, so
  a helper `retrofit(base)` called once per interface gives each interface its own caller's
  base. The `base` read is joined to the row's path by the framework's own rule, one row per
  address (a closed set of objects: each address is exact). Where the address is not read — no call names the
  interface, the object comes from code we do not have, the `base` argument is not read, or
  the base is one the framework refuses — the row keeps its relative path, has no peer, and
  is `partial`, never `resolved`. Applied to the candidate rows before the
  earlier-catalog-wins insert, so that guard compares the address the row has.

  `class_arg` has PR #91's meaning (the argument holding a class literal). Refused at load
  (`entry_identities.check_made_by`) anywhere but an outbound `annotation_driven` catalog, and
  unless it declares exactly the four keys with `owner` and `method` names and `class_arg` an
  argument index (the one rule for the word and its keys); only the steps are
  checked where the word is read (`made_by.made_by_of`): every step names an `owner`
  (only an owner-declared step folds backward) and captures `base` and nothing else. Declared today by `retrofit.yml`
  only; `@HttpExchange`'s `HttpServiceProxyFactory` and MicroProfile's `RestClientBuilder`
  need more than this word (see COVERAGE).
- **`path_separator` says what joins the prefix to the address it prefixes**, and it is
  the character deduped at that seam. Optional; a catalog declaring none concatenates the
  two halves bare, which is what every catalog did before the key existed.

  ```yaml
  mapping:
    prefix_from: [value, path]
    path_separator: "/"   # the seam joins with exactly one, whichever half spelled it
  ```

  It is **catalog data for the same reason `qualifier_separator` is**: whether two address
  fragments join with a separator, and which, is the framework's convention. A path-addressed
  framework composes a class prefix and a method path into a sequence of segments, and the two
  halves are written by two different authors who each decide independently whether to spell
  the separator — Spring joins them with **exactly one `/` however they were written**. A
  broker-destination catalog has no such composition: `spring-kafka.yml`'s prefix is a
  class-level `@KafkaListener`'s *topic name*, which has no segments, and a `/` inserted into
  one would invent a destination no broker carries. So the key is **opt-in, never an engine
  default**, and `spring-kafka.yml` says in place why it declares none.

  **Declaring no separator was not the same as declaring no composition, and that gap was a
  live fabrication.** With `path_separator` absent the seam stayed a bare concatenation, so a
  class-level `@KafkaListener("orders")` and a method-level one on `payments` composed to
  `orderspayments` — a topic no broker carries, at `resolved`. The separator key answers "with
  what do the halves join"; it cannot answer "do they join at all". `class_level: sibling`
  answers the second, and the two keys are independent: a `sibling` catalog needs no separator
  because it never joins, and a `prefix` catalog without one joins bare, which is right where
  the halves are meant to abut.

  Two forms were derived wrong while the seam was a bare concatenation, both ordinary Spring
  and both found live against `spring-petclinic-microservices`:
  `@RequestMapping("/api/gateway")` + `@GetMapping("owners/{ownerId}")` published
  `/api/gatewayowners/{ownerId}` where Spring serves `/api/gateway/owners/{ownerId}`, and
  `@RequestMapping("/")` + `@PostMapping("/chatclient")` published `//chatclient` where Spring
  serves `/chatclient`. An address nobody serves, emitted at `resolved`/`compiler` where
  nothing downstream can tell it from something observed, is the **same
  confidently-wrong-address class `path_fallback` closes from the other direction**.

  **An empty half takes no separator with it.** An absent prefix leaves the address exactly as
  written — a slashless name does not gain a leading `/` the engine would be inventing — and
  an empty suffix (`@KafkaHandler`, `@OnMessage`: annotations carrying no path attribute at
  all) leaves the prefix alone. **The separator is a single character**, refused at load
  otherwise: the dedupe is `rtrim`/`ltrim`, which trim a *set* of characters, so a longer
  separator would strip each of its characters individually.

  > **OVERTURNED for an INBOUND `protocol: http` catalog (2O design §8, Phase 2O Task 2, as
  > narrowed by ruling R8).** The rule above is about the JOIN, and the join still inserts
  > nothing into an empty half. What changed is what happens *after* it for a catalog whose
  > addresses are URLs the module SERVES: the composed address is canonicalized into **the
  > URL the framework serves** — leading separator guaranteed, one separator per boundary,
  > trailing separator preserved as distinct — because `@RequestMapping("users")` and
  > `@RequestMapping("/users")` are the same URL to Spring (checkpoint CP-1, confirmed live
  > against Boot 4.0.1) and recording them as two identities splits dedup and every
  > path-keyed anchor downstream. So a slashless inbound HTTP mapping DOES end up with a
  > leading `/` — from the canonical gate, which knows it is looking at a served URL, and
  > never from the seam, which does not.
  >
  > **Scoped to INBOUND `http`, and to path-shaped values.** STOMP, websocket and every
  > messaging composition keep the rule above unchanged: a topic is not a URL, and a `/`
  > invented into one names a destination no broker carries. GraphQL is out for the same
  > reason from the other end — its address is a FIELD NAME. **Client-side HTTP is out too**
  > (R8): a `@GET("legacy/invoices")` on a client interface is resolved against the
  > configured base address's own path, while `@GET("/legacy/invoices")` is root-relative —
  > against `https://host/v1/` those are different URLs on different services, so
  > canonicalizing one would rewrite an address rather than normalize a spelling. CP-1 is
  > evidence about a server, and applying it to client composition is the approximation DR-6
  > forbids. Inside inbound `http`, a `path` holding a whole address or a
  > placeholder-bearing composition (`https://${billing.host}/orders`) is untouched; D02
  > keeps those whole until the peer join splits them, and prefixing one would publish a URL
  > nobody serves. The gate is `sextant.domain.paths::serves_urls` and the rule is
  > `canonical_http_path` beside it, with a mirror in `derive_endpoints.sql` (whose address
  > is composed from columns that layer never sees) pinned against both by a test that runs
  > every protocol/direction combination.

  **It is not the qualifier seam, and does not touch it.** `qualifier_separator` joins a scope
  to the member it qualifies and dedupes nothing, because both halves are written by one author
  on one annotation and neither ever spells the separator. The two remain separate rules; a
  catalog may declare both, and the GraphQL catalogs — which declare only the qualifier one —
  are unchanged by this key existing.

  Declared today by every catalog whose addresses are URI-style paths and whose type-level
  annotation can carry a prefix: `spring-web.yml`, `spring-mvc.yml`,
  `spring-cloud-openfeign.yml`, `spring-http-interface.yml`, `spring-stomp.yml` (a STOMP
  destination composes through the same `AntPathMatcher` separator, `/` by default) and
  `jakarta-websocket.yml`. `retrofit.yml` declares none because it declares no
  `prefix_annotation` either — it has no seam to rule on.

Covers Spring Web, JAX-RS, Spring Kafka, JMS listeners, and JAX-WS — inbound; Spring Cloud
OpenFeign, Spring 6 `@HttpExchange`, and Retrofit — outbound.

**Messaging listener catalogs generalise the annotation vocabulary a third time**, this
time for a destination that carries no verb.

- **A multi-valued destination attribute** (`@KafkaListener(topics = {"a", "b"})`) derives
  one endpoint per listed value — the `all_methods` precedent above, extended from verb to
  identity: an annotation naming several destinations means several endpoints, not one
  endpoint with an unresolved destination.
- **`all_methods: []` declares a verbless protocol.** A topic has no verb to enumerate, so
  the catalog states an empty set rather than a method list: one row per mapping, `method`
  NULL, and `resolution` untouched by the absence — the destination was read either way.
- **`verbless_serves: any` says a verbless mapping serves every method of an OPEN set**
  (spec 2026-10-30 §3a; the word the `fluent` style spells the same). With `all_methods: []`
  the mapping is ONE row, `method` NULL, marked `method_kind = any`, so the linker joins a
  call of any verb to it; without the word a NULL method still means "nobody read the verb".
  A closed enum (Spring's) keeps the fan-out over `all_methods`.
- **`pattern_from` names attributes whose value is a regular expression, not a path.** A
  mapping carrying one derives a row whose path is the expression verbatim, `resolved`,
  `path_kind = pattern`: the type-level prefix is not joined to it, no canonical rule touches
  it, and the linker never links it by path. It wins over `path_from` (Quarkus's processor
  reads `regex` first, 3.17.5).
- **The `reply` block** `{annotation, destination_from, payload: return}` derives one
  additional outbound row per listed reply destination named on the annotation — one row
  per destination, mirroring the multi-valued rule above. The reply row's `caller` is the
  handler method, and its request payload is the handler's own return type. A
  value-returning handler with no reply annotation still derives one outbound row, with
  `path` NULL and `resolution: unresolved`: the handler is known to answer something, only
  where it answers is not. A `void` handler derives no reply row — there is nothing to
  send.

`request_body` gains an `excludes: [<fqn types>]` sub-key: parameters of these types are
ignored by the `sole_unannotated` fallback count. A listener taking `(OrderEvent event,
Acknowledgment ack)` has two unannotated parameters, and without `excludes` the fallback
would honestly find none; naming `Acknowledgment` there lets the fallback see the one real
payload. This lives under `request_body` rather than as a separate top-level
`payload_excludes`, because it is the same fallback rule this key already governs. The
`sole_unbound` word reads the same list the same way — an excluded type is bound (predicate
1 under `annotation_driven` above) — and adds `bound_by` and `implicit_bindings` beside it.

**`mapping` gains `consumes_from`/`produces_from`, two more alias lists reading declared
media types (`endpoints.consumes`/`endpoints.produces`, [D01](D01-graph-schema.md) §4's
evidence kind (a)).**

```yaml
mapping:
  consumes_from: [consumes]
  produces_from: [produces]
```

- **Same scalar-or-array read as `path_from`, first present alias wins.** A mapping
  annotation whose `produces()` is a plain `String` and one whose `produces()` is a
  `String[]` both read correctly; the values that survive are sorted and de-duplicated
  before landing in the column ([D01](D01-graph-schema.md) §4's order-normalisation, NFR-1)
  — a catalog author never orders these by hand.
- **A catalog declaring neither key reads nothing.** `consumes_from`/`produces_from` both
  default to an empty alias list, and an empty list matches no attribute, so the column is
  `NULL` — absence is not a licence to invent a default. This is why every catalog that
  predates this key keeps deriving `NULL` with zero YAML change.
- **`default_produces` is read since Phase 2O Task 6; `default_consumes` is still
  specified-not-used.** `default_produces` is read as a **top-level catalog key**, not
  under `mapping` where this bullet first sketched it: the catalog that finally needed it
  (`spring-data-rest.yml`) declares no `mapping` at all — its rows come from a framework
  rule rather than from annotation attributes — and the contract belongs to the framework,
  not to any one annotation. `derived_resource` refuses a catalog of its own style that
  declares none, since nothing else could fill `produces` for a row no mapping wrote.
  What follows is the original statement of the pair, which still holds for
  `default_consumes`:
- **`default_consumes`/`default_produces` are specified here, not yet used**: a
  catalog-declared framework-contract default ([D01](D01-graph-schema.md) §4's evidence kind
  (b)) — a media type the framework enforces whenever a mapping declares none itself, rather
  than one read off any single annotation attribute. `spring-web.yml` and `spring-mvc.yml`
  deliberately declare neither key: Spring negotiates an undeclared mapping at runtime rather
  than enforcing a contract default, so filling one in here would misrepresent an undeclared
  mapping as a declared one. Left for the catalogs that do carry a real framework-contract
  default to declare when they are added.
- **Type-level media attributes are not read in 2E.** A class-level
  `@RequestMapping(produces = ...)` — Spring's own equivalent of `prefix_from` for media —
  is out of scope for this phase; only the method-level mapping annotation's own attributes
  fill `consumes`/`produces`. (No longer true past this phase: a class-level
  `@RequestMapping(produces = ...)` has been read off the prefix annotation itself since
  `202ea6b`, and a class-level default on a separate TYPE-level sibling annotation —
  JAX-RS's `@Produces`/`@Consumes` beside `@Path` — since `type_media_from_siblings`,
  spec 2026-09-18 §3b word 2, below.)

**Phase 2H generalises the vocabulary a fourth time, for a declaration whose name is
DEFAULTED and whose scope sits on the annotation itself.** Four keys, every one of them
optional and inert unless declared, so every catalog written before them derives
byte-identically:

```yaml
mapping:
  path_fallback: construct_name        # the declared name when every path_from alias is absent
  qualifier_from: [typeName]           # the SCOPE, read off the SAME annotation
  qualifier_separator: "."             # what joins a scope to the name it qualifies
  annotations:
    - { fqn: "…annotation.SchemaMapping", requires_qualifier: true }
```

- **`path_fallback` says what the declared name is when every `path_from` alias is
  absent.** Today's one word is `construct_name` — the annotated construct's own name —
  and it is a closed vocabulary rather than a boolean, so a second source is a new word
  here and an unrecognised one is refused. It exists because **an omitted attribute is not written into the annotation USE**
  — the declared default lives on the annotation TYPE (JVMS 4.7.22 `AnnotationDefault`,
  readable since W4) and never on the use that left it out, so a use reads NULL there:
  Spring GraphQL, DGS and MicroProfile all
  declare their field attribute `default ""` and all three mean "the method's name", so
  an absent attribute read as an empty string published a `resolved` endpoint addressing
  nothing — `path_from`'s own "wrong output rather than a missing one" failure reached by
  a second route. The fallback fires only on an empty suffix, which is the same fact as
  "every alias was absent".
- **`qualifier_from` reads a SCOPE off the same annotation that carries the name**, first
  present alias wins, scalar-or-array like every other read here, and
  `qualifier_separator` states what joins the two. It is deliberately not `prefix_from`:
  that reads a TYPE-level annotation through an entirely different join and composes under
  a separator rule of its own (`path_separator`, above), which dedupes the seam where this
  one does not. `@SchemaMapping(typeName = "Order", field = "lines")` composes
  `Order.lines`; a `@QueryMapping` carrying no `typeName` composes nothing. **The
  separator is catalog data and never a literal in the engine** — which punctuation
  separates a scope from a member is a framework's convention — so `qualifier_from`
  declared without a usable separator is refused, an explicitly EMPTY separator with it
  (`Parentmember` is not a composition anyone declared), and `qualifier_from` without
  `path_fallback` too, since a scoped declaration naming no member would compose a
  dangling `Parent.`.
- **`requires_qualifier: true` on one annotation entry says the annotation names a member
  OF a scope**, so a declaration under it has no address at all until the scope is found.
  Where neither the annotation nor its enclosing type states one, **the row is not
  derived**: the bare member name would read as a top-level identity, which is a
  different endpoint from the one the code declares, and `resolved`/`compiler` beside it
  would present that as observed. Silence is the honest answer — Spring can infer a
  resolver's parent type from a parameter, and that is a fact no annotation carries.
  Absent (false) on every annotation shipped before it.
- **A class-level annotation may state the qualifier once for every method the type
  declares**, read one level out through the same attribute list and the same join
  `prefix_from` uses. **The method's own value wins where both are present** — the nearer
  declaration is the more specific, which is the precedence every framework carrying both
  levels keeps. A type-level annotation still mints no row of its own, which is what lets
  one annotation play both roles without colliding with itself (the `prefix_annotation`
  precedent, unchanged).

**Phase 2I generalises it a fifth time, for a scope that composes into ONE token and a
scope whose ABSENCE the framework's own spec defines.** Two more keys, both optional and
both inert unless declared:

```yaml
mapping:
  qualifier_from: [namespace]          # the SCOPE, as before
  qualifier_format: qname              # …composed `{scope}name`, not `scope<sep>name`
  namespace_default: reversed_package  # …and what the scope IS when the attribute is absent
```

- **`qualifier_format` states a WHOLE composition where no single character can.** Today's
  one word is `qname` — the XML-namespace notation `{scope}name`, one bracketed token
  whose closing brace has no separator equivalent at all, which is precisely why it could
  not be spelled as a `qualifier_separator` (that key is refused unless it is exactly one
  character, because the seam dedupe trims a SET of characters). A closed vocabulary for
  `path_fallback`'s reason. **It is mutually exclusive with `qualifier_separator`**: two
  composition rules for one seam is one too many, and a file declaring both states no
  preference, so it is refused rather than resolved by a precedence nobody wrote down.
  `@PayloadRoot(namespace = "…/ws", localPart = "placeOrderRequest")` composes
  `{…/ws}placeOrderRequest`; an annotation on the same catalog carrying no `namespace`
  attribute composes no braces at all, which is what lets one mapping block carry two
  identity forms (a QName and an opaque action URI) with no engine branch.
- **`namespace_default` says what the scope is when the attribute carrying it is absent.**
  Today's one word is `reversed_package`: `"http://"` + the DECLARING TYPE's package
  tokens reversed and dot-joined + a trailing `"/"`, so `com.example.orders.soap` yields
  `http://soap.orders.example.com/`. It is a fact rather than a guess because the JAX-WS
  spec DEFINES that default — pinned against both reference implementations, which agree
  character for character (Phase 2I Task 2 checkpoint item 2). Two rules keep it honest.
  **It fires only where the scope-carrying annotation was actually found on the type**, so
  "attribute absent" and "annotation absent" stay different things — otherwise any class
  holding a matching method would be minted an endpoint. And **a class in the DEFAULT
  package derives NO scope**, because both implementations return null there: that
  refusal is part of the pinned algorithm, not a gap in it. A catalog declaring no
  `namespace_default` gets no scope, never a plausible-looking one (DR-6). Like
  `qualifier_format`, either word declared without `qualifier_from` is refused — both
  describe a scope, and neither means anything on a catalog that reads none.
- **The scheme lives in the engine, not the query.** `storage/` may not name a protocol
  (ARCHITECTURE §10), and a URI scheme is one, so `annotation_driven/words.py` maps the declared
  word to a `printf` template and the SQL composes only the package half into it.

**Phase 2I generalises it a sixth time, for a framework that exposes what a class DECLARES
rather than what an author marked, and for one that WITHDRAWS a declaration it marked.**
Two more keys, both optional and both inert unless declared:

```yaml
mapping:
  members: public_methods              # the class gate exposes the construct's public members
  annotations:
    - { fqn: "…jws.WebService" }                      # the gate, and the scope
    - { fqn: "…jws.WebMethod", requires_qualifier: true,
        unless: { attribute: exclude, equals: true } }  # …withdrawn where the flag says so
```

- **`members` says what a gated class exposes on its own, with no member-level annotation
  anywhere.** Two words, `public_methods` and `declared_type_methods` (below). It is the
  only word in the mapping
  block that derives rows for declarations carrying **no annotation at all**, which is why
  it is the most tightly fenced. **A member-level rule overrides it for the member it
  names** — one row per member, never two — and the override is keyed on the member
  *carrying* one of the catalog's annotations, not on that rule having produced a row:
  otherwise a declaration removed by `unless` below would be silently re-derived under its
  own construct name, making every withdrawal a no-op on a gated class.
- **Four things are not exposed members**, each excluded for a reason rather than a taste:
  a **constructor** (`construct_kind` says so, and the derivation admits only methods and
  functions), a **static** method (bound to the type, not to an exposed instance), a
  **synthetic** method (compiler machinery nobody wrote — and unlike fields, synthetic
  methods deliberately DO reach the fact stream, because the inheritance walk's bridge rule
  needs them), and a **non-public** one. The last two modifiers are read from `symbols.
  modifiers`, defaulted false where a scanner reports none (D00 §5a).
- **The gate is what makes the rule safe rather than catastrophic**, so it is checked:
  `members` is refused with no class gate at all, and refused without `path_fallback`,
  since a member carries no annotation and therefore no name attribute — every member row
  would compose the empty address. The gate may be the single `type_annotation`, or one of
  the catalog's own `mapping.annotations` found on a TYPE (the same type-level join a
  class-level qualifier reaches methods through) — which is the only form that can carry
  **two spellings of one gate**, since `type_annotation` is one fqn. That is how a
  `javax`/`jakarta` pair is gated without an engine change, and it closes for a scope the
  javax boundary a single-valued `prefix_annotation` still leaves open for a prefix.
- **`unless: {attribute, equals}` on one annotation entry withdraws the declarations the
  framework itself withdraws.** A closed SHAPE — exactly those two keys, anything else
  refused — rather than a closed vocabulary, because *which* attribute withdraws a
  declaration and at *which* value is the framework's convention. **An absent attribute is
  never the withdrawing value**: an omitted attribute is not written into the annotation
  USE — the declared default lives on the annotation TYPE (JVMS 4.7.22, readable since
  W4) — so the attribute reads NULL wherever it was left alone, and only a value actually
  written out withdraws anything. The comparison happens on the text `json ->>` reads every scalar
  back as, so a YAML `equals: true` matches a real JSON boolean in the bytecode without
  either side guessing at the other's type.

**Phase D adds the second member word, `declared_type_methods`** (spec 2026-09-22 §0a M-3,
`temporal-activity.yml`):

```yaml
mapping:
  members: declared_type_methods      # only members of a type carrying the gate DIRECTLY
```

- **It is `public_methods` plus one conjunct: the member's declaring type must carry the
  gate as a REAL annotation row, never the synthetic one the inheritance walk wrote.** The
  word exists because `public_methods` enumerates the *gated class's* members while the
  gate itself is inherited onto implementations — so a framework that exposes the
  **contract's** members, not the implementor's, publishes every public helper on every
  implementing class as an operation nothing polls for, at `resolved`/`compiler`. JAX-WS
  does not have that problem (the framework really does expose every public method of the
  annotated class), which is why one word could not serve both.
- **The two costs of misreading it are not symmetrical, which is why it is a closed
  vocabulary and not a flag.** Read as `public_methods` it costs one endpoint per helper
  method on every implementing class. Read as "no member rule" it costs the whole
  contract — every member of it, silently, because none of them carries an annotation to
  derive from.
- **It needs the gate in three places** on a catalog whose contract is an interface: in
  `type_annotation` (which is what runs the inheritance walk at all), as a
  `mapping.annotations` entry found on a TYPE (which is what gives the member rule a class
  to enumerate), and as `prefix_annotation` (which is what carries the gate onto the
  implementor). A catalog reaching for the word while leaving the ordinary prefix
  machinery inert declares `prefix_from: []` beside it.
- **Inherited members keep `A-M15`'s attribution**, which these words inherit rather than
  introduce: a member is attributed to the gate the walk started from, not to the base
  class that declares it, so a gated subclass of a gated base publishes the base's member
  once under each gate. `declared_type_methods` narrows WHICH members survive — every one
  of them is declared by a type carrying the gate directly — but it does not change WHICH
  GATE a surviving member is attributed to. So the base's own member still publishes once
  under each gate, and under the subclass's gate the attributed type is the SUBCLASS while
  the declaring type is the base. *(This bullet used to end "so for those rows the
  attributed type is the declaring type", which the sentence before it contradicts. The
  two coincide only where a gated type has no gated base.)*

**Phase D also adds four naming words and the two keys they read** (spec 2026-09-22 §2b and
§1d, measured by CP-30). All four join `path_fallback`'s closed vocabulary, at either level.
**The first three are reached only by a declaration that named nothing itself; the fourth is
not**, and the bullet below the table says why that asymmetry is the rule rather than an
inconsistency:

| word | composes | measured |
|---|---|---|
| `declaring_type_simple_name` | the simple name of the type the ANNOTATION sat on — the innermost name after the last package or nested-type separator | CP-30 Q1: the constructor takes the *interface's* `getSimpleName()` on the workflow branch and the reflected method's own name on every other |
| `declaring_type_qualified_name` | that type's fully-qualified name, `$` kept for a nested type — it is the qualified name, not a source spelling | M8: the default address is the declaring bean class's `toString()` |
| `prefixed_capitalized_construct_name` | `fallback_prefix_attr`'s value + the member name with its FIRST character upper-cased and the remainder untouched | CP-30 Q2–Q3: `substring(0,1).toUpperCase() + substring(1)`, and the prefix branch is the one an explicitly named member never reaches |
| `declaring_type_scoped_name` | that simple name + `fallback_scope_separator` + **the name that won** — the declaration's own where it wrote one, the construct's where it did not | CP-30 Q1: every branch but `WORKFLOW` falls to `Method.getName()` at offset 122, and CP-30 Q10: `@WorkflowInterface` declares no attribute at all, so no attribute-reading key can supply the scope |

- **`declaring_type_scoped_name` is the one word here that also composes around a name the
  declaration DID write, and the asymmetry is the rule rather than an inconsistency.** Every
  other word answers "what is the name when the annotation carried none", which is why
  skipping a named declaration makes `prefixed_capitalized_construct_name`'s edge free. This
  one answers a different question, because the scope in front of the name is **not a
  framework default**. Temporal's own name for a signal is the bare member name, or the
  annotation's own where it wrote one; the workflow type in front of it is spec 2026-09-22
  §1d's *identity* rule, and it exists so that two workflows' `cancel` are two endpoints. A
  scope applied only to the members that named nothing would leave `@SignalMethod(name =
  "Abort")` publishing a bare `Abort` — the colliding identity §2f refuses when the same
  string arrives from `WorkflowStub.signal("cancel", …)`. So the derivation hoists this one
  arm ahead of the named-nothing test; the composition still lives inside the fallback
  expression, so every catalog that does not declare the word derives byte-identically.
- **`fallback_scope_separator` is catalog data, never a literal in the engine**, for the
  reason `path_separator` and `qualifier_separator` already give: which punctuation joins two
  halves of an address is a framework's convention, and an engine that picked one would be
  naming a framework in code. Unlike `path_separator` it is **not** constrained to one
  character — nothing here trims a character set — and unlike `qualifier_separator` it joins
  a scope the declaration never states rather than one an attribute carries.
- **Two refusals**, `fallback_prefix_attr`'s own one key over: the word with no
  `fallback_scope_separator` that is a non-empty string composes `OrderWorkflowcancel`, one
  token that is neither half; the separator with no word reading it states a punctuation rule
  nothing runs. There is no third refusal, and the absence is deliberate — this word reads no
  annotation at all, so there is no `type_annotation` for it to be missing.
- **The attributed type is not the handler**, and the two come apart exactly where these
  words are needed: the declaration sits on the contract type while `handler` may be
  rebound to the implementor's own override (`resolves.direction`, §2c). Reading the
  handler's class would publish the implementor's name — a type no caller ever names.
- **`fallback_prefix_attr` names which attribute of the declaring type's `type_annotation`
  use carries the prefix**, and it is a key of its own rather than `prefix_from` on
  purpose: `prefix_from` feeds the prefix that joins the FRONT of every address the catalog
  composes, so a catalog naming it there would compose the prefix a second time onto every
  row — **including the explicitly named member that must not carry it at all**. Putting
  the prefix INSIDE the fallback branch is what makes that edge free rather than a flag:
  `chargeCard` under `namePrefix: "billing_"` is `billing_ChargeCard`, while
  `@ActivityMethod(name = "Charge")` under the same prefix is `Charge`.
- **Three refusals, none of them symmetry.** `prefixed_capitalized_construct_name` with no
  `fallback_prefix_attr`, or with one that is not a non-empty string, composes an empty
  prefix onto every row it names — an address that is a fragment of the one the framework
  serves. The same word with no `type_annotation` has no annotation row to read the
  attribute off, with the same result. And `fallback_prefix_attr` declared with no word
  reading it states a rule nothing runs, which a reader of the file would believe.
- **A declaration with no declaring type at all** — a free function ([D00](D00-fact-schema.md) §4) —
  composes NULL rather than an invented name. It is unreachable for any catalog that can
  sensibly declare one of these words, since the gate filter already drops a row whose
  enclosing type is NULL.

**Phase 2I generalises it once more, at `matches` level rather than inside `mapping`,
because the question is about the DECLARATION SITE rather than about naming:**

```yaml
matches:
  declared_on: interface     # …or `class`; absent applies the rules to either
```

- **`declared_on` confines a catalog's rules to declarations enclosed by one kind of
  construct.** It exists because one annotation family can mark two opposite things: a
  JAX-WS `@WebService` marks both the class that SERVES an operation and the generated stub
  INTERFACE through which a module CALLS one, and those are opposite directions of the same
  wire identity. Without it each of the two catalogs derives both rows, the pair then
  merges (§3), and a module is published as calling the very operations it serves. With it
  the annotation is partitioned between the two files and neither reaches the other's
  declarations.
- **A closed set of two words, `class` and `interface`**, and deliberately not the whole of
  D00's construct set: only a type encloses the methods this style derives from, so a
  member kind here would gate every row out and let a file say "this catalog derives
  nothing" by accident. An unrecognised word is refused rather than read as "no gate",
  because that reading is the dangerous one — it republishes a served operation as a called
  one.
- **Absent means either**, which is what every catalog written before this word declares,
  and what keeps their derivations byte-identical.
- **An OUTBOUND catalog declaring `declared_on: interface` subtracts every interface the
  module's own classes implement** ([D00](D00-fact-schema.md) §5a's
  `implemented_interfaces`). This is not extra vocabulary — it is what the gate already
  *means*, made true. Such a catalog describes client stubs, declarations whose whole
  content is "somebody else answers this"; an interface the module implements is the
  opposite claim, and one annotation family marks both (a `wsimport` stub and a
  hand-written service endpoint interface are annotated identically). Without the
  subtraction the pair derives an outbound row from the interface and an inbound one from
  its implementing class, the two merge (§3), and the module is published as CALLING an
  operation it only serves. With it the operation derives exactly once, from the
  implementing class, since a class-gated inbound catalog is untouched. **Scoped to the
  interface gate rather than to every outbound catalog**, deliberately: a Spring Cloud
  `@FeignClient(fallback = …)` names a local class implementing the client interface, and
  that interface is still a client — widening the rule would delete every Feign client
  declaring a fallback.
- **It YIELDS to a `resolves.direction` rule** (§2c, 2O Task 10). Where the catalog resolves
  a row's direction, the fence's coarser test — SOMETHING implements this interface — has
  already been answered more precisely, and subtracting the row would delete exactly the one
  the resolution flips. The subtraction stands wherever the resolution declines, and stands
  unchanged on every catalog that declares no resolution at all.

**Three catalogs, one engine change.** The forms are stated in framework-neutral words for
a reason that was tested rather than asserted: `spring-graphql.yml` introduced them, and
`netflix-dgs.yml` and `microprofile-graphql.yml` then rode them with **zero further engine
change** — DGS spells the scope `parentType` where Spring spells it `typeName`, and
MicroProfile has no scope at all, and all three differences are one line of YAML each.
That is §4's acceptance test run early, on one protocol, which is why the vocabulary grew
here instead of three framework special cases growing in the engine.

**Phase 2O generalises it one last way, and the generalisation is that a catalog may derive
NO ROWS AT ALL.** `corroborates` sits at `matches` level beside `mapping`, and a catalog
carrying it *without* a `mapping` derives nothing whatever — its entire contribution is
`service_identity` open questions:

```yaml
matches:
  corroborates:
    class_annotations:
      - org.springframework.grpc.server.service.GrpcService
      - net.devh.boot.grpc.server.service.GrpcService
```

- **Why an annotation can be real evidence and still mint nothing.** `@GrpcService` marks a
  class as serving something and names NOTHING else — no address, no verb, no member rule.
  The wire identity comes only from the generated class's own constants, which
  `supertype_derived` (below) reads. A row derived here would carry an invented address, so
  none is.
- **What it buys is the one case that style cannot reach**: a service implemented against a
  PUBLISHED stubs jar. The extends edge is the module's own fact, but the generated
  supertype's facts never arrive, so `supertype_derived` derives nothing at all — and
  without this block the outcome is SILENCE, which 2O design §1b rules out in as many words.
  A flagged class that no endpoint of this catalog's protocol names as a handler surfaces as
  a `service_identity` question instead, filed by the engine's `gaps` entry point through
  `resolve/passes/service_identity.py` (the same hand-off `supertype_derived` and `injected_client`
  use, and the reason it is a separate pass: the ledger is reset AFTER endpoint derivation).
- **A flagged class the match DID derive files nothing.** The corroboration asks one
  question of the finished table — "does any endpoint of this protocol name a method of this
  class as its handler?" — and is silent when the answer is yes. A version that filed
  regardless would put every correctly derived service in the ledger.
- **Inert for every catalog that declares none**, which is every catalog written before it:
  `gaps` returns an empty list and `run` is untouched. Malformed is REFUSED, not ignored —
  an unread key is indistinguishable from a typo, and a typo here silently restores the
  silence the block exists to remove.

**The 2026-09-06 vocabulary pass adds three words at once, and the "at once" is the point.**
Every generalisation above arrived alone, against whichever framework was in front of its
author — which is how a style **21 catalogs** share reached a state where three of them knew
their framework's rule exactly and could not say it. GUIDELINES §13.8's third-occurrence rule
fired on that (`docs/open-issues.md`, "The §13.8 stop rule fired in Stage 4"), and these three
words are its answer. **No word here is speculative: each names the measurement that forces
it**, and a fourth need found later re-triggers §13.8 rather than being pre-solved.

```yaml
mapping:
  path_from: [value]                        # …as before: the MATCHED annotation's aliases
  path_from_siblings:                       # …then these, in order, if none of those is present
    - { annotation: org.eclipse.microprofile.graphql.Name,        arg: value }
    - { annotation: jakarta.json.bind.annotation.JsonbProperty,   arg: value }
  path_fallback: construct_name             # …then this, as before — now a DEFAULT
  annotations:
    - { fqn: "…graphql.Query",    method: [query],    path_fallback: read_accessor_property }
    - { fqn: "…graphql.Mutation", method: [mutation], path_fallback: write_accessor_property }
    - { fqn: "…annotation.RabbitListener", container: "…annotation.RabbitListeners" }
```

- **`container` names the container annotation whose `value` array holds uses of that
  annotation** — the `scheduled_work` style's own key, one style over, and the same rule.
  **Forced by CP-16** (`scripts/probes/cp16_listener_destinations.md`, rows 2a–2f and 4a–4f;
  six versions across three frameworks): `@KafkaListener`, `@JmsListener` and
  `@RabbitListener` are each `@Repeatable`, and each framework's post-processor reads the
  container. javac writes the container and **not** the member (JLS 9.7.5), so a method
  carrying two listeners carries no listener annotation at all, the mapping join matches
  nothing, and **both** destinations vanish — silently, beside a single-listener neighbour
  that derives normally (`OI-36`). The engine reads each container use's `value` array and
  synthesizes one ordinary `{target, annotation, args}` row per folded use, before
  composition and before inheritance, so a folded use is an ordinary annotation everywhere
  downstream and **there is no container in the query at all**.
  - **The container need not be javac's, and this key does not ask whose it is.** CP-17
    (`scripts/probes/cp17_containers_and_class_level.md`, rows 2a/2b, 3a/3b and 6a/6b, at
    spring-pulsar 1.2.11 and 2.0.7) measured a framework that ships the container SHAPE
    without the language mechanism: `@PulsarListener` is **not** `@Repeatable`, and
    `@PulsarListeners` is an ordinary annotation declaring `value(): PulsarListener[]` for
    an author to write by hand. Its post-processor then registers the **union** of a direct
    `@PulsarListener` and every member of the container. A class file cannot tell the two
    mechanisms apart — the bytes are identical — so the engine reads them identically, and
    the union is what a real row plus the synthesized ones already are. This wording was
    narrower than the key until CP-17 measured the case; the key itself did not change.
  - **`value` is not catalog data.** JLS 9.6.3 requires a containing annotation type to
    declare exactly `value()` returning an array of the repeatable type, so it is the
    *language's* word; a key for it would let a file state something Java forbids. A
    hand-written container is under no such obligation, and one declaring its array under
    another name is unreadable here — a stated boundary in `docs/COVERAGE.md`, not a key.
    Each entry of the array is checked against the declared member fqn rather than taken on
    position — a container is an ordinary annotation whose `value` happens to be an array.
  - **Declared per ANNOTATION ENTRY, not per catalog**, and that is where the difference
    lives: `scheduled_work` names one annotation, this style names a list, and an entry
    claims a container only where one was measured. CP-16 measured `@Repeatable` on the
    listener annotations only; **CP-17 then measured the four the audit left open** (rows
    2e–2l, 3e–3l) and found `@SqsListener` in all three spellings, `@KafkaHandler` and
    `@RabbitHandler` neither repeatable nor accompanied by a container-shaped sibling — so
    those entries' silence is now a measured claim rather than an absence of evidence.
  - **It needs extractor capability 9.16** (`nested_annotation_args`), because a folded use
    is a nested annotation. A catalog declaring a container therefore `requires` it, for
    `spring-scheduling.yml`'s stated reason: a scanner that cannot read one must skip the
    catalog **visibly** rather than report part of a module's listener surface and stay
    silent about the rest.

- **`path_from_siblings` names name sources that live on OTHER annotations of the same
  declaration**, consulted **in the order written** and only where every `path_from` alias
  is absent. **Forced by CP-15** (`scripts/probes/cp15_mp_graphql_names.md`, rows 1a–1b and
  2a–2b): `OperationCreator.getOperationName` consults five sources in order and takes the
  first with a value — the operation annotation's own `value`, then `@Name`, then the
  `jakarta` and `javax` spellings of `@JsonbProperty`, then Jackson's `@JsonProperty`.
  `microprofile-graphql.yml` read the first alone, so `@Query @Name("allOrders")
  List<Order> orders()` was served as `allOrders` while we published `orders` — a wrong
  address, not a missing one (`OI-35`).
  - **The order is the rule, not a presentation detail.** The `iconst_N` indices of the
    source array ARE the order, and a set would not say which name a declaration carrying
    two of them is served under. So the key is a list, and the engine carries an ordinal.
  - **`path_from` first, then these, then `path_fallback`** — which is exactly the measured
    order, since row 1 puts the matched annotation's own value at index 0. **A framework
    that consulted a sibling BEFORE the matched annotation's own attribute cannot be stated
    in this grammar**; the boundary is in `docs/COVERAGE.md` rather than left silent, and a
    framework needing it is a fourth measurement, not a key to add now.
  - Read scalar-or-array, first present wins, like every other attribute read in this style.
    A closed SHAPE (`annotation` and `arg`, nothing else) rather than a closed vocabulary,
    for `unless`'s reason: which annotation renames an operation is the framework's own
    convention.

- **`produces_from_siblings`/`consumes_from_siblings` are `path_from_siblings`'s media
  twins**: the same closed shape, the same order rule, consulted only where every
  `produces_from`/`consumes_from` alias on the matched annotation itself is absent.
  **Forced by CP-18 row 1**: a JAX-RS verb annotation (`@GET`) declares no attribute at
  all, so the media types it publishes live on the siblings `@Produces`/`@Consumes`
  instead. The media that lands through this key is sorted and de-duplicated exactly as
  evidence kind (a) already is (`endpoints.consumes`/`endpoints.produces`,
  [D01](D01-graph-schema.md) §4). The class-level default — what a resource class states
  for the methods that state nothing themselves — is a separate word (Task 4), not this
  key. Spec 2026-09-18 §3b word 1.

- **`type_media_from_siblings` is the class-level media DEFAULT — `{produces: […],
  consumes: […]}`, each a `path_from_siblings`-shaped list, read off a TYPE-level
  sibling** (`@Produces`/`@Consumes` on a JAX-RS resource class) rather than a method-level
  one. **Combine rule: the method's own declaration wins whenever it is non-empty — its own
  attribute (`consumes_from`/`produces_from`) OR its own sibling
  (`produces_from_siblings`/`consumes_from_siblings` above) — and the class's default fills
  in only where the method said nothing at all, never a union.** Jersey
  `resolveProducedTypes` and Quarkus `EndpointIndexer` (line 725) both return the method's
  media types if present and the class's otherwise; **CP-18 row 5 / CP-19 row 2** measured
  it. Spec 2026-09-18 §3b word 2.
  - **A separate word from the class-level media `prefix_annotation` itself already reads**
    (`consumes_from`/`produces_from`, read a second time off the prefix annotation the way
    `prefixes` reads `prefix_from`/`peer_from` off it, since `202ea6b` — the 2E bullet above
    is corrected in place), **because the two frameworks put the class-level
    default on different annotations.** Spring's `@RequestMapping` carries both the path
    prefix and, when stated, `produces`/`consumes` on the SAME annotation —
    `prefix_from`/`peer_from`'s own reason for existing (the type-level annotation's
    attributes play more than one role). JAX-RS's `@Path` is the prefix annotation and
    carries no media attribute at all; the class-level media default sits on the SIBLING
    `@Produces`/`@Consumes` instead — which is exactly what forces a second read, keyed by
    `produces`/`consumes` rather than by the prefix annotation's own aliases.
  - Sorted and de-duplicated exactly as every other media source lands
    (`endpoints.consumes`/`endpoints.produces`, [D01](D01-graph-schema.md) §4).

- **Siblings inherit with the mapping, all or nothing — for a catalog declaring
  `inherit_siblings: all_or_nothing`, an inherited mapping brings the ancestor method's
  declared siblings with it, and ANY own annotation of the catalog's blocks inheritance
  for that method.** A closed key of one word, and OPT-IN (amended after the final
  review; it used to fire for any catalog naming a sibling list, and
  `microprofile-graphql.yml` names one — `OI-35` — under a framework with no such rule, so
  an implementor method carrying only its own `@Name` lost the inherited `@Query`). Any
  other word is refused by name (`rules/mapping_words.py`). Where declared,
  the inheritance walk (`effective_annotations.py::inherited_rows_over`) carries the
  annotations the catalog's `path_from_siblings`, `produces_from_siblings`,
  `consumes_from_siblings` and `protocol_hint.hint_annotations` lists name
  (`resolve/rules/effective_uses.py::_inherited_sibling_fqns`); where absent it hands the walk an
  empty set and nothing below applies. When the walk synthesizes an interface or
  superclass method's mapping onto an implementor method, it synthesizes that SAME
  ancestor method's sibling annotations beside it, and it does so only where the
  implementor method carries none of the catalog's annotations of its own, mapping or
  sibling. **That is JAX-RS §3.6 exactly** (`scripts/probes/cp18_jaxrs_api_and_implementations.md`
  row 8): *"if a subclass or implementation method has any JAX-RS annotations then all of
  the annotations on the superclass or interface method are ignored."* Forced because
  JAX-RS puts the path and the media BESIDE the verb — an interface's `@GET @Path("/{id}")
  @Produces("application/json")` inherited as `@GET` alone is a wrong address, not a
  missing one. A catalog declaring no `inherit_siblings` keeps the mapping-only own-check
  and the per-annotation merge it had — Spring's own rule, byte-identical — whether or not
  it names siblings.
  - **One module knows about inheritance — and only the SQL sees its output.** The
    synthesized siblings are ordinary annotation rows to `derive_endpoints.sql`, so the
    sibling reads (`path_from_siblings` and the two media words above) and the class-level
    default never learn that an inheritance happened — the same reason a composed or
    folded row is an ordinary row by the time the SQL runs. The hint pass is NOT among
    those readers (amended after the final review, `OI-92`): it folds the raw `annotations`
    table, and the synthesized rows never reach it — see the `protocol_hint` section's
    boundary.
  - **Agreement is measured on the whole set.** Two ancestors mapping one method — the
    shape a class overriding covariantly against both an interface and a superclass has —
    already yielded nothing where their verbs differed (ambiguous evidence, §8). Under §3.6
    the inherited unit is the ancestor method's whole annotation set, so the comparison is
    the whole set: an interface `@GET @Path("/a")` against a superclass `@GET @Path("/b")`
    agree on the verb and not on the set, and the target gets no row at all — never the
    verb with both paths beside it, which downstream would pick between on a tied ordinal.
    With no siblings declared every set is the mapping alone, which is today's comparison.
  - **The type-level gate already inherits.** The walk synthesizes a class's interface or
    superclass `prefix_annotation` onto the class when it carries none of its own, and
    `@Path` is both the prefix and the gate — so `controllers` admits the implementor
    with no second rule. Word 3 adds the method-level half only.
  - **The framework's own answer, kept.** Under §3.6 an implementor method carrying only
    its own `@Produces` — no verb — is not a resource method: its interface's annotations
    are ignored and it has no verb of its own. The walk reproduces that: an own sibling
    blocks inheritance, and with no own mapping nothing derives. That is the framework's
    result, not a gap.
  - **Boundary, measured: Quarkus REST diverges from §3.6** (`scripts/probes/cp19_quarkus_rest.md`
    row 6). `EndpointIndexer.collectEndpoints` walks self → superclass → interfaces and
    the FIRST class in that order whose OWN method declaration carries the verb wins the
    endpoint whole — every other annotation (`@Path`, `@Produces`, `@Consumes`) is then
    read off that winning declaration, and an implementor's own sibling without a verb of
    its own is ignored rather than blocking. Neither §3.6 nor a merge. The walk implements
    §3.6, the plain JAX-RS rule; `quarkus-rest.yml` states the divergence, and the
    override-without-a-verb cell is a COVERAGE row, not a rule here. Spec 2026-09-18 §3b
    word 3.

- **`inherit_unoverridden: true` — a concrete class serves the mapped methods it INHERITS
  without overriding, each under the class's own prefix.** A boolean, opt-in, and anything
  but `true` or `false` is refused by name (`rules/mapping_words.py`). Ruling
  8 of the 2026-10-30 object-identity design; switched on only where probe CP-58
  (`scripts/probes/cp58-inherited-mappings/RESULT.md`) measured the framework doing it —
  `spring-web`, `spring-mvc` (Spring MVC 6.2.18), `jakarta-jaxrs` (Jersey 3.1.11),
  `quarkus-rest` (Quarkus REST 3.40.1.1) and `micronaut-http` (Micronaut 4.7.6) — and on
  `javax-jaxrs`, which is the same JAX-RS dispatch rule under the older package and was not
  probed (its catalog comment says so). The measured behaviour, identical in all four:
  `OrderController extends CrudController` overriding nothing serves `GET /orders/list` and
  `POST /orders`; `ProductController` overriding `list` with `@GetMapping("/all")` serves
  `/products/all` and never `/products/list`; and a base that is itself a controller keeps
  its own rows beside its subclass's (`/base/list` and `/sub/list` both answer).
  - **Which methods.** For every class the module declares that is not abstract (an
    interface, an annotation type or an `abstract` class serves nothing — D00 §5a's type
    `modifiers.abstract`): every superclass method, transitively, whose name and descriptor
    neither the class nor a nearer superclass declares — the nearest declaration is the one
    that runs — then every interface DEFAULT method nothing in the class chain declares. An
    abstract or static interface method, and a compiler bridge, never count. Where two
    interfaces offer one method, the more specific one wins; two unrelated ones give
    nothing.
  - **Which mapping.** The inherited method's own, or the one the inheritance walk already
    carried onto it from ITS ancestors. Only a method that has one becomes a row.
  - **What the row is.** `{target: <the declaring method>, annotation, args, gate_type: <the
    class>}` in `$synthetic_annotations`. The handler stays the declaring method, because that
    is the code that runs; `derive_endpoints.sql` takes the prefix, the type-level gate, the
    peer and the class-level media from `gate_type` through the same `coalesce(gate_type,
    enclosing)` the member rule uses, so a class the catalog's gate does not admit derives
    nothing. One inherited method under two controllers is two rows with one handler, told
    apart by their paths and their own `row_id`s.
  - **The conditions are the serving class's.** The row records its serving class in
    `endpoints.served_by` ([D01](D01-graph-schema.md)), and `endpoint_conditions` reads the
    bean there (the handler's own where the handler is a bean): Spring reads conditions off
    the class it registers, and `@Conditional` is not `@Inherited`. So `OrderController`'s
    `@ConditionalOnProperty` reaches its inherited rows, and a subclass of a conditional
    controller does not take the base's condition.

- **`path_fallback` on an ANNOTATION ENTRY overrides `mapping.path_fallback` for the
  declarations that annotation matches**, and **two new words join the closed vocabulary**:
  `read_accessor_property` and `write_accessor_property`. **Forced by CP-15 rows 3a–5b**,
  row 5 *compiled and run* against both jars: the un-named-operation fallback is
  `MethodHelper.getPropertyName`, and **which transformation it applies is chosen by which
  operation annotation matched** — `@Query`/`@Subscription` take `Direction.OUT`, which
  strips `get` and `is`; `@Mutation` takes `Direction.IN`, which strips `set` and nothing
  else. One catalog-level word therefore makes one of the two annotations newly wrong,
  which §8.1 rule 1 forbids in as many words — that is why `OI-5` shipped a
  measured-and-wrong address for a month rather than a plausible fix.

  | word | strips | measured (CP-15 row 5) |
  |---|---|---|
  | `construct_name` | nothing | the construct's own name — unchanged, the word every catalog already declares |
  | `read_accessor_property` | `get`, `is` | `getOrders→orders`, `isActive→active`, `getX→x`, `get→get`, `gettotal→gettotal`, `getURL→uRL`, `setStatus→setStatus` |
  | `write_accessor_property` | `set` | `setStatus→status`, `getOrders→getOrders` |

  - **The strip's three conditions are the framework's own**, not a paraphrase that fits the
    examples: the name starts with the prefix, is **longer** than it, and carries an
    **upper-case character at the seam** — then the remainder is taken with its **first
    character** lowercased, never the whole of it. `getURL → uRL` is the case that tells
    this rule apart from every plausible paraphrase, and any encoding that does not
    reproduce it is not this rule.
  - **Which prefixes belong to which word is engine data**, the `namespace_default`
    precedent: a closed-vocabulary word owes the derivation a rule as well as a name, and
    the accessor prefixes are the *language's* bean convention rather than any framework's
    naming choice. What a catalog states is which direction an annotation faces, which is
    the framework's own fact.
  - **The catalog-level key stays**, as the default every entry declaring no override
    carries — so a catalog written before this word binds one value on every entry and
    derives byte-identically — and as the **only** word an unannotated `members` row can
    read, since such a row has no annotation to read an override off.

### `single_call`

One call carries the whole declaration. Arguments are addressed by position, which counts
the call's POSITIONAL arguments only: the facts write positional arguments first and keyword
ones after (ruling R27), so `arg1` of `option("--dry-run", is_flag=True)` is no argument, never
`is_flag`'s value, and a `*` argument at or before the position leaves it unread. The keyword
forms `{keyword: name}` and `{arg: N, keyword: name}` (design 2026-11-06-reading-decorators
§3a, approved) are read by the `fluent` captures, the `mount` block, a `request_params` entry
naming a call (§2's `fluent`, §2k), and a `single_call` row's `*_arg` keys, each through the one
reader `argument_slots.argument_slot`. The loader refuses a mapping under any `*_arg` key in another
shape, and on any other style, whose readers take a position only.

```yaml
style: single_call
matches:
  owner: org.springframework.web.client.RestTemplate
  methods:
    - { name: postForObject, http_method: POST, url_arg: 0, body_arg: 1, response_arg: 2 }
    - { name: getForObject,  http_method: GET,  url_arg: 0, response_arg: 1 }
    - { name: exchange,      method_arg: 1,     url_arg: 0, body_arg: 2, response_arg: 3 }
```

Each `methods` row is `{name, arity?, descriptor?, http_method | method_arg | neither,
url_arg | channel_arg, body_arg?, response_arg?, record_arg?, direction?,
path_from_argument_type?, channel_via?, address_arg_2?, lambda_arg?,
lambda_steps?, request_url?, address_parts?}`, beside the catalog-level `default_address?` and
`client_base?`, all described below.

**`http_method` is a literal when the catalog already knows the verb** — `postForObject` is
always a POST, so the catalog states it once. **`method_arg` is a position when the call
site carries it instead** — `exchange`'s verb is its own `HttpMethod` argument, an
`enum`-kind entry ([D00](D00-fact-schema.md) §5), so the catalog names the slot and the
engine reads the resolved value per call rather than assuming one. When a `method_arg`
slot cannot be resolved — the verb arrives in a parameter — the row still derives, with
`method` NULL and `resolution` `unresolved`: the call was made, only its verb is unread.
**A `method_arg` may read a string** (plan 3 R10: `requests.request("get", u)`,
`client.stream("POST", u)`): a string literal is the verb, and a non-literal stays NULL
`unresolved` as above. **`case: upper`** inside the `method_arg` (plan 3 R15; the word a
`fluent` verb list uses) says the library
upper-cases the string before it sends it (`prepare_method`, httpx's `Request.__init__`, probe
"Verb case"), so `"get"` is a GET; absent, the string is read as written.
**`body_arg` may be a LIST of slots** (plan 3 R11), `[{keyword: content}, {keyword: files}, …]`
in the library's own precedence (probe "Several body keywords"): the first slot the call writes
is the body. A call writing none of them has no body and the row stays resolvable, as one with
no `body_arg` is; a slot written as `None` still counts as written (OI-426).
**`channel_arg` may be a LIST of slots too** (ruled 2026-12-02, option A), read with the same
rule: `[{arg: 0, keyword: topic}, {arg: 1, keyword: subscription}]` takes the first slot the call
writes, as Beam's `ReadFromPubSub` takes a topic or a subscription. A call writing none has no
argument and the row is `unresolved`, not dropped. A list beside `channel_via` or `address_arg_2`
on one row is refused at load.
**`channel_arg: all_strings`** (ruled 2026-12-28, D4) reads each positional argument of the call as
a destination of its own: `KafkaConsumer("orders", "audit")` gives two rows, and a call with no
positional argument gives none. An argument that is a list is one destination for each member, as
a single `channel_arg` is. Refused at load beside `channel_via`, `address_arg_2` or `address_parts`.
**`channel_arg: receiver`** (ruled 2026-12-28, D4) is for a call on an object that holds its own
destination: `queue.send_message(...)`. It needs a `channel_via` on the same row: the entry names the
call that makes the object, and which argument of that call is the destination.
`body_arg` and
`response_arg` are optional: `getForObject` has no request body, and a `void`-returning
call has no response to root.

**`arity` restricts a row to call sites with exactly that many arguments.** A row without
it matches every overload, so the shipped 2C catalogs parse unchanged; a catalog that
needs to tell `send(topic, payload)` from `send(topic, key, payload)` apart writes one row
per arity instead.

**`descriptor` restricts a row to ONE overload, by argument type.** Arity cannot separate
`convertAndSend(String routingKey, Object message)` from `convertAndSend(Object message,
MessagePostProcessor after)` — same name, same owner, same count — and where a row reads an
ADDRESS out of a position, matching the wrong one publishes a message payload as a wire
destination. The value is the overload's erased JVM method descriptor, and its
**PARAMETER portion** is compared against the call site's own `target.descriptor`
([D00](D00-fact-schema.md) §5); `javap -s` prints it.

*The whole string was compared until F2 §4.1.* JLS 8.4.2 identifies a method by its name
and parameter types — the return type is in the descriptor and is not part of the
signature — so comparing it tied every row to a library version by accident: a library
that changes a return type changes nothing in its callers' source and the descriptor
entirely, and every Spring Kafka 2.x producer derived nothing against rows declaring the
3.x `CompletableFuture`. **What this means for an author:** a row whose declared RETURN
type is wrong now still matches, so it is no longer a silent-failure shape; a row whose
declared PARAMETERS are wrong still is, and that is what the paragraph below is about.

It is validated at load to open with `(` and to contain `)`, because a descriptor no call
can equal fails INVISIBLY.

**Declaring one on any row CLAIMS that (name, arity) for every row.** A call at a claimed
arity whose descriptor matches no row derives **nothing** — it does not fall through to a
descriptor-less sibling, because falling through is exactly the fabrication the key exists
to stop. So a catalog adding `descriptor` to one overload accepts an under-report on the
others until it declares them too, and that under-report belongs in `docs/COVERAGE.md`
(§8). Arities no row claims are unaffected: `spring-rabbit-template.yml` declares
descriptors at arities 2 and 3 and none at arity 1, whose `convertAndSend(Object)` has no
sibling to collide with.

**`channel_arg` is an alias of `url_arg` for protocols whose identity is a destination
rather than a URL** — a topic or queue name in place of a path. Declaring both `url_arg`
and `channel_arg` on one row is a `CatalogError`: the two name the same capture, and a row
naming it twice is a broken catalog, not two different pieces of evidence. The two are an
alias in the *grammar* only, never in how the capture is read: a `channel_arg` value is a
destination expression, recorded verbatim as `path` with `peer` always NULL, while
`url_arg` still splits an absolute URL into peer and path (CP-2). SQS's canonical
destination is a whole queue URL
(`https://sqs.us-east-1.amazonaws.com/123456789012/my-queue`), and splitting it would
record a destination nothing could send to plus a peer no messaging fact ever carried.

**`client_base`, `request_url` and `address_parts` — a call issued on a client that holds a
base** (spec 2026-10-26 §3d, §3g items 2 and 4). A `single_call` catalog may declare
`matches.client_base` exactly as a `fluent` one does (§2's `fluent`, read by the same
`shapes/client_base_key.client_base_of`, usually merged from a `client_model`, §1g), with
`client_arg` the position of the client in the matched call itself, or `receiver` (plan 3 R8, the
word `fluent` has): the object the call is made on. **A call whose facts name no owner is read
as a call on the owner the receiver binding settled on** (plan 3 R9,
`effective_calls.bound_positions`; `self.session.post(…)` on a field the scanner wrote no type
for) — only where EVERY settled path names one and the same owner at `resolved`; a disagreeing
or unsettled path leaves the site unowned, which is the true answer. **The map is `single_call`'s
alone**: `fluent` and `combinator` read `effective_call_sites` as the facts wrote it, so a
fluent or combinator chain on an untyped field is still not owned (OI-422). A JVM module's
facts name every owner, so its map is empty. A relative address read
in full then joins the base of the client at that position, by the one shared decision
`fluent` makes too (`shapes/client_base.against_client_base`): an absolute address is the
whole address, a relative one is joined, a configuration base is carried at `partial`, and
where no base is read or the join declines the address is kept at `unresolved`. The joined URL
keeps the row's shape — whole in `path` for a `channel_arg` row, split by CP-2 for a
`url_arg` row. Two row keys refine it:

- **`request_url: {scheme, port?}`** is what the call sets on its request's URL before its
  address is read — Ktor's `ws("/chat")` the scheme `ws`, `wss("/chat")` the scheme `wss` and
  the port 443 (CP-54 rows 95-108). The joined address then carries that scheme, and the
  call's port where it sets one or the base's otherwise (the base's own, or its scheme's
  default), written only where it differs from the call's scheme's default — so `ws("/chat")`
  over `https://api.example.com/v1/` is `ws://api.example.com:443/chat`. The defaults are the
  client base's `default_ports` (§2's `fluent`); a row declaring `request_url` on a catalog with
  no `client_base`, or naming a scheme `default_ports` does not, is refused at load. An absolute
  address is sent as written; a protocol-relative one declines (CP-54 row 113 measured one
  call only). A configuration-key base (`${chat.url}`) is carried as `fluent`'s is,
  `${chat.url}/chat` at `partial`, WITHOUT the scheme rewrite: the deployed value's scheme and
  port are unknown.
- **`address_parts: [i, …]`** names the positions of a call's OTHER address parts — a scheme,
  a host, a port — beside the one `url_arg`/`channel_arg` reads (Ktor's `webSocket(method,
  host, port, path)`, `sse(scheme, host, port, path)`). Where any of them is given (anything
  but a `null` argument), the address is assembled from parts, which no rule here does: the
  part read is kept, `unresolved`, and never joined to the base, which a given host replaces
  (CP-54 row 109). With every part `null`, the address joins the base — **as a PATH, never
  parsed as an address**: Ktor hands it to `setEncodedPath`, not `takeFrom` (CP-54 rows
  124-134), so the text the code states is split on `/` into segments and joined as a relative
  address's segments are (`join_url`'s `path_only`). `//x/y` is the path `//x/y` on the base's
  host, a whole URL replaces the base's last segment like any path without a leading `/`, and
  the base's query follows. A path carrying `?` or `#` is kept, `unresolved` (Ktor writes it
  as it stands; how a base's query follows it is not measured), and so is one the code does
  not state as text.

**`channel_via` reads a destination the consuming call's own argument position never names
directly** — `session.createProducer(session.createQueue("raw-audit"))`'s topic lives on
`createQueue`'s own argument, not `createProducer`'s.

> **WHAT THIS KEY MEANS SINCE 2026-10-17, and it is no longer a one-hop follow.** The
> paragraphs below describe the mechanism as it shipped: one `source` link, to a call whose
> `owner`+`method` a form names. Tasks 8 and 9 of the value-resolution work replaced that
> follow with the backward value walk (`resolve/values/`), which crosses as many links as
> the code does and has no cap. **The ladder's ORDER is unchanged** — the literal argument
> is still read first and the declaration is consulted only when that read did not resolve —
> and so is the syntax, which is why this note exists rather than a rewrite.
>
> What the declaration now does is **restrict** rather than direct: it names the producers
> that may identify this position, and still says which argument of them is the value. The
> distance is the walk's; both of those are MEANING, which stays catalog data (spec §1e).
> **So do not read a `channel_via` on a migrated catalog as "follow one hop".** It cannot
> be deleted on the grounds that the walk replaced it, and spec §2a carries that correction.
>
> The restriction is load-bearing, and two shipped guards measured it. Given the whole
> hoisted identity table instead of a row's own producers, `fluent` published a destination
> the row's form never reached: `fluent.url-via-follows-only-a-declared-call` survived its
> mutation and `test_an_element_no_declared_form_reaches_is_unresolved_on_its_own` failed.
> `single_call` can safely read the shared table because Task 8 gave it a TYPE GATE keyed on
> its rows' declared parameter type (`type-models/conformance.yml`); 22 of `fluent`'s 29 hop
> rows declare no descriptor, so that gate cannot govern them and the row's own forms are
> what remain. Even in `single_call` the row's declaration is still read, as the flag
> deciding whether the walk is consulted at all.
>
> `arity`, `descriptor` and the first-match-wins order below all still hold, and they matter
> MORE than before: an identity entry without the descriptor its form declares matches an
> overload whose argument 0 is something else entirely, which is a wrong address at
> `resolved`. A row declaring it is `[{owner,
method, arg: int | {arg?: int, keyword?: str} | "all_strings", arity?: int}]`, each form tried in the order written until
one's `owner`+`method` (and `arity`, where the form names one — the linked call's argument
count, which tells two overloads apart; §4's `url_via` is where it was first needed) reach
the argument's own linked call site (the same value-id join `call_wrappers` uses, §2h,
generalised to any named method rather than only `<init>`); `arg`
an integer or a `{arg, keyword}` slot reads that one argument off the linked call, verbatim, and `arg: "all_strings"`
reads every one of its string-kind positional arguments as its own resolved tuple — one row
per element, plus one trailing unresolved tuple if any element failed to resolve, never a
per-element guess. **The ladder tries the literal argument FIRST, `channel_via` only as a
fallback**: some APIs genuinely overload a destination-taking method with both a
literal-string form and a linked-instance form, so a `channel_via`-declared row still reads
the captured position directly before ever following the link, and only falls back once
that direct read is not a resolved string literal. `channel_via` without `channel_arg`/
`url_arg` on the same row is a `CatalogError`: it says *how* to read a position the row has
to name first. **`channel_via` together with `url_arg` is a `CatalogError` too** — it pairs
with `channel_arg`'s verbatim reader, since a linked call's own argument is read as a
destination (`peer` always NULL), and a row asking for CP-2's peer/path split as well would
have one destination read two incompatible ways depending on which rung of the ladder
answered. This same ladder — literal first, linked call as fallback — is what `fluent`
and `interface_implementation` (both below) read a `channel`/`channel_arg` position through
too. **Every entry is also hoisted into §1f's estate-wide identity table**, where the same
three fields are declared once per producer instead of once per consumer.

**A `channel_via` entry may name `class_arg`: where an inbound key's class is read** (spec
`2026-11-05-in-process-dispatch-design.md` §2, from `2026-11-04-akka-pekko-actors-design.md`
§3a, §3d item 6). A Receptionist service key or a sharded entity type is a name and a class,
two arguments of one producing call (`ServiceKey.create(Command.class, "stock")`): the
entry's `arg` names the name and its `class_arg` the class literal of what the key
addresses. **The class is read from that same call in the same walk**: where the walk reaches
the producer through the hoisted entry (§1f), it reads `class_arg` in the calling context
the name was read in and answers the name carrying the class
(`value_index.Answer.carried_class`), so two keys built by one helper from its two callers stay
apart without any pairing afterwards. A key whose class is not a class literal on any agreeing
path carries none: a class not read. Checked at load (`entry_identities._check_class_arg`): an
argument index, other than `arg`, on a `channel_via` entry only. **It is a fact about the
producer**, like `arg`, so it sits on every entry naming that producer — an outbound row's
too, where nothing reads it — and reaches a row through the hoisted table even where the row
names only the key's first step (`init(Entity.of(KEY, …))`, whose `channel_via` names
`Entity.of` alone, as the type gate requires of a row's entries):

```yaml
    - { name: entityRefFor, arity: 2, direction: outbound, channel_arg: 0, descriptor: "…",
        channel_via: [{ owner: …javadsl.EntityTypeKey, method: create, arg: 1, class_arg: 0 }] }
```

The engine still writes the row with the registering method as `handler`; after the
registration pass, `resolve/dispatch_hops.record_key_handlers` re-runs that one walk per
registering site and replaces each inbound row of the catalog with one row per handler a
value of the class, or of any subtype of it, reaches (`dispatch_cases.served_cases`:
the hop's match rule asked per candidate class, so a row and a hop always agree), the rows
differing only in `handler`, as a route with two handlers is two rows (§5's insert, through
`derive_call_endpoints.sql`). A class reaching no handler, or not read, leaves one row with
`handler` NULL. Every inbound row of a catalog any of whose entries names `class_arg` is such
a key row, **including the rows of entries that name none** (one `class_arg` anywhere in the
catalog turns all of that catalog's inbound rows into key rows, so a key without a class
belongs in a catalog of its own); one with no `channel_arg` is refused at resolve (every inbound row of such a
catalog is replaced). A row whose catalog names no `class_arg` —
a classic pub-sub `Subscribe`, which takes any value — keeps the method that subscribed.

**`lambda_arg` and `lambda_steps` read a destination the call site has no position for at
all** (`OI-74`, W57) — the whole send handed over as one builder lambda:
`sqsTemplate.send(to -> to.queue("shipments").payload(event))`. Every position such a row
could name is the lambda itself, so `lambda_arg` names which argument that is and
`lambda_steps` names the builder methods called INSIDE it, each with the positions it
carries: `[{ method: queue, channel_arg: 0 }, { method: payload, body_arg: 0 }]`. A row
declaring one without the other is a `CatalogError` — one says which argument, the other what
to read in it, and a row with only one names no readable position at all. So is a step
declaring no `method`, a step declaring neither `channel_arg` nor `body_arg`, and a step
declaring `url_arg`: a destination read inside a builder is an opaque CHANNEL kept whole, and
CP-2's peer/path split has nothing to say about it.

**Reading the body is reading, not guessing, and the STEP NAME is what makes that true.** The
lambda is one argument of one call, the fact stream names the synthetic method it compiled to
under the symbol that argument carries, and that method's own call sites say which builder
method received which literal — there is no ambiguity about whose builder this is. What there
would be, without matching the name, is a fabrication: `SqsSendOptions` declares seven methods
and four of them take a string, so a reader taking the first literal in the body would publish
a trace header as a queue. One hop only, and no chain linking: a `single_call` row reads
declared positions off named methods, which is exactly what happens here, and a lambda reached
from inside a lambda is not followed. *`fluent` solved the same defect at `OI-73` by folding a
lambda body's captures into a chain; the vocabulary differs because the engines differ, and
the bare-descriptor lookup — `call_sites.caller` carries module coordinates a call argument's
`symbol` does not — is shared.*

**`mapping.duplicate: conflict` says the framework REFUSES two handlers on one address**
(F5 §6.1, W28), and its absence — which is every catalog but `spring-web` and `spring-mvc` —
says several handlers there is ordinary. `@KafkaListener` on a class with `@KafkaHandler` on
its methods dispatches by PAYLOAD TYPE, so a topic served by two methods is correct and
reporting it would be a rule mirrored onto a set it does not describe. Spring MVC is the
other case: `AbstractHandlerMethodMapping$MappingRegistry.validateMethodMapping` throws
`IllegalStateException` at startup, so the application does not run.

Two more keys ride with it, and both exist to keep the finding honest rather than to produce
one. **`discriminators` names the conditions `RequestMappingInfo.equals` compares that are
not already columns on the endpoint row** — `params` and `headers`. They are read from the
EFFECTIVE annotation set, the same one the endpoint row derived through, so a discriminator
composed into a module-local meta-annotation, folded into a repeatable container, or
declared on an interface method the class implements is not read as absent. Class-level and
method-level values UNION, because `ParamsRequestCondition.combine` adds one expression set
to the other, so two methods inside one `@RequestMapping(params = "v=1")` class still
conflict with each other while neither conflicts with a method outside it. **The same two mapping
attributes, read as REQUIREMENTS, are `mapping.request_requirement_attrs: { params: param,
headers: header }`** (spec 2026-09-19 §5c) — attribute name to `kind`, `param` because the
parameter condition reads the query string and a form body through one API — one
`endpoint_metadata` row per expression, parsed as `AbstractNameValueExpression(String)`
parses it (CP-25 row 13): `name` → `required`; `name=v` → `required`, value `v`; `!name` →
`absent`; `name!=v` → `optional`, the excluded value lost (no column says "not v"; stated).
Class and method UNION as `discriminators` does, off the same effective set. A `headers`
expression naming `Accept` or `Content-Type` (case-insensitive) writes no row:
`HeadersRequestCondition.parseExpressions` drops both and Spring reads them as
produces/consumes instead (A4, CP-25 row 4). The mapping's keys are attribute names, its
values one of `header`/`query`/`cookie`/`param`; anything else is refused at load (§2k).

**`mapping.conditions` is gone (2026-10-22, `conditional-beans`).** PR #61 declared here the
class-level annotations under which a catalog's inbound rows exist; a controller is a bean,
and the same annotations condition every bean, so the vocabulary moved to the Spring bean
model (`profile`, `property` and `other` under `conditions`, §1c) and one pass
(`resolve/passes/bean_conditions.py`) writes `bean_conditions` ([D01](D01-graph-schema.md)) for every
bean, of which `endpoint_conditions` is now a view. A block of this name on a catalog is
ignored (§1c, "Migration"). What it evaluates and what it reports `unresolved` is the spec's
§2c and the probes' (CP-42, CP-43, CP-44, CP-45).
**`custom_condition`
names the framework's handler-mapping type**, whose subclasses may register a condition that
is code rather than an attribute: a module declaring one is left alone entirely, because a
conflict named against a service that starts perfectly well is a claim and a missing finding
is not (NFR-2).

**A row declaring neither `http_method` nor `method_arg` is verbless by declaration** — a
topic has no verb. The row derives `method` NULL without penalising `resolution`, exactly
as `method_arg`'s own unresolved case does; resolved verbless rows dedup on `(protocol,
direction, path)` rather than on a method-inclusive key, since there is no method to
distinguish them by.

**`direction` on a row overrides the catalog's declared direction** — Pub/Sub's
`subscribe` is inbound even inside an otherwise outbound file. On an inbound row, the
deriving method lands in `handler`, not `caller`: it is the consumer, not the caller.

**`record_arg` names an argument whose linked constructor carries both identity and
payload** — `send(ProducerRecord)`'s one argument names the record, not the topic or the
value directly. It resolves through the catalog-level block `record_wrappers: [{type,
channel_ctor_arg, payload_ctor_arg, descriptor?}]`, where `payload_ctor_arg` is an integer
position or the string `last`.

**`descriptor` names the one overload an entry is about, and a type may declare several
entries**: the constructor is found first, then the first entry whose `descriptor` matches
it answers, and an entry declaring none matches any — the first-match rule `channel_via`
already uses. It exists because `last` is a claim about a type's WHOLE constructor set and
one measured set disagrees with it: `ProducerRecord` declares six constructors and two of
them — the ones whose final parameter is `Iterable<Header>` — put the record's headers
last, so `last` published the headers as the payload there
(`scripts/probes/cp34_producer_record_ctors.md`, kafka-clients 3.6.2). Arity cannot
separate them: two five-argument overloads answer differently. A linked constructor no
entry matches derives no channel and no payload, which is the honest answer for an overload
nobody measured.

**Every entry is also hoisted into §1f's identity table**, as the record type's `<init>`
with each declared position, its role and its `descriptor` where it declares one — the same
thing `call_wrappers` (§2h) does, and the three shipped blocks are byte-identical, which is
the duplication §1f ends.

**`path_from_argument_type` names the operation off the PAYLOAD rather than the address**
(2I design §4). Some protocols address every operation at one URL and distinguish them by
what is sent: a SOAP call's identity is its payload's root element, stated on the payload
*type*, and the call site itself names no type at all — its argument is a bare `parameter`
([D00](D00-fact-schema.md) §5) and its target descriptor is the erased `Object` such APIs
declare. The rule is `{arg, annotation, name_from, qualifier_from?, format?}`: the argument
at `arg` must be a bare parameter reference, its declared type comes from the caller's own
signature (one hop, the join `parse_binding` already makes for the same argument kind), and
`annotation`'s attributes on that type give the name and, where declared, the scope it sits
in. `qualifier_from` and `format` are declared together or not at all — a scope with no
stated composition is half a rule — and `format`'s one word today is `qname`, the same
`{scope}name` bracketing `annotation_driven`'s own `qualifier_format` composes.

Three consequences follow, and each is a refusal rather than a convenience. **The address
stops being the identity**: a row declaring this reads its url argument for `peer` only,
WHOLE and unsplit (an address fed from configuration is a `${...}` expression with no
authority half to take, and two deployments on one host are two peers), leaving `path` to
the operation. **An absent attribute derives no operation** — a framework's own default
for one is never written into the annotation USE (it lives on the annotation TYPE, JVMS
4.7.22, emitted since W4), and a scope defaulted from a schema is not in the class file at
all, so the row is `unresolved` rather than carrying a plausible-looking
address. **The resolved type is the payload**, so the row describes its request without a
`body_arg` — *which used to be the point: a declared body capture over a bare parameter
failed and dropped the row's `resolution`, so this rule was the only way to read such a
payload and keep the row resolved. `OI-77` removed that, and a body capture reading a
parameter now resolves to the caller's declared type like any other; the rule remains
because the identity and the payload are one read here, not because the alternative
fails.* The type answers only once `annotation` has been
found on it: a type carrying none is not evidence of a payload, whatever sits at that
position. `path_from_argument_type` beside `record_arg` is a `CatalogError` (the record IS
the payload source), as is any malformed or unrecognised rule.

**`default_address: {method, arg}` is the address a client was CONFIGURED with**, for the
overloads that carry none — a `WebServiceTemplate` whose `setDefaultUri` was called in its
holder's constructor. Catalog-level, because it describes the `owner` rather than one of
its methods, and applied only to rows naming no `url_arg`/`channel_arg`/`record_arg`/`lambda_arg` of
their own: a declared position is the call's own answer and always wins. The lookup is
CONFINED TO THE TYPE THAT MAKES THE CALL, and that boundary is the soundness argument —
nothing links a call's receiver back to the field holding it (a receiver is a value id,
meaningless outside its own method), so what can honestly be said is that the type making
the call also configures the client in its own body. A client configured in another class
resolves to nothing; so does a type whose setup calls hand over two different addresses,
because two candidates are not an address. The argument found is read through the field
ladder (§2j) exactly as an address written at a call site is.

Per matching call site: `path` is the url argument's string literal — the template
verbatim, placeholders and all, because the template is the wire identity — and
**`resolution` is `resolved` when it did and `unresolved` when it did not; the row still
derives either way**, because "this method calls something over HTTP" is true and useful
on its own. `direction` is `outbound` by default, or the row's own `direction` where
declared; an outbound row's deriving method lands in `caller`, an inbound row's in
`handler`, per the rule above. `peer` is NULL (§2d); `evidence` is `compiler`. Rows enter
the same `endpoints` table as every other style, merging and counting the same way.

### `fluent`

The request is assembled across several calls, so one value must be followed through a
method body — a join in the derivation over each `result → receiver` link a `call_site`
fact carries ([D00](D00-fact-schema.md) §5), read within one method.

```yaml
style: fluent
matches:
  roots:
    - { owner: org.springframework.web.reactive.function.client.WebClient, method: get,  captures: { http_method: GET } }
    - { owner: org.springframework.web.reactive.function.client.WebClient, method: post, captures: { http_method: POST } }
  steps:
    - { method: uri,        captures: { url: arg0 } }
    - { method: bodyValue,  captures: { body: arg0 } }
    - { method: body,       captures: { body: arg0 } }
    - { method: bodyToMono, captures: { response: arg0 } }
    - { method: bodyToFlux, captures: { response: arg0, response_is: array } }
    - { method: header,     collects: { kind: header, name: arg0, value: arg1 } }
  terminal: [retrieve, exchange]
```

**A verb argument may be a static field** (spec 2026-10-26 §3a). A root or step that
captures `http_method: argN` reads the argument as a string literal; where the library hands
its builder a verb constant as a `getstatic` instead (Ktor 3.6.0's `setMethod(HttpMethod.Put)`),
the argument is an `enum`-kind one (a field typed as its own owner, D00 §5; `field`-kind for a
static field of another type) and the catalog names the fields in
`matches.verb_values: { fields: { "<owner>#<field>": <verb> } }` — the same table, keys and
reader `combinator`'s `vocabulary.verb_values.fields` uses (§2's `combinator` style). A field
the table does not name is no verb: `method` NULL at `unresolved`, never the root's default. A
`verb_values` holding anything but `fields`, and a key that is not one owner and one field, are
refused at load.

**A verb list** (plan 2026-11-08-python-fastapi-inbound N8, `fastapi.yml`'s `api_route`):
`http_method: { keyword: methods, absent_value: GET, case: upper }` — an argument reference (`{keyword:
name}` or `{arg: N, keyword: name}`) beside either or both of two keys — reads the argument as a
list of verbs. A list or set the code writes gives one row per element, a repeated verb once (an
enumerable set is exact). A list that is not all string literals (an element that is a
parameter) is read through the value walk: one row per verb it reads, and one row with `method`
NULL at `unresolved` for what stays unread. A container a module name holds (`methods=VERBS`) is
not read element by element: the code may change it after the write, and the facts cannot show
that it does not (they state no index store, `del` or change in another file, and write a tuple
and a list alike), so it is one row with `method` NULL at `unresolved`. **`absent_value`** is the verb where the argument is not written or the
code writes `None` (the framework's default). **`case: upper`** respells each verb as the
framework does before it serves it (the only case word). An EMPTY list derives no row and is
filed as a `refused_registration` open question (reason `no_methods`): FastAPI asserts a route
has a method. A refused registration whose path was not read is filed too, its path NULL. The
rendered question says the framework raises when the route is registered, at import, so the
application does not start. A verb list with any other key, no keyword, an empty `absent_value` or
another `case` is refused at load.

**`matches.response: { excludes: [<type>, …] }`** (N9) reads
the response of an inbound row whose `response` capture writes no argument from the handler
instead, FastAPI's rule where `response_model` is not
written. A capture whose argument is written keeps the capture's rule: the type it names, an
explicit `None` being no response at `resolved`. From the handler:
- **Its written return type**: no response where it is an `excludes` type or a subtype of one
  (by the module's type hierarchy; a type whose supertypes were not read is neither); the
  descriptor the type roots at otherwise, which is no response for a type that reaches no wire
  (the `None` type, a generator's iterator) — the `annotation_driven` response rule. A union
  naming an `excludes` type beside others derives no row and is filed as a
  `refused_registration` (reason `invalid_response_type`): FastAPI cannot build a response
  field for it. Any other union, and the unknown type (`Any`), name no one type: the response
  is not read.
- **No return type written**: the one type every value the handler returns is, a construction
  being an instance of its class. Every value an `excludes` class (or subtype) is no response;
  such a value beside others, several types, or a value whose type is not read, leave the
  response not read.
- **The handler not read** reads no response.

A response not read here leaves the row's address read and its response column NULL, so the
row is no surer than `partial` (where checkpoint ruling I1 drops an unread written capture to
`unresolved`). Anything but the one form is refused at load.

**A response written as a module name** (`response_model=Out`, `Out` imported from another
file: a `field`-kind argument) is the class that name holds, read through the value walk on the
chain's own path, where every path answers the same type. **A response written as a type form**
(`response_model=ListResource[Order]`, `list[Order]`: the value of a `<form>#__class_getitem__`
call, D00 §5a) is the type the form names, with its arguments, each a class, a name holding one,
or a form in turn (plan 2026-11-08-python-fastapi-inbound R24, `payload_rooting.type_form_reference`),
**where the form's owner is a class**: one the module declares, or one the shape model's
`known_types` gives a wire type (`list`). `Optional[X]` and `Union[...]` are the language's
special forms, no class, so a value naming one, or holding one anywhere (`list[Optional[X]]`, an
alias of a union), is not read here (task 9 review M3). A subscript of a class imported from
another file, which the scanner writes `__getitem__`, is the same form where the walk reads its
receiver as a class:
`ListResource[Order]` is the shape `ListResource#<Order#>`, whose field typed by the class's
parameter is bound to `Order`, and `list[Order]` an `array` of `Order` (the shape model's
`known_types` names `list` an array, §2g). Read where every path names the same type. Any other
answer leaves the argument as written.

**A handler that is not itself a function value** (a decorated function under a second route
decorator, a function under a decorator) is followed back as a call of it would be (design
2026-11-06-reading-decorators §3d): through each decorator a value model states hands the
function back (`returns_argument`), into module code, to each function a path reaches — one
row's handler, or one alternative each, `narrowed`. Where no path reaches a function because a
library call no value model states made the value OF one of the module's functions (a decorator
applied to it, a wrapper handed it), the handler is not read: the row keeps its address at
`partial` with `handler` NULL, and a `handler_pass_through` open question names the call
(reason `external`). A module name nothing writes that names a method on its class
(`self.endpoint`, a bound method) is that method, read through the class's lookup order and each
subtype's (rulings R29, R33); where no class defines it, or the handler is a value whose source
the facts do not state (`s.h` on a local object), the handler is not read: `partial`, and a
`handler_pass_through` question with reason `not_readable`. Any other handler argument reads as
before.

**`matches.refuses_unrooted_path: true`** (DR-6, Vert.x spec §3a) declares that the framework
THROWS on an inbound path that is empty or has no leading `/` (Vert.x's `RouteImpl.checkPath`),
where another repairs it. A fully read path of that shape derives no row, is never passed to
`canonical_http_path`, and is filed as a `refused_registration` open question (D01). Absent, the
leading-slash repair applies as before. A value that is not a boolean is refused at load.

**Route words** (Vert.x spec §3a, §3f; `vertx-web.yml`). Each names no framework type:
- **`matches.verbless_serves: any`** is the `annotation_driven` word of the same name (§2's
  `annotation_driven`): an inbound chain that never captured `http_method` serves every method,
  so its one row carries `method` NULL and `method_kind = any`. Absent, a NULL method still
  means nobody read the verb.
- **`matches.pathless_serves: <path>`** is the path, in the framework's own spelling, that an
  inbound chain naming no address serves (Vert.x's `/*`), `resolved`: the framework stores no
  path, and that is exact. Anything but a non-empty string is refused at load.
- **`matches.path_prefix: <literal>`** is the `annotation_driven` word of the same name (plan
  2026-11-22 Task 2, `django.yml`): the literal goes in front of every inbound address the
  catalog serves, the outermost mount prefix included, as written: Django's served path is `/`
  + the joined routes. A pattern (`url_is: pattern`) is published without it. It needs
  `path_join: concatenate`; anything but a non-empty string beside that join is refused at load.
- **`url_is: pattern | address`**, a literal capture beside `url`, says what the captured
  address IS, last wins: `pattern` is a regular expression the framework matches, published
  verbatim with `path_kind = pattern`, never refused as unrooted, canonicalised or linked by
  path, and a mount prefix goes in front of it as written, with no `path_join`; `address`, the
  default, lets a later step undo an earlier pattern. (`annotation_driven` spells the same marker `pattern_from`, an attribute list; the
  column is `path_kind`.) `expression` (plan 2026-11-22 Task 6, ruling R15; Django's `re_path`)
  says the text is a route expression read by the three structural reads of
  `shapes/route_expression.paths_of` (design 2026-11-22 §5c): `^` and a final `$` dropped, a
  named group `(?P<name>...)` as `<name>`, and an optional piece (`X?`, one literal character or
  one group) as the path with and without it, two such pieces at most. Each exact path is a row
  at the read's own word, the catalog's `path_prefix` in front; anything else (an unnamed group
  not optional, `|` outside a named group, a class, a quantifier, a backslash other than `\.`,
  `\-`, `\/`, a `^` not first, a text not read whole) is one row of the expression as written
  at `partial`, marked `path_kind = pattern`. The anchors are the framework's match, measured
  (`scripts/probes/django_rules.md`, "`re_path`"): a route is exact only where it ends in `$`
  (`fullmatch`; without it `search` serves longer paths too). Any other value is refused at
  load.
- **`serves: true | false`**, a literal capture, says whether the chain derives a row. On an
  inbound route it is whether the framework serves it: `serves: false` (`disable()`) derives
  nothing until a later `serves: true` (`enable()`), and a `poisons: [serves]` step ends it for
  good. On an outbound root it says whether the root alone names an address: `serves: false`
  (`request(m, RequestOptions)`) derives nothing until a uri is read, from a later `uri(…)` or
  the options object (`options: argN`, below). Anything but a boolean is refused at load.
- **A step's `repeats: [<field>, …]`** makes the step ADD to a capture rather than overwrite it
  (spec §3g item 1): `method(GET).method(DELETE)` accumulates both verbs, one row each in call
  order, a repeated verb once; `handler(a).handler(b)` keeps both handlers in order for
  `passes_on`. Each name must be a field the same step captures from an `argN` position; a root
  may not declare it, since a root starts the chain. Anything else is refused at load.

**`matches.passes_on: [{owner, method}, …]`** (Vert.x spec §3b) declares the calls that pass a
request ON to the next handler — Vert.x's `RoutingContext.next()`, one entry per owner. A route
chain's handlers run in order and the row names the FIRST that does not pass on: a handler
passes on where a declared call is reached on the context it received (in its own body, in a
module method it hands the context to, or in a lambda that captured it), answers where its body
is in the module and none is, and is not readable here where it hands the context to a method
whose body is not read, or stores it in a field or hands it to a constructor — its row is then
`partial`, with a `handler_pass_through` open question (D01) naming that method, field or
constructor. A chain whose every handler passes on derives no row. Beside it,
**`framework_handlers: [<package>, …]`** names the packages (and their subpackages) whose
handler OBJECTS pass on by the framework's contract, and **`handler_methods: [<name>, …]`** the
method the framework calls on a handler object (`handle`), so `new X(…)` runs `X.handle`. A
handler object the producer walk pins to no call is identified by the declared static type of
the parameter (and, where that says only `Handler`, of what each caller hands it), field or
factory return it came from; an object of any other type is not readable here. Routes on one verb
and path are then ordered as the framework tries them: within one method by their root calls'
order, by literal **`order: argN`** captures, after every other for **`order: last`**; candidates
in no known order are each a row, `narrowed`. Absent, every handler answers and a chain's row
names its first. A malformed entry, or `framework_handlers`/`handler_methods` without
`passes_on`, is refused at load, as is an `order` capture that is neither `argN` nor `last`.

**`matches.router_type: [<type>, …]` and `matches.mount: [{owner, method, descriptor?,
router_arg | parent_arg, prefix_arg | prefix_from: receiver_path, prefix_replaces_own?, wildcard?,
strip_trailing?, refuses?, dependencies_arg?, host_arg?, router_named?, url_is?}, …]`** (Vert.x spec
§3c) declare sub-router mounts: a route registered on a router serves under the prefix of every
mount that received that same router — the object one producer made, reached along one call
path. The producers are derived from the facts by type: every call returning a `router_type`
whose body the module does not read, every constructor of a class the hierarchy shows
implementing one, and every call a value model states returns a new object of one
(`returns_new`; aiohttp's `web.get(path, handler)` returns a `RouteDef`, 2026-12-02); a module
method returning a router is walked into, never a stop. A registration made on no object
whose own call is such a producer (that `web.get(...)`) is served where the object it
returns is mounted: `app.add_routes([web.get('/x', h)])` below `add_subapp('/api', app)` is
`/api/x`. A mount by a call may name a `router_arg` and no prefix (`add_routes`,
2026-12-02): the router serves at its own paths on the call's receiver. A route's
root receiver and a mount's `router_arg` are each followed to that producer with the producer
reader (calls made on the router do not open `escapes`), and where the two paths agree the
mount's path is read WITHIN the joined path, so a helper that builds and mounts a router per
call gives each caller's routes that caller's prefix. The prefix is the mount path — the path
of the route the mount call is made on (`prefix_from: receiver_path`, which must name a
declared `terminal`), or the string argument `prefix_arg` — less a trailing `wildcard` and the
`/` before it (every trailing copy of the one character **`strip_trailing`** names, where it
names one — part of plan 2026-11-08 N7: Starlette's `Mount` strips `path.rstrip("/")`, so
`/api//` mounts at `/api`; under `concatenate`, which supplies no separator, nothing is
removed: Django's `path("api/", include(x))` mounts at `api/`), joined
by **`matches.path_join`** (`leading_slash` or absent, as `combinator`'s; or, on a `fluent`
catalog, **`concatenate`**, plan 2026-11-08 ruling R23: plain string concatenation with the
served path published as written — never passed to `canonical_http_path`, so FastAPI's
`"/orders" + ""` is `/orders` and a route `x` under `/r` is `/rx`; or **`single_slash`**, Flask's
join, measured: exactly one `/` between a prefix and a non-empty path, `prefix.rstrip("/") + "/"
+ path.lstrip("/")`, and an empty path is the prefix verbatim, so `/p/` + `x` and `/p` + `/x` are
`/p/x`, `/p` + `""` is `/p` and `/p` + `/` is `/p/`; the served path is published as written,
and a path without a leading `/` behind a prefix is not refused, the join supplying the slash).
A `prefix_arg` the call does
not write is the empty prefix: the router mounts at the parent's root, as a route with no path
does. **`parent_arg`** (approved 2026-11-29) is a mount
written the other way round: the argument is the router the call mounts ON, and the router it
mounts is the call's receiver, or the object a constructor call makes. It takes the place of
`router_arg`, takes no `prefix_from`, and may name no prefix: the receiver then serves at its
own held prefix below the parent. A call that writes no such argument mounts nothing.
Flask-RESTful's `Api(blueprint)` and `api.init_app(app)`, measured: `Api(bp, prefix='/api')`
with `bp` registered at `/v1` serves `/v1/api/notes`.
**`prefix_replaces_own: true`** on a mount that names a `prefix_arg` says the framework
REPLACES the prefix the mounted router holds (`router_holds`) with the one the call writes,
the empty one included; only a call that writes none keeps the router's own. Flask's
`register_blueprint(bp, url_prefix=...)`, measured: own `/own` and given `/given` serve
`/given/x`, given `''` serves `/x`. The prefixes of the routers the mount is itself made on
still go in front. Absent, the held prefix stays in front of every route (FastAPI).
Nested mounts compose, one router mounted at several prefixes serves under each (`resolved`),
and a router no mount received serves at its root, as read. A mount path not read whole gives
the named hole `<prefix>` in front of the route's path, `partial`, which is never linked by
path, with a `mount_prefix` open question (D01) naming the mount call and the argument its
prefix was read at. A route reached only through a refused mount derives no row; a router
reached on one path through a mount and on another through none serves under both. `refuses` lists what the framework throws on — `exact` (a path with no trailing
`wildcard`), `pattern` (a pattern path), `wildcard` (a mount point ending in it) — and such a
mount adds no prefix and is filed as a `refused_registration` open question (D01). For a
prefix (plan 2026-11-08 N7, ruling R4) `refuses` also lists `unrooted` (a non-empty prefix not
starting with `/`; reason `unrooted_path`), `trailing_slash` (a non-empty prefix ending in `/`,
a lone `/` included) and `empty_path` (a mount whose own prefix is empty, of a route whose path
below the mount — every prefix inside it included — is empty too: decided per route, which has
no row; the router's other routes keep theirs). `dependencies_arg` (plan N6) names the argument
holding the dependencies a mount adds to every route below it, read by the request reader (each
element of the list written there one recipe call, `injection: names_recipe`, §1c). **A mount
declaring none hands no dependency on, its own or any router's above it**: it serves the router
as an application of its own (Starlette's `mount`), where an include registers each route on
the router it includes it in, behind that router's own dependencies. **`host_arg`** (OI-368,
approved by the user 2026-11-09) names the argument holding the host the mounted router is
served on (Starlette's `Host`): every route below it carries an `endpoint_metadata` entry of
kind `host`, name `Host`, valued with the host the value walk reads at that argument within the
route's path (`resolved`, `narrowed` among several, a template at `partial`, else no value at
`unresolved`: never guessed), the innermost host where hosts nest. A mount with a `host_arg`
may name no prefix (`prefix_arg` left out): the router serves at its own paths on that host.
Rows served on one host are never linked by path (M06). A malformed entry, either key without
the other, a `host_arg` beside `prefix_from`, or a `prefix_from` mount that is not a terminal,
is refused at load.

**`matches.router_holds: [{owner, method, prefix_arg?, prefix_default?, strip_trailing?,
served_only_mounted?, dependencies_arg?, refuses?}, …]`** (plan
2026-11-08 N7, approved) declares a prefix a router HOLDS from its construction
(`APIRouter(prefix="/orders")`), which is not a mount: the framework composes it with the
prefixes the router is served under, where two mounts are two serving places. Where a route's
router, or a mount's parent router, was made by a call an entry names — the producer the mount
join already reaches, a construction through a factory-made subclass included — the prefix
`prefix_arg` reads there, within the path the producer was reached on, goes in front of every
route registered on that router and of every mount made on it, behind every prefix the router is
served under: `include(prefix) + held + route path`, nested includes composing. Not written, it
is no prefix; not read whole, the named hole `<prefix>`, `partial`, with a `mount_prefix`
question naming the construction. `refuses` takes `unrooted` and `trailing_slash`, as a mount's
do: a refused construction raises, so nothing on that router is served, and it is filed as a
`refused_registration` question under no verb.
Three words approved 2026-11-29 for Flask-RESTX. **`prefix_default: [<text> | <argument>, …]`**
beside a `prefix_arg`: where the call does not write the `prefix_arg`, the router holds the
texts and the arguments' values joined as one text (`["/", {arg: 0, keyword: name}]`:
`Namespace('tags')` holds `/tags`, measured); an argument that is not written or not read
whole gives the named hole. **`strip_trailing: "<char>"`**, as a mount's: every trailing copy
of the character is removed from the held prefix (`Namespace('t', path='/own/')` holds
`/own`). **`served_only_mounted: true`**: a router of this kind serves nothing until a mount
puts it on another, so one that no mount read here reaches is behind the named hole
`<prefix>` at `partial` with a `mount_prefix` question, never at its own prefix (a namespace
added in a loop, an `Api` whose `init_app` call is not read). An entry may name a call that
is not a constructor (`Api.namespace`), where a mount's `router_arg: result` makes that
call's result the router. And on a mount, **`router_arg: result`**: the router the call
mounts is what the call itself returns, on the call's receiver (`ns = api.namespace('tags')`);
it takes no `prefix_from` and may name no prefix.

A **subclass** is read by the general rules (task 6 review): a mount's and a hold's owners are
widened by `Dispatch.heirs`, as a root's are, so `class App(FastAPI)`'s `include_router` and
`class S(APIRouter): pass`'s constructor match; and a construction of a subclass of a hold owner
whose own `__init__` runs is read at each hold-matching construction of a supertype that body
makes (`super().__init__(prefix=prefix)`), on the path entering that body from the
construction, so the parameter is that construction's argument (mealie's
`AdminAPIRouter(prefix="/admin")`). Where neither can be read — the body hands on no readable
prefix — the held prefix is the `<prefix>` hole at `partial`, never the empty prefix.

**Each call is read on its own** (M-1): the held prefix keeps the path it was read on and a
mount the path it agreed on, both folded into the router's place (`Prefix.places`). Where a
route's prefixes were reached on several such paths — a factory building a router per call,
included per call — the route is derived once per path, its captures (path, verb list,
handler) read on that path with that path's prefixes alone: polar's
`get_oauth_login_router("apple", callback_method="POST")` serves POST under `/apple` only, and a
CRUD factory `make(prefix, handler)` serves each caller's handler at that caller's prefix.
`dependencies_arg` is the mount entry's: the dependencies the construction holds run before
every route registered on that router and every route included in it (N6). An entry may hold
dependencies and no prefix — `prefix_arg` left out, `dependencies_arg` written —
(`FastAPI(dependencies=...)`, whose own router holds them). The key needs `router_type`;
anything malformed is refused at load. Cost: one cached read per router
construction a route or mount reaches, per path.

**An argument capture may name a keyword** (design 2026-11-06-reading-decorators §3a,
approved). Wherever a capture reads `argN` — `url`, `body`, `response`, `channel`, `host`,
`port`, `options`, `handler`, a two-spelling field — it may read `{keyword: name}`, the argument
written with that name, or `{arg: N, keyword: name}`, Python's rule for a parameter that is
positional or named: position N where the call writes more than N positional arguments, else
the keyword. `argN` counts positional arguments only. Where a `*` value is written at or before
the position, or the keyword is absent and a `**` value is written, the argument may come from
the unpacked value: it is `not_readable` and the capture names no position. A mapping with any
other key, a keyword that is not an identifier, or a position that is not a non-negative
integer is refused at load. `mount[].router_arg` and `prefix_arg` take the same forms.

**`root_kind: entry_point`** (design 2026-11-06-reading-decorators §5, approved; top-level,
beside `style`): the catalog's chains are a PROGRAM's commands, not endpoints. It declares no
`protocol` and no `direction` (refused otherwise, and on any style but `fluent`), derives no
`endpoints` row (`resolve/passes/endpoints.py` gives it no wire style), and writes instead:
- one `roots` row per command path that reaches a handler, `root_kind = entry_point`,
  `protocol`, `method` and both markers NULL. The **handler** is the terminal's `handler`
  capture followed back as a call of it would be: through each decorator a `returns_argument`
  entry states (§1f), into module code, to the function. It is the function the terminal
  itself receives: a chain inside that function's body is never folded into it. Where no
  path names a function (a library decorator no value model states), the command's row
  keeps its path with `handler` NULL, starts no trace, and gets no parameter rows;
- the **words**, joined by one space as a command is typed (a rule, not a key; such a catalog
  declares no `path_join`): the root's `url` capture, else `path_fallback` over the handler's
  name, behind each group mount's word. **The outermost word is the program's name**: the name
  of the module's `entry_points` entry ([D00](D00-fact-schema.md) §5) whose target names the
  outermost router — `"sextant.cli.app:cli"` is the module-level name `cli`, the field
  `sextant/cli/app#cli.`, extras (`[extra]`) dropped — or, where none names it, the named hole
  `<program>`. A command on no router is itself the program and its path is that name alone.
  A command whose own word is not read (a name from an unpacked `**` value) has `path` NULL;
- one `endpoint_metadata` row per `request_params` entry naming a decorator the handler walk
  passed (§2k), `caller` the handler, `direction = inbound`, `protocol` and `method` NULL,
  `path` the command's, and no `endpoints` row to bind (`row_id` NULL).

**`path_fallback`** on an entry-point catalog (`matches`, or one root; design §3c, approved) is
what a chain's word is where its root's `url` capture reads no argument at all: `construct_name`,
the handler's own name, or `{name: construct_name, lower: bool, replace: {from: to},
drop_suffixes: [word]}`, each part applied in that order — `drop_suffixes` removes a last part
in the list and the `-` before it where the name has a `-` (click 8.5.0's rule:
`init_data_command` is `init-data`; typer's is the mapping without `drop_suffixes`). A root's
own wins over the catalog's. Anything else is refused, and so is the key on a catalog that is
not an entry-point catalog, which reads it nowhere.

**`mount[].router_arg: chain_result`** (design §4, approved): the router is what the chain the
mount entry's ROOT starts returns — `@cli.group() def module` makes the `Group` that applying
`cli.group()`'s result to `module` returns, and mounts it on `cli`. The entry names a declared
root (refused otherwise) and `prefix_from: receiver_path`: its prefix is that chain's own word.
The chain's terminal is the router's producer (the producer reader stops there), and like every
mount chain it derives no row of its own.

**A mount that is a route root too** (design 2026-11-23 §4a, §9a): a `mount` entry whose
`method` is also one of `roots` (Django's `path("api/", include(x))` beside `path("x/", view)`)
is a mount only where its router argument, read as a value, reaches a registration (a member of
a list) or a string naming a module (`router_named`); a function or a class there is a view, and
the call is a route. The router argument is read by the value walk like any value: `include(x)`
hands back `x` (`value-models/django.yml`). Such a mount derives no row of its own: its route's
handler capture is the router. The key `through` on a `router_arg` is removed (it was plan
2026-11-22's; a catalog declaring it does not load). A router a call MADE ON NOTHING
(`invoke_kind: static`) registers on is the list value its result is a member of, read
TOP-DOWN: from each root (`root_setting` below) and through each mount, the members of the list
are asked of the value walk, a list held in a name, a copy, a sum and a helper read as any value
is, each caller on its own path; a member that is a mount is gone through under its own prefix
behind its parents'. A mount of a module not in the scan adds nothing. A registration no root
and no readable mount reaches (a library call holding the list, `i18n_patterns(*x)`; a module no
root reaches; a repository with no written root setting) publishes behind the named hole
`<prefix>` at `partial`, with the `mount_prefix` question, never at the root: the framework
serves only what the root reaches.

**`root_setting: <setting name>`** (approved 2026-11-23, design 2026-11-23 §2 item 12; beside
`router_type`): the setting whose written value names the module the framework starts its
routes from; the router there is that module's variable `router_named` names. Every write of
the setting to a string is one root (two projects in one repository are two roots). Django:
`root_setting: ROOT_URLCONF`. A name, not a key path; absent, the catalog's routes made on
nothing have no root. **The routes of a root exist where the setting names it** (ruling R3 of
2026-11-25): every row reached through a root carries the condition "`ROOT_URLCONF` is
`<root>`" in `endpoint_existence`, kind `property`, "not evaluated" in every environment (a
deployment selects the settings module), with what each environment's settings module sets as
evidence. Two settings modules that name one root give one condition. No row is removed and
none is copied per environment. A list no root reaches has no such condition.

**`mount[].router_named: <name>`** (same task, capability 3): a router argument that
names a module — a string read as its dotted name (`include("shop.api_urls")`), or the module
object itself (`include(api_urls)`) — is that module's variable of that name, read as any list field
is. Django's `router_named: urlpatterns` (probe: the variable Django reads from an
included module is `urlpatterns`). Absent, a string or a module mounts nothing.

**`mount[].url_is: expression`** (plan 2026-11-22 Task 6, ruling R15): the mount's `prefix_arg`
is a route expression, read by `paths_of` as a PREFIX, matched at the start of what is left of
the path: exact where it starts with `^` and has no final `$`, one prefix per path its reads
give (`^opt/?` mounts under `opt` and `opt/`), and the named hole `<prefix>` at `partial` with
its `mount_prefix` question where the reads do not make it exact. Only `expression`, beside a
`prefix_arg`, loads.

**`matches.annotations: [{fqn, method: [verbs]} | {fqn, method_from: {arg: N, keyword: name}}]`**
(design 2026-11-23 §4b, ruled 2026-11-23: the `annotation_driven` words of `spring-mvc.yml`; a
decorator on a handler is an annotation on a handler), for a catalog whose roots capture a
`handler`: a verbless route whose handler argument was made through a call of the function
`fqn` names (its module and name) serves exactly that entry's methods, one row each, instead
of the `verbless_serves` row. `method` is a list of verbs; `method_from` is the one extension
(approved 2026-11-23): in the `fluent` style it is the argument form the fluent catalogs use,
`{arg: N, keyword: name}`, of the decorator call, read as a list of verbs as written (the list
form's read; a list the value walk does not read is one row with method NULL at `unresolved`).
In `spring-mvc.yml` it is an attribute name. The calls are read as decorators are applied, each
one's first positional argument being what it wraps (`__call__` matched by the call that made
its receiver), stated or not, in the registration and then through the one value a name a
decorated `def` binds, down to the def. Several matching calls give the intersection of their
sets (an empty one, no row). The handler is a separate question (ruling R13): it is followed
only through calls a value model states hand the function on (`returns_argument`) and the
module's own wrappers that call what they captured; where a call no value model states lies
between the registration and a function the module defines, on the def or in the
registration, the row names no handler, is `partial`, and files a `handler_pass_through`
question, and its methods are still narrowed.
Django: `require_GET`, `require_POST`, `require_safe`, `require_http_methods` (probe
`scripts/probes/django_rules.md`, "Function views").

**`matches.supertype: <class>`, with `matches.dispatch: [{name, method}]` and
`matches.bypassed_by: [{name}]`** (plan 2026-11-22-python-django-core-inbound Task 5, ruling
R3; design 2026-11-23 §9a; the three `supertype_dispatch` words of `jakarta-servlet.yml`, no
new word), for a catalog whose roots capture a `handler`: where the value walk reads the
handler argument as a call of it is read (the framework calls the view) and a path gives a
class below `supertype` (its read ancestors), the route serves that class's dispatch table.
`X.as_view()` is `X` by a value model (`returns_receiver`), and a stated wrapper of it
(`login_required(X.as_view())`, `result_calls`) runs it; a helper that returns `cls.as_view()`
is read on each caller's path. A path of the handler value that gives no such class leaves
every row `partial`. Each `dispatch` member is looked up by name in the class's C3 order through
the types whose methods were read (the module's, and the library class bodies a header lists);
the route gets one row per member found, its `method` the verb and its handler that member, on
the type that defines it. A member `supertype` itself defines is the framework's own answer and
never a row. Every `bypassed_by` method on the class's chain, down to `supertype`'s own, is
asked whether its body calls the method it overrides on its parent on some path (a `special`
call of its name in its body, a module's or a library's alike: a library class a module class
extends has its bodies read, D00 §5 `type_header`; the servlet rule): the first that does not replaces the dispatch, one row serving any method
(`verbless_serves`), that method the handler; one whose body was not read leaves the rows
`partial`. An `annotations` call wrapping the registration narrows the rows, an any-method row
becoming one row per method it allows. A `bypassed_by` name the class writes as a value, or a
call the handler was made through passes as a keyword, changes the table in a way not read:
every row is `partial`. So is every row where the order meets a type whose methods were not
read, or a bypass whose body was not read; such a class with no member found is one row naming
no method, `unresolved`. A class whose lookup order meets an unread type before the value
model's type may define `as_view` itself, so its handler value is not read: one row naming no
handler, `partial`. A call no value model states applied to such a class gives that
convention's `partial` row with no handler and a `handler_pass_through` question. Python names
a member by name alone, so an entry has no `parameters`. Django: `supertype:
django.views.generic.base.View`, `dispatch` the eight names of `View.http_method_names`,
`bypassed_by: [dispatch, http_method_names]` (probe `scripts/probes/django_rules.md`, "Class
views"). The handler capture takes no other key: the first build's `through` and
`narrowed_by` on it are removed, and a catalog declaring them does not load.

**Path parts below the registered path: `dispatch[].item: true`, `matches.item_segment`,
`matches.path_suffix`, `matches.member_routes`** (approved 2026-11-29, decision 2 of the REST
class libraries; `item` and `item_segment` are `spring-data-rest.yml`'s words, here in the
`fluent` style). One registration of a class gives routes at more than one path:
`router.register('users', Users)` serves `list` at `users/` and `retrieve` at `users/<pk>/`.
- **`item: true`** on a `dispatch` entry: the member serves the item path, the registered path
  with `item_segment` after it. An entry that says `item: true` needs `item_segment`.
- **`item_segment: <text>`**: the path part of one item (`<pk>`).
- **`path_suffix: <text>`** (approved 2026-11-30): the text the framework puts after each path it builds (`/`).
  The parts are joined by `/`: the registered path where it is not empty, the item segment,
  a member route's own part. A join that is empty takes no suffix (`register('', V)` serves
  the mount path itself and `<pk>/`).
- **`member_routes: [{fqn, method_from, path_from, item_from}]`**: a decorator on a method of
  the class makes that method a route of its own (`@action(detail=True, methods=['post'],
  url_path='set-password')`). `method_from` is a verb-list reference (`{keyword, absent,
  case}`, the `http_method` capture's list form); `path_from` names the argument that holds
  the route's own path part, the method's name where it is not written; `item_from` names the
  argument that says whether the route is below the item (a written `True` or `False`). For
  each name, the first type of the class's lookup order that defines it answers, so an
  override with no decorator is no route. A decorator written above or below it in the stack
  leaves it one. A part that is not read gives a `partial` row; a method list not read gives
  one row naming no method, `unresolved`.
A catalog that declares none of these gives rows at the registered path, as before.
`bypassed_by` names that are fields (`lookup_field`, `http_method_names`) make the rows of a
class that writes them `partial`: the table or the item part is changed in a way not read.

**A path read from a class: `captures.url.class_path`, `case`, `matches.class_label`**
(approved 2026-11-30, decisions 1 and "A1" of Django admin). A registration names a class
where another names a path text: `admin.site.register(Check, ChecksAdmin)` serves the model
below `api/check/`.
- **`url: {arg, keyword, class_path: <template>, case: lower}`** on a root: the argument is
  read as a class, and the `url` is the template with `{name}` the class's name and
  `{label}` the text `class_label` reads. `case: lower` writes the name in lower case. The
  template holds `{name}`, or one `{field:<name>}`: the value of that field of the class,
  read by the value walk on the first class in the lookup order that writes it (a text, a
  name that holds one, an f-string with its hole, `partial`; a list gives one path per
  member; an absent value, `[]` or `None`, gives no path; 2026-12-02, Home Assistant's
  `url = "/api/"`). The template may be a list: one reading per template
  (`["{field:url}", "{field:extra_urls}"]`). It holds `{label}` exactly where the catalog
  declares `class_label`. A name imported from a module that was not read is the class of
  that name in that module. An object of a class stands for the class, here and as a
  handler below a `supertype` (an object whose class defines `__call__` is called instead).
- **`class_label: [...]`**: the ways to read the label of a class, the first that answers:
  - `{nested_class: <Name>, field: <field>}`: a text the class's nested class writes
    (`class Meta: app_label = 'auth'`).
  - `{supertype: <type>, package_field: <field>, field: <field>}`: of the program's classes
    below `supertype`, the one whose `package_field` text is the longest start of the
    class's module; the label is its `field` text, or the last part of the `package_field`
    text where `field` is not written (`AppConfig`: `name = 'weblate.auth'`,
    `label = 'weblate_auth'`).
  - `{package_before: <module name>}`: the last part of the package that holds the module
    of that name in the class's module path (`hc/api/models.py` gives `api`).
  A class no entry answers has the label `<label>`, and its rows are `partial`.
One reading for each class the value walk gives; a path of the value that names no class
leaves the rows `partial`. A registration made on no object that writes a keyword may name
the object it is made on (`register(Model, site=other)`): its rows are `partial`.

**A `dispatch` entry with a fixed path part, no method, or no name** (approved 2026-11-30,
decision 2 of Django admin). `{name: add_view, path: add}`: the row's path has `add` after
the registered path, behind the item part where the entry says `item: true`. An entry with
no `method` gives a row that serves what `verbless_serves` says. An entry with no `name`
(`{item: true}`) is a route the framework answers with its own code: one row, no handler.
An entry is `{name?, method?, item?, path?}`, for every catalog that declares `supertype`;
one with `item` needs `item_segment`, one with `path` needs `item_segment` or `path_suffix`.

**The class a handler that is not written stands for: `captures.handler.absent_value`** (approved
2026-11-30, decision 4 of Django admin; `absent_value` is `method_from`'s word, here on the
handler capture of a catalog that declares `supertype`). `handler: {arg: 1, keyword:
admin_class, absent_value: django.contrib.admin.options.ModelAdmin}`: where the call does not
write the argument, the rows are the `dispatch` table of the stated class, every entry a
row, the handler named where the class's methods were read (they are read where a class of
the program extends it). Where the argument is written and no path of it is read as a class
below the `supertype` (a class whose library ancestors were not read), the rows are the
same, each `partial`.

**A method that builds the routes of the class: `matches.changed_by: [{name}]`** (approved
2026-12-01, decision 5 of Django admin; the rule of 2026-11-29 for a router class that
defines a method, here for the handler class). `changed_by: [{name: get_urls}]`: where a
class of the program on the handler class's chain defines the method, it can add routes to
the `dispatch` table or replace it, in a way the catalog cannot state, so every row of the
table is `partial`. Whether the method calls its parent is not read. The library's own
method (`ModelAdmin.get_urls`) is the table and changes nothing; a library subclass's
method (`UserAdmin.get_urls`, which adds a route to its parent's) changes nothing too, and
the route it adds is not read. A method written as a class attribute (`get_urls = f`) is
not seen. It is not `bypassed_by`:
that word reads the chain down to the `supertype`, where the library's own method stands.

**One object of the library that holds the routes: `matches.router_object`** (approved
2026-11-30, decision 3 of Django admin). `router_object: {name:
django.contrib.admin.sites.site, type: django.contrib.admin.sites.AdminSite}`: the library
name `name` holds one object of `type`. A call on the name is a call on the type
(`admin.site.register(...)`); a root on no object is a registration on it
(`@admin.register(Model)`); a mount argument that reads the name or a member of it mounts
it (`path('admin/', admin.site.urls)`). Where the program writes the name
(`sites.site = OwnSite()`), every row registered on it is `partial`.

**A registration made on an object of a class the module writes that defines a method**
(`class R(DefaultRouter)` with `get_lookup_regex`, or an `__init__` that changes `routes`)
gives rows no surer than `partial` (approved 2026-11-29, decision 3): the class may change
which routes a registration gives, and a catalog cannot state that. An empty subclass changes
nothing. This holds for every catalog whose root's handler is a class (`fluent.class_views._changed_router`).

**An `annotations` entry's `method_from` takes `absent_value`** (and `case`), as the `http_method`
capture's list form does: `{fqn: rest_framework.decorators.api_view, method_from: {arg: 0,
keyword: http_method_names, absent_value: GET}}`; `@api_view()` serves GET.

**A router object in a list** (`urlpatterns = router.urls`; `path('api/',
include(router.urls))`): for a catalog whose mounts are members of lists (`router_named`), a
router that is an object is placed by the same top-down read as a registration made on
nothing (`mounts._placed`): at each place the read reaches the object's construction,
through a mount that takes it or as the list itself. An object no list that a root reaches
holds is behind the hole `<prefix>`, `partial`. `django.yml` and `django-rest-framework.yml`
both name the router types, so the mount is a mount for both and a route for neither.

**A step may declare `receiver_arg: N`** (spec 2026-10-26 §3c): the step joins the chain
through argument N's value id instead of through its own `receiver`. A Kotlin extension
function compiles to a STATIC method whose argument 0 is the receiver, so the call's own
`receiver` is null and the value it extends arrives as an argument — Ktor's inlined
`client.get(u)` sets its address with `HttpRequestKt.url(builder, "…")`, the builder an
`instance` argument whose `source` is the builder's id — the same compiled shape, and the same
word, a `combinator` rule uses for a static route builder (§2's `combinator`, "Where a body's
chain starts"). The step's `owner`, name and `descriptor` still decide the match; only the value it joins through changes. An argument
carrying no `source` joins nothing, as a null `receiver` does. It is the FORWARD walk's join:
the backward prefix walk still follows each producer's own `receiver`, so it stops at an
extension call as at any static call. `receiver_arg` is a non-negative integer and a step's
word; anything else, and the word on a root, is refused at load.

**A step or a terminal may declare `returns_receiver: true`** (ruling 4, spec 2026-10-30):
the call returns the object it was called on, so it configures that object the way a void
setter does. The walk folds it into the chain in place instead of forking a walk of its own,
and folds what is called on its result there too, in ordinal order, before the next call on
the object. So `b.url(u); b.post(x); client.newCall(b.build())`, four statements with the
results of `url` and `post` dropped, is one chain. A call returning a new value, such as
`build()`, still forks, with the captures as they stand when it is reached: in
`b.url(a); r1 = b.build(); b.url(c); r2 = b.build()`, r1 has the address `a` and r2 the
address `c`. The pre-root backward fold reads the flag too, for owner-declared steps only, as
it does every step: a flagged call on a value the chain passes through, made before the call
that reads that value, folds after the value's producer, so
`b = WebClient.builder(); b.baseUrl(x); b.build().get()` carries the base. A value handed on
to a consumer (`continue: true`) carries what configured it too: a flagged call whose result
a consumer takes still hands the chain on (`handle(spec.topic("t"))`), and a consumer taking
the value itself is handed the configuring calls made on it before that consumer
(`spec.topic("t"); handle(spec)`). A terminal takes
the word in its mapping form, `{ method: m, returns_receiver: true }`. The default is
`false`. Anything but a boolean is refused at load. A flag goes on a method only after
`javap`, or the method's Javadoc, shows it returns `this`, and the catalog quotes that
evidence in a comment beside it.

**`client_base`** (spec 2026-10-26 §3c, §3g items 1-3) says the library joins a relative
address onto a base the executing CLIENT holds, and declares where that base is set. Every
part but `client_arg` belongs to the client and is declared once in a `client_model` (§1g),
which the loader merges into the catalog's own `client_arg`; merged, `ktor-client.yml`'s
reads:

```yaml
client_base:
  client_arg: 1                      # the client, an argument of the call that issues it
  ladder:                            # the configuration calls a base is set through
    - { owner: io.ktor.client.HttpClientKt, method: HttpClient, block_arg: 1, descriptor: "…" }
    - { owner: io.ktor.client.HttpClientJvmKt, method: HttpClient, block_arg: 0, descriptor: "…" }
    - { owner: io.ktor.client.HttpClient, method: config, block_arg: 0, parent: receiver, descriptor: "…" }
    - { owner: io.ktor.client.plugins.DefaultRequestKt, method: defaultRequest, block_arg: 1, descriptor: "…" }
  setter: { owner: io.ktor.client.plugins.DefaultRequest$DefaultRequestBuilder, method: url,
            descriptor: "(Ljava/lang/String;)V", value_arg: 0 }
  join: replace_last_segment
  may_set_base:                      # calls that may move the base and are not rungs
    - { owner: io.ktor.client.HttpClientConfig, method: install, arg: 0,
        field: { owner: io.ktor.client.plugins.DefaultRequest, name: Plugin } }
    - { owner: io.ktor.client.HttpClientConfig, method: install$default, arg: 1,
        field: { owner: io.ktor.client.plugins.DefaultRequest, name: Plugin } }
    - { owner: io.ktor.client.plugins.DefaultRequestKt }
    - { owner: io.ktor.http.URLBuilder }
  default_ports: { http: 80, https: 443, ws: 80, wss: 443 }   # optional
```

(The four `may_set_base` entries `client-models/ktor.yml` ships, in full.)

| key | what it is |
|---|---|
| `client_arg` | the argument position the client sits at in the call that issues the request (Ktor: `HttpStatement#<init>`'s argument 1) |
| `ladder` | a non-empty list of `{owner, method, block_arg, descriptor?, parent?}`: each call whose `block_arg` is a configuration block the base may be set in. `parent: receiver` marks a call that DERIVES a client from the one it is made on, which inherits that client's base where its own block sets none (CP-54 rows 79-80) |
| `setter` | `{owner, method, value_arg, descriptor?}`: the call inside a block that sets the base, with the address at `value_arg` |
| `join` | the framework's rule for joining a relative address onto the base, one of `shapes/url_join.py`'s rules. A rule is named for what it does, never for a framework: the code that implements it may not name one (`tests/architecture/test_source_rules.py`), and the catalog choosing it is where the framework is named |
| `default_ports` | optional: `{scheme: port}`, each scheme's default port as the framework states it (Ktor's `URLProtocol`, CP-54 row 94). Read only where a `single_call` row declares `request_url`: whether a joined address writes its port depends on the call's scheme's default |
| `may_set_base` | a list (possibly empty) of `{owner, method?, descriptor?, arg?, field?}`: calls that may move the base and are not ladder rungs. An entry naming only `owner` matches every method of it; `arg` and `field` together match only a call whose argument `arg` reads the static field `field` (`{owner, name}`), which is how a plugin handed to a generic installer is told apart (`install(DefaultRequest)`, CP-54 row 92) |

**How the ladder is read.** Every rung without `parent` is read the same way, whether it
builds the client (Ktor's `HttpClient` factory) or sits inside another rung's block
(`defaultRequest`): its `block_arg` is a block the next rung, or the setter, is looked for in.
`parent: receiver` adds one thing: where its block sets no base, the base is the receiver
client's (CP-54 row 80). A block calling the setter more than once applies each in order (rows
85-86): the base is the LAST absolute address, and a relative one after it moves it, which is
not modelled — the reader declines such a block rather than choosing one. A rung matches a call
on its owner and method, and on its `descriptor` where one is declared: another overload of the
same name is not read (Ktor's `HttpClient(engine) { … }` over an engine instance).

**`replace_last_segment`** is the join Ktor 3.6.0's `DefaultRequest$Plugin.mergeUrls` makes, read off its
bytecode and checked against every CP-54 row (g) join (rows 51-60), never concatenation: an
absolute address ignores the base; a path starting with `/` replaces the base's path; any other
path replaces the base's LAST segment, so `…/v1` plus `orders` is `…/orders` and `…/v1/` plus
`orders` is `…/v1/orders`; the call's query comes first and each base parameter the call does
not name follows it. Ktor's early return is on a HOST, not a scheme: two or more leading slashes
start an authority (`//h/x` and `///x/y` take the base's scheme alone, rows 83-84), and an
address with a scheme and no host (`gemini-pro:generateContent`) keeps its scheme over the
base's host (rows 81-82). That last case, an address `findScheme` refuses, and an authority with
no host all DECLINE: `join_url` answers None and the caller keeps the address unresolved. An
absolute address is returned as written, where Ktor re-renders it.

**`append_to_base` is httpx 0.28.1's `Client._merge_url`** (plan 3 R8; probe
`requests_httpx_rules.md`, "base_url", every row of its table): the base's path with a trailing
`/`, then the address's path with its leading `/` removed, then dot segments removed — so
`/users`, `users` and `./users` over `…/api` are all `…/api/users`, `../x` is `…/x`, an empty
address is `…/api/`, and the address's query is kept. httpx joins a protocol-relative
`//other.example/x` onto the base's host (`…/api/x`); the join states that, but
`against_client_base` meets the address's host first and takes it as absolute, so such an
address is published as written (OI-423). DECLINES what the probe did not measure: an address with a scheme and no host, a
fragment, a `//` with no host, a base carrying a query or a fragment. It is declared by an
argument ladder (above); `request_url` and `address_parts` beside it are refused at load.

**`base_arg` — a base handed to the call that builds the client** (plan 3 R8). A `ladder` whose
rungs read `{owner, method, base_arg}` instead of `block_arg` is an **argument ladder**:
`base_arg` is an argument reference (`argument_slots.argument_slot`: an integer, `{keyword: name}` or
`{arg: N, keyword: name}`) of the construction, and the base is that argument's value read by the
value walk (so a literal, a field or a settings key all work). It has no block to hold a setter,
so `setter` and `may_set_base` are not declared on it; a rung of each kind in one ladder is
refused. `client_arg: receiver` — the word `fluent` already accepts — is also accepted by
`single_call`: the client is the object the matched call is made on. `httpx.yml` states it:

```yaml
client_base:
  client_arg: receiver
  ladder:
    - { owner: httpx._client.Client,      method: <init>, base_arg: { keyword: base_url } }
    - { owner: httpx._client.AsyncClient, method: <init>, base_arg: { keyword: base_url } }
  join: append_to_base
```

A relative address on a client no rung reaches (a module function; a client built without
`base_url`) publishes `unresolved`: httpx refuses it (`UnsupportedProtocol`). Not read:
`client.base_url = …` after construction, a property assignment and no call (OI-421).

**How the base is read** (`shapes/client_base.client_base`, shared by every style declaring
the key). The client at `client_arg` is walked by the value walk's producer reader
(`values.producers_of`), with every rung as a stop, so a client held in a field or a top-level
`val` (through its write, D00 §5's `field_write`), handed in as a parameter (through its
callers), or derived from one held so (through `config`'s receiver, D00 §5's `receiver_field`
for a `getstatic`) reaches the call that built it. That call's block, and the block of any rung
called in it, is read for the setter; the setter's value is its string literal, or what the
walk resolves at the setter — a parameter of the method that built the client, captured into
the block, crosses to that method's callers. The base each construction answers is read once per resolve, however many calls the client
makes. The reader answers ONE base or none:

- **the construction is reached and no declared setter is**: no base, with
  `not_readable`, exactly as for an unreached construction. **A client with
  no declared base is not assumed to send to `localhost`: absence cannot be proven from the
  bytecode.** Ktor does send such a client to its builder's origin, `http://localhost` (CP-54 rows
  50, 57), and an earlier ruling published that; it was reversed (Task 10 fix round 2) because the
  forms that set a base without the declared setter — `install(DefaultRequest)`, a
  caller-supplied `block()`, a helper the block calls — are an open set, and each one left out
  published a false `localhost`;
- **a base that was read is not trusted where it may be overridden**: a block declines where it
  holds a call matching a rung or the setter on owner and name under an undeclared descriptor
  (Ktor's `url { … }`, `defaultRequest(replace = true) { … }`), any other call on the setter's
  owner type (`host = …`, `url.takeFrom(…)`), a call `may_set_base` lists, or a call handing the
  block's receiver to a method of THIS module (`configure(this)`: a body scanned and not
  followed — the walk's `reached` test), or an INSTANCE call handing the receiver to another
  object's method: a call made on any value other than the receiver itself — a captured
  value, another parameter, a field read, a local. `fun mk(block: HttpClientConfig<*>.() ->
  Unit) = HttpClient(CIO) { defaultRequest { url("https://a/") }; block() }` is that shape —
  `block()` is `invoke(block, receiver)` on the caller's `block`, and the caller's block may
  set its own base, so the client's base is not read; a `block` held in a property and read
  with `getfield` is the same call on a value. The rule names no method. A static library
  call handed the receiver is made on no value, and a call made ON the receiver is the
  library's own method on its own object, so both are governed by `may_set_base` alone: the
  compiler's null check and `install(WebSockets)` stay allowed beside a declared base;
- **the setter is handed a configuration key** (`url("${pricing.base-url}")`, a value carrying
  a `${…}` key): the key is the base, rendered exactly as a configuration-fed `base` capture is
  (`fluent.addresses.composed_address`: base and path concatenated as written, `peer` NULL —
  `${billing.url}` + `/invoices` is `${billing.url}/invoices`), at `partial`, never joined,
  because the join depends on whether the deployed value ends in `/`. An assembled value naming no key (`https://{}/`)
  declines;
- **the construction is not reached**: no base, with the walk's own reason (`external`,
  `no_writer`, …);
- **reached and not read** — a block the ladder does not declare, a setter handed a computed
  value or a relative address, an overload no rung declares — no base, with
  `not_readable` (the class is the gap `computed_base_addresses_not_traced`; the reason is
  one of the value walk's, ruling 2026-11-05);
- **several paths, several bases** (`madeClient(base)` called with two): no base, with
  `non_enumerable`. The producer records no path, so nothing says which base one client was
  built with, and pairing them across paths is ruling M-1's fabrication.

A relative address read in full is then joined onto the base by `join`, and the joined URL split
into peer and path as a written one is. With no base, or where the join declines, the row keeps
the path the code states, `peer` NULL, at `unresolved`. An absolute address is the whole
address; a `${…}` expression, and a `partial` or `unresolved` address, read as they always do. A
catalog not declaring the key keeps a relative address at `resolved` with `peer` NULL, as
before. The decision is one function both engines call (`shapes/client_base.against_client_base`),
each rendering it in its own row shape (`single_call`'s `client_base`, §2). Every part is refused
at load where malformed: a key other than the five and `default_ports`, a missing key, a
`default_ports` that is not a mapping of schemes to ports,
a position that is not a non-negative integer, an empty ladder, a call naming no `owner` or
`method`, a `parent` other than `receiver`, a `join` no rule implements, and a `may_set_base`
that is not a list of well-formed entries. The interim word `relative_to_client_base` is folded into this
key and refused at load.

**The options-object rung** (Vert.x spec 2026-10-30 §3d, §3g item 7; `client-models/vertx-web.yml`)
is the second shape a ladder may take, for a client configured by an OBJECT handed to its
factory rather than by a block — `WebClient.create(vertx, options)`:

```yaml
client_base:
  client_arg: receiver            # the client is the receiver of the chain's root call
  ladder:  [{ owner, method, options_arg, descriptor? }]   # the factory, the options argument
  setters: [{ owner, method, part: host | port | uri, value_arg, descriptor? }]
  configures: [{ owner, returns: [types] }]   # optional: calls handing back the same object
  unset: { host: localhost, port: 80 }        # optional: the framework's own value of a part
  join: fill_authority
```

One ladder is one shape: a ladder holding any `options_arg` rung is an options ladder, every
rung must be one, it declares `setters` (never `setter` or `may_set_base`) and the join
`fill_authority`; a block ladder's join is `replace_last_segment`. `client_arg` may be
`receiver` here, the root call's receiver (`client.get(…)`), beside an index of the executing
call. The client is found by the producer reader with every rung a stop, asking which object
it is (`which_object`: the requests sent on it do not make it another client); the rung's
options argument by the chain reader, every call `configures` names — a call on an options type
declared to return one of `returns` (an inherited setter returns a supertype) — gathered as the
object configured rather than escaping (ruling 4). Each setter's value is traced by the value
walk on the path the object was reached by — a setter gathered inside a body a hand-off entered
reads a parameter of that body at the call that entered it on that path (`paths.Path.entered_into`,
`entered_position`) — as a string or integer literal, or a configuration expression; any other
answer, or several values, leaves that part set and unread.

**One reading per path, never merged** (spec 2026-11-02-per-path-truth rules 4-6). The client's
factories and the options each was handed are read path by path (`values.producer_paths`, with
rule 9's splits), and each path composes its own address: two factories, one setting port 8080
and one setting none, are two rows; paths giving one address are one row. On a path a part is
the text read, set and unread, proven unset, or unknown. **Proven unset** needs the object built
by the options type's NO-ARGUMENT constructor and every call on it read; such a part takes the
framework's own value, `unset` (Vert.x: `localhost`, 80, CP-56 row 132), a map from a part to a
port number or a non-empty string, refused at load otherwise. Optional: a part with no `unset`
value is unknown. **An object that may be held in a field is not known at all** (rule 2): a value
of its chain stored in a field, or a method of its chain calling the options type through a field
(D00 §5 records no store from a local). A constructor handed anything (`new WebClientOptions(json)`), an unrooted
chain, a path ending `escapes` or `cycle`, a factory overload no rung declares and a client the
walk does not reach leave every part not set by a read call unknown. A path rule 9 cannot call
exact (a side of a split no fact proves; two or more splits that set a part the reader's rows
publish, `client_options.PUBLISHED_PARTS` — a guarded `setSsl` is no split for them) gives rows no
surer than `partial`. **`fill_authority`** is Vert.x's join (CP-56 row group (e)): the defaults
fill the host and the port a request names none of, each on its own, and the request's own parts
— root arguments or `host(…)`/`port(…)` steps — win; an absolute request, or one whose address
was not read, takes neither. The filled parts compose one peer as stated ones do. A default the
request takes that is set and unread, or unknown on the path, leaves the row with its path,
`peer` NULL, `partial` — never the other part alone: with its default port unread, a request
naming its own host has no peer.

**An `options: argN` capture** reads an options object a REQUEST is made from (Vert.x's
`request(m, RequestOptions)`) with the same `setters`, one reading per path as above: its `uri`
part is the `url`, its `host` and `port` the request's own, each only where the chain captured
none of that field itself (a later step wins), and a uri set — read, unread or unknown — sets
`serves: true`. A part proven unset is left to the client's defaults (CP-56 row 126); no `unset`
value is applied to a request's own options. Refused at load in a catalog whose `client_base`
declares no `setters`.

**`collects` accumulates where `captures` overwrites** (F5 §6.2, W29), and the difference
is the whole reason it is a second key rather than a spelling of the first. A capture is
LAST-WINS — a repeated step overwrites its own earlier value — which is right for a url and
wrong for a header: a chain calling `.header(...)` three times would keep the third and say
nothing about the other two, and that is not a smaller answer but a false one. A collecting
step contributes one `endpoint_metadata` entry per visit instead.

Its `kind` is the catalog's own word for what the entry IS — `header`, `query`, `key` — so a
reader is never left inferring it from the name; `name` is optional, because a partition key
and a routing key have a value and no name at all, and writing one in would invent a label
the wire does not carry. **A varargs position contributes one entry per value**:
`header(String name, String... values)` is what the API declares, the scanner models the
call's second argument as an array, and `header("Accept", "a", "b")` sends two values under
one name. Reading the array itself resolves to no literal — which is what a first
implementation did, recording every header as `unresolved` including the ones written as
literals in plain sight.

The value is **redacted where it is read**, not at export ([D01](D01-graph-schema.md) §3),
and an entry whose value is not a literal is recorded present-and-`unresolved` rather than
dropped.

**`roots` replaces the single `root`** — a builder library commonly has several
verb-carrying entry points, each seeding its own `captures`, so this is a list rather than
one fixed starting point. **`steps` are owner-free by default**: a step matches by method
name alone, because the same builder-shaped call sequence appears on more than one concrete
type across a library's surface and an owner gate would just make the catalog repeat itself.
A step may still declare an `owner` where the library itself reuses one method name for two
different roles on two different types — RestClient's `body(Object)` (a request-setter on
its `RequestBodySpec`) and `body(Class)` (a response-extractor on its `ResponseSpec`) are
otherwise indistinguishable by name alone. Two step entries sharing a method name with no
`owner` telling them apart — or the same `owner` — is a broken catalog, refused by name at
load: silent last-wins would hide exactly that bug. **`terminal` is a list**, for the same
reason `roots` is — WebClient reaches its response two ways (`retrieve` and `exchange`), and
both end the chain.

Per chain reaching a terminal: fold captures in order, last wins, and derive one endpoint —
verb from the root, path from the url capture (or `unresolved`, exactly as `single_call`'s
rule above), response from a class literal, a `type_carrier` instance, or `response_is:
array` (§2h), request via §2h's rooting. Unmatched steps pass through uncaptured, and
**a builder that never reaches a terminal derives nothing** — the true answer, not a gap:
a `Request.Builder` built and thrown away made no call. Two chains sharing a prefix each
derive on their own; value ids ([D00](D00-fact-schema.md) §5) keep interleaved builders
apart where adjacency heuristics would fabricate a link between two unrelated calls that
happen to run close together.

**This style requires `chain_reconstruction`** and therefore gates every builder-based
client library. It is the reason that capability matters. Catalogs on this engine:
`spring-webclient.yml`, `spring-restclient.yml` (the synchronous twin), `okhttp.yml`
(`Request$Builder` root, `url`/`post` steps, a `build` terminal joined to `newCall` through
the argument `source` id — [D00](D00-fact-schema.md) §5's `arguments[].source`), and
`ktor-client.yml` (an `HttpRequestBuilder` `<init>` root that is its own terminal, joined to
`HttpStatement`'s constructor; a `receiver_arg: 0` `url` step). A terminal
entry's `terminal_via_argument` is ordinarily the bare flag `true`: any row carrying that
argument link completes the chain. Where a builder's own value could reach more than one
consumer — `Request r = builder.build(); log.debug("…", r);` alongside the real
`client.newCall(r)` — a catalog instead writes `terminal_via_argument: {owner, method}`, and
the join narrows to that one declared call; every other consumer of the same value no longer
counts. Both halves take one name or a list (§3.1's scalar-or-list, A2 Task 8): `owner`
because one library reaches a wire through more than one client, `method` because one
client issues a built request through more than one call — the JDK's `send` OR
`sendAsync`, one builder chain, one address — and two `build` entries in `terminal` would
silently overwrite each other rather than widen the join. An empty list is refused at load.
**The mapping form follows the built value through the value walk** (Quartz spec 2026-10-28
§3c): a declared call consumes a chain's built value where `values.producers_of` on one of
its arguments reaches that chain's terminal site, in the same method or across returns and
parameters — `sqs.sendMessage(request())`, the request built in a private helper and
returned. Each declared call's arguments are walked once per catalog run, from the call's
side. A chain consumed by several declared calls is still one chain end, which lists every
consumer (`ChainEnd.consumers`). The bare `true` stays a same-method `source` match — it
names no executing call, so walking from any row would pair the value with any use of it —
and so does a continuing join (`continue: true`, below), whose walk goes on in the method
that holds the consumer.

**A step's own `captures` may also name `base`** — the other half of ONE address, not a
second address (2F). A builder states its base address once
(`WebClient.builder().baseUrl(…).build().get().uri("/invoices")`) and every request off
that builder appends its own path, so `base` and `url` compose at derive time: base plus
path where a chain captures both, the base alone where it captures no `url`, and the
composed string then read exactly as a written url is — CP-2 splits an absolute literal
into peer and path. **A composed address carrying a placeholder ANYWHERE keeps the whole
expression as `path` with `peer` NULL**, checked before that split rather than after:
`https://${billing.host}/orders` matches CP-2's absolute shape perfectly, and splitting it
would write `${billing.host}` into `peer` as though it were an authority — a peer no
environment ever named. It stays whole until the per-environment peer join resolves it.
**A `base` that was captured and could not be read makes the row unresolved with `path`
NULL**, never the path alone — and a `url` capture that was REACHED and could not be read
does the same, for the same reason: half an address presented as the whole one names a URL
the module never calls. A `url` capture never reached at all is no claim, and the base then
stands alone as the address.

**A root's or a step's own `captures` may also name `host` and `port`** (Vert.x spec
2026-10-30 §3d), each an `argN` position: the authority's two parts where a call names them
apart from its path (`client.get(8080, "inventory", "/stock")`). They compose with the `url`
into ONE peer, `host` or `host:port` where a port is stated, which is the authority CP-2
splits an absolute URL into, so that call and `getAbs("http://inventory:8080/stock")` have
the same peer. Each part replaces only that part of the authority the address already holds,
last wins (Vert.x applies a request's own `host` and `port` over an absolute URL's, CP-56 row
130). A port with neither a stated host nor one in the address is no peer: the host is a
client default, which is never published. Each part is traced to its source as the `url`
is (the literal, the field ladder, then the backward walk with no identity entries, so a host
handed in as a parameter is its callers' literal). The parts are then the address the
absolute form of the same call carries, scheme-relative, read by the reader that reads that
form, so the two forms publish one row: `get(9200, "${search.host}", "/q")` and
`getAbs("http://${search.host}:9200/q")` agree. A part captured and not read leaves the peer
NULL and the row `partial`, the path kept. A uri whose first piece went unread, which `url_of`
writes `<host>…`, keeps that piece as the hole `{}` once a host is stated. Both count as
address fields against `channel` (below).

**A root's own `captures` may say `destination: unread`** (Vert.x Task 12 review), the one
literal the word takes: the framework sends the chain's request to an address the code hands
it apart from the URL, which is not read here (Vert.x's `SocketAddress` forms; CP-56 rows
325-326). The row then has no peer, whatever its URL's authority or a later `host`/`port`
step names, and no client base is joined to it; the path is read as any uri is. It names no
framework type.

`baseUrl` sits BEFORE the row that roots the chain, so a chain's captures are folded from
its PRE-ROOT prefix too — the same `result → receiver` link followed backward from the
root, outermost producer first, so last-wins reads the same in both directions. A row's
`receiver` is one value id and the row that produced it is the one whose own chain key IS
that id; nothing here is a search by proximity.

**Backward folding consults steps that declare an `owner`, and only those** — the same
gate `combinator` puts on rooting an owner-free continuation, for the same reason. Forward
of a root, an owner-free step is already bounded: the walk is chain-rooted, so the step can
only fold into a chain this catalog matched. The pre-root prefix is precisely the part of a
chain no root has vouched for, and an owner-free step reached there would fold ANY
same-named call the value happens to come from — an unrelated registry's own
`uri("registry-key")` read as this row's address, or one chain's capture leaking into
another's row through a shared prefix. So a `base`-shaped step declares its builder type,
and a catalog whose step is owner-free is forward-only, exactly as before.

**A root's or a step's own `captures` may also name `channel`** — `url`'s
destination-shaped counterpart, exactly the distinction `single_call`'s own `url_arg`/
`channel_arg` pair keeps (§2, above): a `url` capture is an address CP-2 may split into
peer and path, a `channel` capture is a destination expression recorded verbatim as `path`
with `peer` always NULL. `google-pubsub-publisher.yml`'s root captures
`Publisher.newBuilder`'s own `channel: arg0`. **A chain's `roots` and `steps`, TAKEN TOGETHER, may
declare `url` or `channel`, never both** — checked over every entry's own captures at once,
not one entry at a time: a chain folds every step's captures into one running set as it
walks (above), so `channel` declared on one step and `url` declared on a *different* step
in the same catalog collide in that one running set exactly as one entry naming both would,
and a per-entry-only check would let the collision load silently.

**A `channel`-declaring entry may also declare `channel_via`**, read through the SAME
literal-first, linked-call-fallback ladder `single_call`'s own `channel_arg`/`channel_via`
pair defines (§2, above) — a `[{owner, method, arg}]` list, tried in order, followed only
once the captured position itself is not a resolved string literal. `channel_via` is
declared alongside `captures` on the SAME root or step entry that captures `channel`, and —
since a root's own captures already fold forward through every later step it reaches — a
root's own `channel_via` ladder rides forward the same way, available to resolve the
chain's `channel` wherever the walk finally derives, with no need to repeat it on a later
step.

**A `url`-declaring entry may also declare `url_via`** (A2 Task 8, spec §12) — `channel_via`'s
ladder applied to the `url` capture, verbatim: a `[{owner, method, arg}]` list, tried in
order, followed only once the captured position itself is not a string literal, and joined
to the linked call in the same method by owner AND method (`linked_constructor`: a named
method through its `result`, `<init>` through the constructed value's `receiver`). The JDK
client's address step is `uri(URI)` and its argument is never a string — `URI.create("…")`
reaches the step as `unresolved`+`source` — so `jdk-httpclient.yml` writes
`url_via: [{owner: java.net.URI, method: create, arg: 0}]` and the address is read off
`URI.create`'s own argument. The answer is then read exactly as a literal written at the
capture: CP-2 splits an absolute one into peer and path, and a `base` composes with it. Two
differences from `channel_via`, both from what a URL is: `arg` is an `int` only (a URL is
one string; `all_strings` is for a list of topics), and a ladder that answers nothing — no
`source`, a linked call no form names, a linked call whose own argument is a `concat` —
leaves the row exactly as a direct read would, `path` NULL at `unresolved`: the ladder can
add an answer, never take one away. **A form may name an `arity`** — `{owner, method,
arg, arity?: int}`, on `channel_via` and `url_via` alike (A2 Task 8 fix round 1) — the
linked call's argument count, the one thing that tells two overloads apart once owner and
method agree: `java.net.URI` declares four multi-argument constructors whose argument 0 is
the SCHEME beside `URI(String)`, so a `<init>` form matched on owner and method alone read
`https` as an address, and the shipped catalogs write `{owner: java.net.URI, method: <init>,
arg: 0, arity: 1}`. A form declaring no `arity` matches every overload, as before.

**A `<init>` root may itself be the terminal** — `new HttpPost("…")` handed straight to
`execute` with no `build()` between (Apache's constructor form): `terminal` names `<init>`
with the same `terminal_via_argument` mapping, and the execute-join reads the row's chain
key — a constructor's `receiver`, the constructed value's id (CP-3), never its void
`result`.

**A step may declare `when`** — `{arg: int, equals: str}`, exactly those two keys — a value
guard on one of the *matched call's own* arguments, for the builder shape where the
capturing method is generic and only the argument says what it set:
`MessageBuilder.setHeader(KafkaHeaders.TOPIC, "raw-messages")` sets a topic, while
`setHeader(anythingElse, …)` on the same chain does not. **`when` guards steps only.** A
root starts the chain, with no prior capture a guard could ever condition, so a `when` on a
root is a broken catalog, refused by name at load rather than silently stripped.

The guard has **three** answers, not two, because "the guard did not hold" and "the guard
could not be read" are different facts:

- the guard argument is a string literal **equal to** `equals` — the step's own captures
  apply, exactly as an unguarded step's would;
- the guard argument is a string literal, but a **different** one — the step still *matched*
  the chain, only its captures do not apply, so nothing it declares overwrites whatever an
  earlier step already folded in (pass-through);
- **anything else** — no argument at that position, the wrong kind, or the compiler's own
  `unresolved` — poisons every *argument* capture (`url`/`body`/`response`/`channel`) the
  step declares to `unresolved`. It might have been the guarded key, and an unreadable key
  must never let a chain keep an earlier confident answer. A later step that writes the same
  key unambiguously supersedes the poison: "can't tell" is an answer this pass records, not
  a state it locks. The step's *literal* declarations (`http_method`, `response_is`, a
  `channel_via` or `url_via` ladder) are not argument reads and carry no `unresolved` form at all, so
  they are left out of the fold rather than poisoned into a value their readers cannot
  interpret.

**A chain may be a REGISTRATION rather than a request** (spec 2026-09-21 §2, §4, §5; the
Spring Integration adapters and flows, `spring-integration-pubsub.yml`,
`spring-integration-amqp.yml`, `spring-integration-kafka.yml`). A value constructed at a
root, configured along its receiver chain, its destination captured from arguments, and its
consumer attached by further calls is the same walk a request builder is — so the words
below extend the style rather than add an engine. Every one is optional; no request catalog
spells one, and the shipped request catalogs' goldens are byte-identical.

```yaml
style: fluent
protocol: amqp
direction: inbound
bean_model: spring                 # §1c — what `bean_via` resolves through
step_model: spring-integration     # §1d — the flow definition's members, merged into `steps`
matches:
  roots:
    - { owner: …AmqpInboundChannelAdapter, method: <init>, descriptor: "(…MessageListenerContainer;)V",
        captures: { channel: { bean_via: arg0 } } }                        # the container BEAN's own chain supplies the queues
    - { owner: …AmqpOutboundEndpoint, method: <init>, descriptor: "(…AmqpTemplate;)V",
        captures: {}, direction: outbound,
        compose: { channel: [exchange, routing_key], join: "/" },
        method_annotation: { annotation: …ServiceActivator, arg: inputChannel, into: channel_link } }
    - { owner: …Amqp, method: inboundAdapter, descriptor: "(…ConnectionFactory;[Ljava/lang/String;)…",
        captures: { channel: arg1 },
        via_argument_of: { owner: …IntegrationFlow, method: from }, continue: true }   # the walk continues along the flow
    - { owner: …IntegrationFlow, method: from, descriptor: "(Ljava/lang/String;)…",
        captures: { channel_source: arg0 } }                                # a flow sourced from a channel
    - { owner: …Amqp, method: outboundAdapter, …, direction: outbound, compose: { … },
        via_argument_of: { owner: […FlowDefinition, …], method: handle }, continue: true }   # a sink: its chain continues into `handle(spec)`
  beans:                                                                    # roots reachable only through `bean_via`
    - { owner: …SimpleMessageListenerContainer, method: <init>, captures: {} }
  steps:
    - { method: setQueueNames, owner: […], captures: { channel: arg0 } }
    - { method: setOutputChannelName, owner: …AmqpInboundChannelAdapter, captures: { channel_link: arg0 } }
    - { method: setOutputChannel,     owner: …AmqpInboundChannelAdapter, captures: { channel_link: { bean_via: arg0 } } }
    - { method: setExchangeName, owner: […], captures: { exchange: arg0 } }
    - { method: setExchangeNameExpression, owner: […], poisons: [exchange] }
  terminal: ["<init>", get]
  field_sources: { … }                                                      # §2j, the same block a request catalog carries
```

- **A constructor root is `{owner, method: <init>}`** — the existing spelling, no sugar —
  and names `<init>` in `terminal:` to be its own terminal: the constructed value IS the
  registration, and a `<init>` root without it derives nothing. `arg0…` are the constructor's
  arguments. **A VOID call on one value folds into its chain; only a value-producing call
  forks.** The walk used to read sibling rows sharing a receiver as a fork — right for a
  builder whose every call returns a new value, wrong for a bean configured by setters, where
  `compose:` could never see both halves. Proven inert for every shipped request catalog (no
  shipped chain has void siblings with differing captures). Consequence, stated: a
  value-returning call on the bean BEFORE its last setter forks the chain and the later
  setters are lost.
- **`descriptor:` on a root or a step** — compared on the PARAMETER portion alone
  (`_same_overload`; F2 §4.1's rule: the return type moves between releases and differs
  between a base type and its subclass) — tells overloads of one name apart where the
  destination sits in a different slot: the ten `Kafka.messageDrivenChannelAdapter` forms,
  `handle(GenericHandler)` at slot 0 beside `handle(Class, GenericHandler)` at slot 1. Two
  same-owner steps of one name must carry distinct descriptors, refused at load otherwise;
  a site with no descriptor matches no descriptor-declaring entry.
- **`direction:` on a root** overrides the catalog's for that registration — the outbound
  handler bean in an inbound catalog. Checked against D00's closed set.
- **Three captures name a CHANNEL rather than an address**, each reading `argN` (a string
  literal is the name) or `{bean_via: argN}` (the argument is a channel bean; its name):
  **`channel_link`** — the channel this registration FEEDS (`setOutputChannelName("ch")`,
  `.channel("ch")` on a flow); **`channel_source`** — the channel a flow CONSUMES
  (`IntegrationFlow.from("ch")`); and **`handler`** — the consumer, reading `argN` (a lambda
  argument's body symbol, joined through `method_symbols`; anything else — a bean, a
  bean-and-method pair — is NULL, resolved) or the literal `none` (a discard: NULL is the
  TRUE answer). **The handler never moves the row's resolution.** An inbound fluent row
  carries `handler`; an outbound one never does.
- **`{bean_via: argN}` on ANY capture field** resolves the argument as a bean through §1c:
  an injected parameter of the method (its `@Qualifier` and name off `caller_parameters`) or
  a direct call to a declaring method of the same class. On a channel-naming field the
  answer is the bean's NAME. On `channel` (or any address field) it is the bean's own
  CONSTRUCTION CHAIN, folded: the bean's declaring method's sites are walked from the
  matching **`beans:`** root — a list validated exactly like `roots` (and refusing
  `direction`, `compose`, `method_annotation`, `via_argument_of`, which nothing reads there)
  whose entries never start a chain of their own — in the bean method's OWN context, and
  the field is read there as `derive` would read it (the ladder, the array read, the
  `channel_via` ladder against THAT method's sites), because value ids are per method and a
  cross-method `source` read is a fabrication path. Every chain end must agree or the field
  is `unresolved`; ONE hop — a `bean_via` met inside the collecting walk is a poison there.
  An unresolved bean reference is the reader's own failure, overwritable by a later literal
  (Spring's setters are last-wins), never a catalog poison. The reason travels, and it is
  one of the value walk's reasons (`terms.REASONS`; ruling 2026-11-05: no reason word of
  the bean fold's own): `external` where no recipe of the module answers (the container
  makes the value), where the one candidate's hierarchy goes into code that is not scanned,
  and for a channel the container makes under its name; `non_enumerable` where several
  beans are candidates and no rung chooses, or where the bean's chain ends disagree;
  `not_readable` for a reference shape the fold does not read (a field, a literal, a call
  to a method that declares no bean), a `bean_via` inside a lambda body (a parameter index
  there is into the LAMBDA's signature), a bean method with no chain, no end capturing the
  field, and a captured value that is not a string. A catalog spelling `bean_via` with no
  `bean_model` is refused at load; the table is built once per run only then.
- **`method_annotation: {annotation, arg, into}` on a root** — the CONSTRUCTING method's
  own annotation supplies a capture: `@ServiceActivator(inputChannel = "ch")` on the `@Bean`
  method that builds a `PubSubMessageHandler` → `channel_link: ch`, the channel that
  outbound bean consumes. Read off `annotation_index` by the full caller symbol; a string
  attribute becomes a literal capture, an absent one captures nothing.
- **`poisons: [field, …]` on a step** marks each field unreadable from that step to the
  chain's end — a SpEL `setTopicExpression(e)` is not a literal; a flow's `route(…)` means
  the message may leave the linear chain, so a `handle` after it is not certainly the
  consumer. **Sticky**: a later capture does not lift it (`POISONED` is refused by identity
  in `fold_captures`), which is the no-false-positive direction and, for a setter pair, a stated miss
  (`setTopicExpression(e); setTopic("t")` reads `unresolved`, `OI-120`). Refused when naming
  a field no root, step or `compose` of the catalog captures. On a ROOT it is silently
  dropped — logged, no catalog writes one.
- **`compose: {field: [halves], join}` on a root** builds one field from two captured halves
  in declared order — `exchange/routingKey`, the form `spring-rabbit-template.yml` publishes.
  Each half goes through the field ladder; a half never captured or unreadable leaves the
  whole field `unresolved` (the framework fills an unset AMQP half from the template's own
  defaults, which the walk does not read). The composed field counts in the url/channel
  exclusivity check.
- **`undeclared_steps: {owner, poisons}` on the catalog** (or on the step model, never
  both) — a site on a listed owner that matches no declared step and is not a terminal
  applies the poisons: a flow-definition member the model does not classify is a divert.
  Elsewhere the unmatched-passes-through default is unchanged.
- **The continuation** — `via_argument_of: {owner, method}, continue: true` on a root or a
  step, or `continue: true` beside `terminal_via_argument: {owner, method}` on a terminal
  entry (a bare `terminal_via_argument: true` with `continue` is refused: it would continue
  into any consumer, a log statement included) — is `terminal_via_argument`'s join that does
  not end the chain: a source spec built by one chain and handed to `IntegrationFlow.from(spec)`
  keeps walking along `from(…)`'s own result chain with the same captures, and so does a
  sink spec handed to `.handle(spec)`. Tested at every row the walk reaches; the consumer's
  pre-root prefix folds first (roots included, so `from("ch")` before `handle(sink)` is seen),
  the handed-on captures on top (prefix poisons stay), then the consumer's own step; **the
  consumer IS the terminal** — no `get()` need be declared for a continued chain, and the
  handed-on chain itself derives nothing. Spec statements before `from(spec)` that are not
  chained onto the spec are not folded, a stated boundary.
- **`channel_via` accepts `method: <init>` with a `descriptor`** beside `arity`, keyed on the
  constructed value's `receiver`: `new ConsumerProperties("t")` at a root's slot, read off the
  `([Ljava/lang/String;)V` constructor's first argument. An `array` argument walks its
  elements through the same forms, one tuple per element, an element no form reaches its own
  `unresolved` — `setQueues(new Queue("a"), new Queue("b"))` is two queues, never one failure
  hiding a readable sibling.
- **Destinations go through the field ladder, one row per varargs element** (§2j; spec §3c).
  Two changes here reach every fluent catalog, both in the ladder's own direction: a
  `parameter` capture carries its site's own caller, so the `@Value`-parameter rung answers in
  this engine (`webClient.get().uri(url)` with `url` the method's own `@Value("${svc.url}")`
  parameter reads the expression — pinned on the shipped `spring-webclient` catalog; a lambda
  body's parameter is never read against the enclosing method), and an `array` capture's
  elements each take the ladder (`Amqp.inboundAdapter(cf, this.valueQueue)` derives its
  `${…}` expression).

**What a registration chain WRITES** ([D01](D01-graph-schema.md) §3, `channel_bindings`).
An inbound chain that captured a resolved `channel_link` BEFORE any handler writes a `fed_by`
edge — the channel, the constructing method, this catalog's protocol, the destination, the
row's own resolution — and NO row of its own: the join pass mints one row per reader of that
channel and one with `handler` NULL for a feeder nobody reads, so a linked adapter is never
counted twice. A `channel_link` captured AFTER a handler (`handle(h).channel("y")`) is that
handler's OUTPUT channel: the row derives with `h` and a `sends_to` edge is written. A
handler captured after a readable link (`.channel("x").handle(h)`) is a READER of `x`:
`fed_by(x)` and `read_by(x, h)`, no row, the join minting the row beside any annotated reader
of `x`. A `channel_source` chain: a wire captured → the row becomes OUTBOUND (`caller` the
flow method, `path` the wire) and the source is fed outbound; a handler and no wire →
`read_by(source, handler)`, no row; neither → nothing (a bridge). An unresolved, poisoned
or unnameable link → the row with `handler` NULL and no edge (a channel we cannot name is
not a channel we can bind). An outbound chain always writes its row, and its link as an
outbound `fed_by` so no question is asked for the channel it consumes. Edges accumulate
across callers and insert once per run; the channel index's `read_by` names are what
`bean_via`'s name rung reads, which is why the channels catalog runs first (§3).

### `combinator`

> **A call through a compiler-emitted `$default` bridge reaches every rule as the function it
> stands for.** Every rule in this style (and in `single_call`/`fluent`) matches a call site's
> own name and erased descriptor, and a call that omits a defaulted parameter invokes the
> synthetic `name$default(…, mask, marker)` bridge — a different name and arity. Until
> 2026-09-20 no rule named it and the route derived nothing (`kotlin-default-bridge-calls`,
> closed). Now `resolve/base/effective_calls.py` re-targets such a site once per load, before any
> engine runs, to the sibling its `bridge_of` fact names ([D00](D00-fact-schema.md) §5): the
> mask and marker slots drop, each parameter the mask says the caller omitted becomes
> `{kind: unresolved, reason: defaulted}` — a defaulted PATH is an unresolved row, never a
> guessed default — and a catalog declares the function's own form alone. The same projection
> point hands an engine a class-compiled lambda (`instance`, or the `enum`-kind singleton of a
> non-capturing one) as the `lambda` its type fact's `lambda_body` names, so a `body_arg` or
> `handler_arg` reads its body. Neither projection names a language; both leave the raw
> `call_sites` facts untouched.

Neither one call (`single_call`) nor one chain (`fluent`) carries the declaration here:
the router is a **tree**, assembled by handing predicate objects, subtrees and whole
routers to further calls as arguments, rather than fluently through one receiver.
Spring WebFlux's functional routing is the fixture case — `RouterFunctions.route(...)`/
`.nest(...)` in Java, `coRouter { }` in Kotlin — but nothing below names either language:
every edge the walk follows is already in the facts
([D00](D00-fact-schema.md) §5) — a predicate argument links to its producing call
through `source`, a chain link through `result` → `receiver`, and a subtree or a nested
body arrives as one more linked argument, `lambda`-kind where the compiler moved the
block into a method of its own.

```yaml
style: combinator
requires: [call_site, string_constants, chain_reconstruction]
matches:
  entries:
    - { owner: org.springframework.web.reactive.function.server.RouterFunctions,
        methods: [route, nest], handler_arg: 1 }
    - { owner: org.springframework.web.reactive.function.server.CoRouterFunctionDslKt,
        method: coRouter, body_arg: 0, origin_param: 0 }
  vocabulary:
    verbs:
      - { owner: "…RequestPredicates", method: GET, verb: GET, path_arg: 0 }
      - { owner: "…CoRouterFunctionDsl", method: GET, verb: GET, path_arg: 0, handler_arg: 1 }
      # The builder's four `GET` overloads, one rule each (spec §3, §4):
      - { owner: "…RouterFunctions$Builder", method: GET, verb: GET, arity: 1,
          handler_arg: 0, extends_receiver: true }
      - { owner: "…RouterFunctions$Builder", method: GET, verb: GET, arity: 2,
          arg_types: { 0: java.lang.String }, path_arg: 0, handler_arg: 1, extends_receiver: true }
      - { owner: "…RouterFunctions$Builder", method: GET, verb: GET, arity: 2,
          arg_types: { 0: "…RequestPredicate" }, predicate_arg: 0, handler_arg: 1, extends_receiver: true }
      - { owner: "…RouterFunctions$Builder", method: GET, verb: GET, arity: 3,
          path_arg: 0, predicate_arg: 1, handler_arg: 2, extends_receiver: true }
      # A served route with no handler method (spec §6):
      - { owner: "…RouterFunctions$Builder", method: resources, verb: GET, arity: 2,
          arg_types: { 0: java.lang.String }, path_arg: 0, handler: none, extends_receiver: true }
    prefixes:
      - { owner: "…RequestPredicates", method: path, path_arg: 0 }
      - { owner: "…RouterFunctions", method: nest, path_arg: 0, subtree_arg: 1 }
      - { owner: "…CoRouterFunctionDsl", method: nest, path_arg: 0, body_arg: 1, origin_param: 0 }
      - { owner: "…RouterFunctions$Builder", method: path, arity: 2,
          arg_types: { 1: java.util.function.Consumer }, path_arg: 0, body_arg: 1,
          extends_receiver: true, origin_param: 0 }
    media:
      - { owner: "…RequestPredicates", method: accept, fills: produces }
    media_values:
      owner: org.springframework.http.MediaType
      values: { APPLICATION_JSON: application/json }
    composers:
      and: [{ owner: "…RequestPredicate", method: and }]
      or:  [{ owner: "…RequestPredicate", method: or }]
  continuations:
    - { name: andRoute, owner: "…RouterFunction" }
    - { name: andNest,  owner: "…RouterFunction", path_arg: 0, subtree_arg: 1 }
    - { name: and,      owner: "…RouterFunction" }
    - { name: build,    owner: "…RouterFunctions$Builder" }
    - { name: filter,   owner: "…RouterFunctions$Builder", pass_through: true }
  origins:
    - { owner: "…RouterFunctions", method: route, arity: 0 }
  # path_join: leading_slash   # only where the framework itself joins segments (Javalin)
```

The chain form (spec §12 words 3–5), measured on `spring-cloud-gateway-server-webflux`
5.0.0: a route is a RECEIVER chain of predicate calls on the body's parameter —
`r.path("/a").and().method(GET).filters(f).uri(x)` — composed by the zero-argument
`and()`/`or()` and emitted by the chain's last call, the terminal:

```yaml
matches:
  entries:
    - { owner: "…RouteLocatorBuilder$Builder", method: route, arity: 2,
        arg_types: { 0: java.lang.String }, body_arg: 1, origin_param: 0 }
    - { owner: "…RouteLocatorBuilder$Builder", method: route, arity: 1, body_arg: 0, origin_param: 0 }
  vocabulary:
    prefixes:
      - { owner: "…PredicateSpec", method: path, arity: 1, path_arg: 0 }
    verbs:
      - { owner: "…PredicateSpec", method: method, arity: 1, verb_arg: 0 }
      - { owner: "…UriSpec", method: uri, arity: 1, terminal: true, handler: none }
    chain_composers:
      and: [{ owner: "…BooleanSpec", method: and }]
      or:  [{ owner: "…BooleanSpec", method: or }]
    negators:
      - { owner: "…PredicateSpec", method: not }
      - { owner: "…BooleanSpec", method: negate }
  continuations:
    - { name: build,   owner: "…RouteLocatorBuilder$Builder" }
    - { name: filters, owner: "…BooleanSpec", pass_through: true }
  origins:
    - { owner: "…RouteLocatorBuilder", method: routes, arity: 0 }
```

**Five grammar blocks, and each is catalog data alone — nothing below names a
framework:**

- **`entries`** declares where trees start, in two shapes. An **argument-rooted**
  entry (`{owner, methods, handler_arg}`) is a call that takes a predicate and a
  handler as its own arguments — Java's static `route`/`nest`. A **body-linked**
  entry (`{owner, method, body_arg}`) is a call whose `body_arg` names, as a
  `lambda`-kind argument, the method holding the routes — Kotlin's `coRouter`, whose
  builder body the compiler puts in a synthetic method of its own. The walk roots
  ONLY at the entry call and jumps to the named method; a prefix rule's own
  `body_arg` (below) makes the same jump one level deeper. Body methods are never
  rooted on their own — a method that merely *contains* a vocabulary call is not a
  root, because rooting it too would double-derive every nested route, once
  prefixed and once bare (2E checkpoint F4, the frozen defect this rule exists to
  close). The entry owner and the vocabulary owner are routinely two different
  types — `CoRouterFunctionDslKt` (the file facade with the static entry point) is
  not `CoRouterFunctionDsl` (the DSL type every builder call carries) — so a
  catalog declares both. A body-linked entry takes `arity` and `arg_types` exactly
  as a verb rule does (spec §3, below), and two of them sharing owner, method and
  arity that type no shared position differently are refused at load: the gateway's
  `route(String, Function)` and `route(Function)` link their body at 1 and at 0, and
  matched on owner and name alone the first entry claimed both calls.
- **`vocabulary`** maps owner+method to a role. `verbs` and `prefixes` are LISTS,
  scanned per call, so one name may carry several rules — a builder declares four
  `GET`s — and two keys tell same-name overloads apart (design spec
  `2026-09-11-combinator-overload-discrimination-design.md` §3): `arity` is the
  call's argument count, and `arg_types` maps a position to the dotted type the
  call's own erased descriptor must carry there. Two rules sharing owner, method
  and arity must type some shared position DIFFERENTLY, or the catalog is refused
  at load naming both — never file order (§3c). A call the vocabulary names that no
  rule accepts derives ONE row, `resolution: unresolved` — never silence, never a
  position read off a sibling overload (§3's G-13 guard). A verb rule carries its
  verb and whichever positions the overload has: `path_arg` (a literal path),
  `predicate_arg` (the position whose producing call's constraints — a path, a
  media guard, a composed predicate — fold into the route), both, or neither, which
  is a catch-all serving every path and publishing `/**` at `resolved` (§7 case 3).
  A rule may instead state a literal path itself — `path: ""`, the empty string —
  for an overload that serves exactly the prefix it sits under (Javalin's
  `ApiBuilder.get(Handler)` registers `prefix + ""`, measured on 6.4.0): that route
  READ a path, so it is never a catch-all, and under `path("/x", …)` it is `/x`
  rather than `/x/**`. A one-position predicate factory becomes a route only once
  some entry attaches a handler to it, while a rule naming `handler_arg` — or `handler: none`, a route
  SERVED with no handler method, which is what a static-resource pattern is (§6) —
  declares the whole route itself. `extends_receiver: true` on a verb or a prefix
  is the builder form (§4): the call declares its own route AND carries on the
  chain its receiver holds, so the routes to its left are folded in front of its
  own, exactly as a continuation folds them. `prefixes` contribute a path
  (`path_arg`) or a predicate's constraints (`predicate_arg`), plus optionally the
  `subtree_arg`/`body_arg` holding the routes they prefix — declaring both on one
  row is nonsensical and never arises, since a subtree is a same-method expression
  and a body is a compiler-moved one. `media` (which of `consumes`/`produces` a
  predicate fills — `accept` is request-matching semantics: a route guarded by
  `accept(JSON)` *serves* clients that accept JSON, not the reverse), `media_values`
  (an enum type's member names to their declared wire values), and `composers`
  (`and` merges constraint sets into one; `or` duplicates the route per branch, over
  ANY predicate kind — verbs, paths, media alike — the `all_methods` precedent
  generalised), and **`request_requirement`** — a LIST of verb-shaped rules `{owner,
  method, arity?, arg_types?, kind, name_arg, value_arg?, requirement}` for predicate
  factories that constrain WHO is served and nothing about the address
  (`RequestPredicates.queryParam(String, String)` and `(String, Predicate)`, told apart by
  `arg_types`; the servlet twin's `param`, kind `param`), folded where a predicate argument
  or an `and` reaches them exactly as `media` is, and held to the same overload check
  (§2k). A verb rule may name its verb OFF THE CALL instead of beside the
  owner — **`verb_arg: n`** in place of `verb` (spec §12 word 5): the argument at
  `n` is an enum member, whose name is the verb (`method(HttpMethod.GET)`); a
  string literal, the verb exactly as written — `HttpMethod.valueOf` keeps the
  case it is handed (measured on spring-web 7.0.9), so the engine changes no
  spelling; or an array of those, a vararg, one branch per element
  (`method(GET, POST)` is two routes). Anything else there — a variable, an array
  holding one, an empty array — poisons `method` alone; the path stays. `verb_arg`
  sits on a verb rule declaring no `verb`, is an index from 0 and, where the rule
  declares an `arity`, lies below it; anything else is refused at load. **A path
  argument that is an ARRAY of string literals** — `path("/a", "/b")`, a vararg —
  is one branch per element, for EVERY rule that reads a path (a prefix's
  `path_arg`, a verb's, a nest-shaped continuation's), each element read through
  the same `path_join` a single literal is; an array holding anything else, or
  holding nothing, is an unreadable path.
- **A prefix may set more than a path — the selector form** (spec 2026-09-19 §4b; Ktor's
  `method(Get) { }`, `accept(Json) { }`, `header("X", "v") { }`). A `prefixes` rule may
  declare, beside or instead of `path_arg`, any of: **`verb_arg`** — the verb of every route
  beneath it; **`media_arg` + `fills`** (`consumes`/`produces`, both keys together, the
  position read as a `media` rule reads its arguments, a vararg array included); a
  **`request_requirement`** `{kind, name_arg, value_arg?, requirement}` — a header, query
  parameter or cookie the routing tree demands of every route beneath (§2k); or none of
  them, a pure scope. A selector's verb, media and requirements sit in the scope and apply
  to every route beneath as a path prefix does. A route whose own verb DISAGREES with the
  scope's (`method(Post) { get("/x") { } }`) is a node the framework registers and never
  dispatches — Ktor's `HttpMethodRouteSelector.evaluate` returns its failure constant on a
  mismatch (CP-24 row 7) — and publishes NOTHING: a row of either verb would be an endpoint
  that is not on the wire, and an unresolved row a phantom (A2); stated on the catalog and
  in COVERAGE. Both value tables take a **`getters:`** form beside the member-name one —
  `media_values: { getters: { "<owner>#<method>": <value> } }` and a new **`verb_values`**
  with the same shape — for a constant that reaches a call site as the RESULT of a getter
  call (`HttpMethod.Get` is `HttpMethod$Companion.getGet()`, `ContentType.Application.Json`
  is `ContentType$Application.getJson()`, CP-24 rows 3–4), looked up through the argument's
  `source`; a getter the table does not name reads as nothing — media NULL, a poisoned
  verb — never as its own name. `verb_arg` on a prefix, `media_arg` without `fills` or
  outside a prefix, `request_requirement` on anything but a prefix or a `pass_through`
  continuation, a `verb_values` holding anything but `getters`, and a getter key that is not
  one owner and one member are each refused at load. **`verb_values` also takes `fields:`**
  (spec 2026-10-26 §3a) — `"<owner>#<field>": <verb>` — for a verb that reaches a call site
  as a STATIC FIELD, not a getter's result: Ktor 3.6.0 declares `HttpMethod.Get … Query` as
  public static fields and user code reads one with a `getstatic`, so the argument carries
  the field's `symbol` and is looked up on its `(owner, field name)`. Its kind is `enum`,
  because each field is typed as its own owner (D00 §5 reads that shape as `enum` whether or
  not the type is a language enum; measured on the CP-54 probe module), and `field` for a
  static field of any other type; the table reads both, and is consulted BEFORE an `enum`
  argument's own member name, which for `HttpMethod.Get` is `Get`, not the verb. The
  two forms sit side by side, since Ktor 3.0.3 code still calls the getters; a field the
  table does not name reads as nothing, the same poisoned verb. The reader is one function
  shared with `fluent` (`shapes/member_values.py`). A `fields` key that is not one owner and
  one field is refused at load, as a getter key is.
- **A verb rule may set a media column instead of a verb — the media-guarded route**
  (spec 2026-09-21 §7a; `dsl-media-route`). `accept(MediaType, Function1)` /
  `contentType(MediaType, Function1)` on the Spring Kotlin router DSLs declare a route under a
  media guard alone — no verb, no path — and are `verbs` rules `{owner, method, verb: null,
  arity: 2, media_arg: 0, fills: produces | consumes, handler_arg: 1}`: `media_arg` + `fills`
  (both keys together, the position read as a `media` rule reads it) on a VERB rule as on a
  prefix, and `verb: null` explicitly. One row, `method` NULL, path `/**` (or the enclosing
  nest's), the media set, the handler named — exactly how `route(predicate, handler)` renders;
  **no `all_methods`** on the router catalogs, because `resources(…)` is a verb-less row too
  and serves GET/HEAD/OPTIONS only (CP-29 row 9 records `HttpMethod.values()` and why it is not
  used). Two refusals and one dispatch rule, because the same NAME is also a `media` rule's
  (the vararg factory `accept(MediaType…): RequestPredicate`, CP-29 row 10): a verb rule on a
  name a `media` rule also reads MUST declare an `arity`, else the media rule is unreachable;
  `fills` without `media_arg` (or the reverse) on a verb is refused; and a call on such a name
  that no verb overload accepts falls to the media rule (`falls_to_media`), so the arity-1
  vararg still fills `produces` beside its arity-2 twin. `_carries_a_handler`'s unresolved row
  stays for a media name WITHOUT a verb rule.
- **A verb-less terminal and `all_methods`** (spec 2026-09-19 §4c). A `terminal: true` verb
  rule may declare neither `verb` nor `verb_arg`: it takes the scope's verb, and where none
  is in scope its RESOLVED route fans out through the catalog's top-level **`all_methods`**
  — the framework's own default-methods list, one row per member, the word `spring-mvc.yml`
  already uses for a bare `@RequestMapping` — while a catalog declaring no `all_methods`
  keeps the route with `method` NULL, resolved (the builder's `route(predicate, handler)`
  reading). `all_methods` on a `combinator` catalog is validated as a non-empty list of
  upper-case tokens. Ktor's `handle { }` is the case: a MEMBER of the `Route` interface, so
  its rule is on owner `Route` with no `receiver_arg` (the receiver is the site's own,
  tested against the origin as member verbs are) and `path: ""` — it registers on the
  receiver node itself, `/` at the routing root, never `/**`. **Every OTHER verb rule must
  say its verb**: a non-terminal rule with neither `verb` nor `verb_arg` is refused at load,
  where it used to be read silently as `verb: null`.
- **A verb rule may name its own `protocol`, and `verb: none`** (spec 2026-10-26 §3b, §3g
  item 5). A framework that registers another protocol through the SAME routing tree — Ktor's
  `webSocket`, `webSocketRaw` and `sse`, static extensions on `Route` written inside the same
  blocks as `get` — declares those calls as `verbs` rules carrying **`protocol:`**, one of
  [D00](D00-fact-schema.md)'s protocols: the rows they derive carry it in place of the
  catalog's own, and they nest through the catalog's one `entries` and `prefixes` list, never
  a copy per protocol. The protocol is part of the identity the batch deduplicates on, so an
  `sse` and an `http` `GET /x` are two rows. **`verb: none`** — distinct from `verb: null`,
  which takes what the predicate or scope supplies — is a VERBLESS route, as a WebSocket
  route is (every shipped WebSocket catalog is verbless, `all_methods: []`): its rows carry
  `method` NULL, it never takes the verb of the scope it sits in, and it is never fanned out
  through `all_methods` — a `webSocket` under a bare `route` is one row, not seven. **Whether
  it exists under a verb scope is the framework's** (DR-6). Where the framework registers it
  under a verb all the same, **`registered_verb:`** names that verb, and the route agrees or
  disagrees with a scope's verb exactly as a route of that verb would: Ktor wraps every
  WebSocket route that has a path in `route(path, HttpMethod.Get)` (read off the 3.6.0 jar),
  so those rules declare `registered_verb: GET`, and `method(HttpMethod.Post) {
  webSocket("/ws") { } }` publishes NOTHING — the A2 silence `get("/ws")` gets there — while
  under `method(HttpMethod.Get)` or no verb scope it is one verbless row, and under a scope
  whose verb could not be read it is unresolved, as `get` is. Without `registered_verb` (Ktor's
  path-less WebSocket forms, which register no verb selector) the route is never dropped and
  an unreadable scope verb is not its poison. A rule naming a fixed `verb` with a `protocol`
  (`sse(path)`, `verb: GET`) folds as any verb does; a `terminal` may carry a `protocol` too
  (the path-less `sse { }`, which is `handle { }`). The path canonicalisation stays gated on
  the CATALOG's protocol (ruling R8): those routes are URLs the same server serves.
  `protocol` on anything but a verb rule, or naming no D00 protocol, and `registered_verb`
  anywhere but beside `verb: none`, or not an upper-case verb, are refused at load.
- **Helper following and `follow_calls`** (spec 2026-09-19 §4a). A call inside a linked
  body that no catalog word claims, whose target is a module-local method with a body, is
  FOLLOWED when the body's origin flows into it as an ARGUMENT `{kind: parameter, value:
  <origin>}` — Ktor's `fun Route.api() { get("/x") { } }` called from `routing { api() }` is
  `invokestatic api(Route)` with the block's own parameter as its argument — and the walk
  runs inside the callee with that parameter as its origin, under the caller's accumulated
  prefix, verb, media and requirements: `route("/api") { api() }` gives `/api/x`. A body
  with no origin follows module-local calls only where its linking rule — an entry or a
  prefix carrying `body_arg` — declares **`follow_calls: all`**, the one value: Javalin's
  `apiBuilder`/`path`, whose static verbs throw outside the block (CP-25 row 1), so a
  helper reaching one was called from inside it; the Spring router's `Supplier` bodies
  declare nothing and stay a miss. Two guards and no semantics: a visited set keyed
  `(callee, origin index)` and a depth bound of sixteen calls, whose exhaustion publishes
  NO endpoint row and ONE `routing_depth` open question per run with every deep chain as a
  candidate ([D01](D01-graph-schema.md) §3). Stated boundaries: a member call ON the origin
  (the origin as the callee's receiver) is not followed; a callee with no body — an
  interface or abstract method — is not followed (A10); a block held in a local and invoked
  later is `Function1.invoke`, not a module-local call. `follow_calls` anywhere but an
  entry or prefix with `body_arg`, or with any value but `all`, is refused at load.
- **The chain form** (spec §12 words 3–4). Some frameworks write a route not as a
  tree of predicate ARGUMENTS but as a RECEIVER chain of predicate calls on the
  body's parameter, composed by the zero-argument `and()`/`or()` and emitted by the
  chain's last call — `r.path("/a").and().method(GET).filters(f).uri(x)`. Three
  words read it. **`chain_composers: {and: [{owner, method}], or: […]}`** are the
  composers written ON the chain: `and()` is the merge that happens anyway, `or()`
  makes the next contribution a branch of its own — left-associative, as the
  framework composes it, so `a.or().b.and().c` is `(a or b) and c`. The alternative
  an `or()` opens may be a pass-through — `path("/a").or().host(h)` — and a predicate
  the walk reads as nothing is a branch constraining nothing, which serves every
  path: that route is `/a` AND `/**`, two rows, never `/a` alone; an `or()` followed
  by nothing but the terminal opened no alternative, and the route is what stood
  before it. **`negators:
  [{owner, method}]`** — `not(fn)`, `negate()` — poison every branch of the route
  they sit in: a negated predicate still serves something, and what it serves is
  not readable from the negation, so the row is `unresolved` rather than the
  un-negated path published as the address (word 3). **`terminal: true`** on a verb
  rule — with `handler_arg`, or `handler: none` where the framework's route names no
  handler method, as the gateway's `uri(x)` does not — is the call whose routes are
  its receiver chain folded as CONSTRAINTS: the head is the declared origin or the
  body's origin parameter (the same head check every chain in a body gets — a head
  on a field, on another parameter, or on a receiver nobody produced is one
  unresolved row, spec §13 case 6), pass-throughs are stepped over, every other
  rule's constraints merge into each branch, `or()` opens a branch, a negator or a
  call the vocabulary does not know poisons all — merged with the terminal's own
  constraints (whichever of `verb`/`verb_arg`, `path_arg`, `predicate_arg` its rule
  declares; a bare terminal contributes nothing). A route whose constraints read no
  path serves every path, `/**` (§7 case 3), decided ONCE after the merge — a route
  with only `method(GET)` publishes `GET /**`, and `r.uri(x)` alone `/**` with no
  verb — and only where the catalog serves URLs (inbound HTTP): an outbound catalog
  serves nothing, so a terminal route there that read no path has its path
  poisoned instead. (A NON-terminal route-declaring form — a verb with `handler_arg`,
  an entry — is not gated that way and would publish `/**` under an outbound catalog
  too; the decision is that a terminal is the only route-emitting form an outbound
  combinator catalog is expected to use, and no shipped one exists.) A terminal
  extends its receiver as a builder verb does, so the calls before it are never trees
  of their own; a chain composer or a negator whose chain reaches no terminal declares
  nothing. A chain composer or a negator on an (owner, method) a verb, prefix, media
  or argument-`composers` rule already names — or a continuation on a chain
  composer's or negator's name, as on a composer's — is refused at load, as is
  `terminal` without a handler answer, beside `extends_receiver`, on anything but a
  verb, or on a name a prefix or media rule claims.
- **`continuations`** are the calls that merge route SETS along `result` →
  `receiver`, `fluent`'s own steps discipline extended: a plain name matches any
  owner, useful for reaching a step inside a chain already known to be this
  catalog's; a mapping narrows the same name to one `owner`, and — for the
  nest-shaped form — adds `path_arg`/`subtree_arg`, which fold the *whole router* at
  that argument under this call's own prefix rather than reading a handler it does
  not have; a mapping declaring `pass_through: true` carries the chain on and reads
  NO argument — a filter, an attribute, an error handler is never a route, and an
  undeclared one costs every route to its left (§4b) — unless it also declares a
  **`request_requirement`** `{kind, name_arg, value_arg?, requirement}`, in which case it
  reads that one thing: Spring Cloud Gateway's `header(String[, String])`,
  `query(String[, String])`, `query(String, Predicate)` and `cookie(String, String)` carry the chain on
  AND state what the route demands, folded onto every branch of the chain they sit in (or
  the branch an `or()` opens); a `value_arg` the call does not carry reads value NULL, and
  one it carries as anything but a string literal — a predicate, a variable — reads value
  NULL too and stays `resolved`: "name required, value unread" (§2k). **Every continuation that
  can END a chain needs an `owner`.** A bare `and` matches a method name half the
  libraries on a classpath declare; rooting at every one of them would invent a
  router out of any two-argument call that happens to share the name. The cost is
  stated rather than hidden: an owner-free continuation extends a walk some real
  root already reaches, but never roots one by itself. A builder chain roots at its
  `build()` — the outermost call nothing consumes (§4). **The rooting rule, whole:**
  a root is an entry call, an owner-declaring continuation, or a receiver-extending
  verb or prefix whose chain's HEAD is a call in the same method rather than one of
  the method's own parameters — the statement form, `var b = route(); b.GET("/a",
  h); b.POST("/b", h); return b.build();`, where the builder is mutable and nothing
  consumes any verb's own result — and it roots only when its own result is
  consumed by nothing in that method (§4 as ruled). Two equal verbs folded into one
  route merge to that verb; two different ones poison it. And a method some LINKING
  call names as its body — a `body_arg`, a nest-shaped continuation's `subtree_arg`
  — is never scanned for roots of its own: it is folded exactly once, by whichever
  root reaches the call that links it. A `Supplier` body is a whole chain, origin
  to `build()`, and scanning it would publish its route a second time, bare, with
  the compiler-generated lambda as declarer (A1 final review, I-1).
- **`origins`** are the calls a chain STARTS at — rules of the verb shape,
  `{owner, method, arity, arg_types?}`, matched the same way. A receiver produced by
  one contributes zero routes and poisons nothing; a receiver produced by anything
  else the walk cannot read is one unresolved row (§4b). `arity` is what tells the
  argument-less builder factory from the two-argument route of the same name, which
  heads every `andRoute` chain and must keep its route.
- **`path_join`** (catalog-wide, beside `origins`) says how the framework joins the
  segments its prefixes and verbs are handed, and applies to every literal path the
  fold reads. Absent, segments concatenate verbatim, exactly as written — the Spring
  catalogs. `leading_slash` is the join a framework that normalises each segment
  itself performs: a `/` goes in front of a segment unless it already starts with one,
  is empty, or is the bare `*` — Javalin's `prefixPath`, measured on 6.4.0, under which
  `path("api", …)` and `path("/api", …)` are one registration — so `path("users", () ->
  path("{id}", () -> get(h)))` reads `/users/{id}`, never `/users{id}` glued and
  resolved. The empty literal `path: ""` above is one of the three exceptions and is
  never prefixed. Any other value is refused at load.

**Where a body's chain starts — `origin_param` and `receiver_arg` (spec §10, §12
words 1–2).** Inside a linked body the builder is one of the body method's own
parameters, and a call on it carries no producing call — its `receiver` is null and
its `receiver_parameter` (D00 §5) is that parameter's index. A null `receiver` is
ALSO what a field receiver and a value the extractor could not follow get, so
"no receiver" alone cannot say the call sits on the builder the framework handed
the block. `origin_param: k` on a body-linked entry or on a prefix carrying
`body_arg` says which of the lambda's parameters the routes sit on, and the engine
resolves it against the body method exactly: the functional interface's parameter
`k` is the body method's parameter **`captures + k`**, `captures` read off the
linking site's own `lambda` argument (D00 §5) — both compilers lay captured values
out before the interface's parameters, so the index is not a catalog constant, and
a rule that named the body method's index directly would be wrong for every lambda
that captures something. In such a body every route-declaring call is checked at
the HEAD of its chain — the receiver-extending verb or prefix the chain begins on,
or the call itself where it extends nothing (a DSL's `GET("/x") { }` is a chain of
one): a head on the origin parameter is clean and contributes nothing; a head
that is a field, another parameter, or a value the extractor could not follow is
not the origin, and EVERY route that chain yields is `unresolved` — the head's
own, each verb's along the chain, a nested body's under the prefix — because all
of them are registered on whatever the head sits on, and a route on another
builder is never attributed to this one (spec §13 case 6): one unresolved row per
route, each with its own handler, never a resolved row beside a poison. (At root
level, outside any body, the builder-form rule of §4b is untouched: an unread head
costs the routes to its LEFT as one row and the rest derive.) A STATIC call has no
receiver and is never held to the origin. An unbound instance reference used as
the lambda (`captures: -1`, D00 §5) puts the interface's parameter into the body's
`this`, which no parameter index names: every head in that body poisons — spec
§10b's stated limit, honest rather than guessed. **The permissive rule, stated:** a body linked by a rule
WITHOUT `origin_param` — and one whose linking argument carries no `captures`, a
fact written before the extractor recorded it — reads a null receiver as the
body's own parameter, as every shipped rule did before this word existed; that is
exact only while a body never holds a field receiver, which is why the shipped
`coRouter`, `router`, DSL `nest` and `Consumer`-bodied `path`/`nest` rules all
declare `origin_param: 0`. A `Supplier` body has no parameter and declares none.
`origin_param` sits only beside a `body_arg` on an entry or a prefix, and is
refused at load anywhere else — a verb, a continuation, a rule linking no body.

`receiver_arg: n` on a verb or a prefix is the same check for the
extension-receiver form, where the framework hands the block its receiver as an
ARGUMENT of a static call (Kotlin's `get(route, "/x") { }` under `route("/api") { }`):
argument `n` must be `{kind: parameter, value: captures + k}` of the enclosing body
— the origin parameter — or the route is not under this body's prefix at all and
the row is `unresolved`. `get(someOtherRoute, "/x")` inside that block is not under
`/api`, and the engine will not say it is. `receiver_arg` sits on a verb or a prefix, is an index from 0 and,
where the rule declares an `arity`, lies below it; anything else — an entry or a
continuation carrying it included — is refused at load.

**The walk, one core for both shapes.** From an argument-rooted entry, or from a
body-linked entry's own named method, every argument is resolved through its
`source` link recursively: predicate subtrees fold into (verb, path, consumes,
produces); a prefix pushes its own contribution onto every route its subtree or
body yields; a continuation merges the route sets on either side of it. Each leaf
route derives one row: the catalog's declared `protocol`/`direction`, the verb, the
concatenated prefix+path, the handler symbol (a bound method reference resolves to
the real target, an inline block to its synthetic body — both joined against the
scanned symbol facts and written module-prefixed, never fabricated; an adapted
function object read as an `instance` of a generated class is not a method symbol
at all, and reads NULL rather than being invented), `evidence: compiler`. Rows
enter the same `endpoints` table as every other style, dedup and merge unchanged.

**Honesty rules, verbatim from the design spec.** An unreadable part poisons
EXACTLY its own column: a variable path leaves `path` NULL and the row
`unresolved`; an unreadable media constant leaves only that media column NULL,
since the verb and path — the wire identity — are intact and the row stays
`resolved` (2E checkpoint F1's ruling: Spring's own vararg `accept(MediaType...)`
constants are, in real bytecode, exactly this case — the `ANEWARRAY` producing the
array has no case in the extractor's argument reader, so the argument is a bare
`{"kind":"unresolved"}` with no `source` and no `symbol`, and the media vocabulary
above is declared *specified-but-unread* against that fixture, proven by a
synthetic-facts unit test rather than the live scan, for the day the extractor
grows the missing case). A router composed from another method's own return value
— the walk is per-method BY DESIGN — derives ONE unresolved row for the reference
rather than a silent absence: the facts would support following it, and spec §1c's
boundary is a stated one, not a gap the evidence left open. A `media` call handed a
`lambda`-kind argument — the route-declaring overload of a media-contributing name, a
Kotlin DSL's `accept(MediaType, Function1)` — derives ONE unresolved row rather than
nothing: its name is claimed, so it is consumed into the tree, and a media rule declares
no route; reading it (the media value as the route's own constraint, plus its handler)
is a catalog word this grammar does not have yet (`dsl-media-route`, A1 Task 5 review).
A `composers` call is not read that way: no measured `and`/`or` overload carries a
handler, so a lambda operand on one is a predicate, and it contributes constraints only.
`request_shape`/
`response_shape` stay honestly NULL always: a functional handler's signature is
`Request → Response`, and its payload contracts live inside its body — `bodyToMono`
calls and their like — which is call-evidence work for a later phase, not a
signature this style can read.

**Two PATH predicates inside one `and`-chain CONCATENATE rather than poison, and
the resulting row still emits `resolved`** — the identical fold that composes a
`nest` prefix onto whatever its subtree contributes, run twice in the same chain.
This is a deliberate asymmetry from the doubled-verb case above, and it is stated
openly rather than smoothed over: `and`ing two full path patterns together
(`path("/a").and(path("/b"))`) is a degenerate input to begin with — no real
request path satisfies both at once — and the fold has no way to tell a `nest`
prefix apart from a full path predicate at this point in the merge, so it
concatenates the one the same way it concatenates the other. Concatenation is the
2E behavior; poisoning the path here, the way a doubled verb already is, is the
stated future fix, not the current one.

**Media unions within one batch, exactly `fluent`'s own rule reapplied**: two `or`
branches differing ONLY in the media they declare are one endpoint, not two, folded
before the insert ever sees them (spec §4). **A row whose path could not be read
takes part in NEITHER the union nor the dedup key that follows it** — two such rows
compare equal on every identity column and would collapse into one under a naive
key, but each is its own distinct "this method declares something unreadable" fact,
so each stays its own row (`derive_call_endpoints.sql`'s own contract: SQL's
`NULL = NULL` is unknown, not true, and two unresolved rows are two facts about two
call sites, never one).

**This style is deliberately language-agnostic, and the engine enforces it: no JVM
grammar, no framework name, no Kotlin-specific branch anywhere in its code** — the
two entry shapes above are catalog declarations interpreted by one core. The ENGINE
stays unchanged; the catalog VOCABULARY it reads is additively extensible, not
frozen at these two shapes. That said, some shapes are known to need vocabulary
additions before their catalogs can be written: a literal route path carried at the
entry call rather than folded through a chain, and a receiver-accumulated router
topology (gin's `Group`, which mutates a receiver across calls rather than composing
a return value; *the builder form above was cited here as composing one, "which is
why `build()` can root it" — its mutable statement form roots at each verb and
composes nothing (§4 as ruled), so that is not the difference, and whether `Group`'s
shape reads as the statement form is unmeasured*). *A verb row with no path argument
— axum's `get(handler)` under `.route("/x", get(handler))` — stood in this list until
the catch-all rule and `extends_receiver` landed (A1 Tasks 3–4); it is the arity-1
verb rule now.* Simple
per-call registrations — gin's `r.GET("/x", h)`, Express's `app.get(...)` — need none
of that: they already fit the existing `single_call` style once their languages'
extractors emit the same fact grammar (D00 §5's `source`/`result`/`receiver` links).

### `interface_implementation`

The boundary is declared by implementing a framework interface — Pub/Sub's
`MessageReceiver`, JMS's `MessageListener`. Unlike every style above, one call's own
declaration is not the evidence: two facts are joined instead, a *registration* call
site and, where its receiver is a named instance rather than a lambda, that instance's
own declared `interfaces` ([D00](D00-fact-schema.md) §5a's `implemented_interfaces`
capability).

```yaml
style: interface_implementation
protocol: pubsub
direction: inbound
requires: [call_site, string_constants, implemented_interfaces]
matches:
  interface: com.google.cloud.pubsub.v1.MessageReceiver
  handler_method: receiveMessage
  registration:
    owner: com.google.cloud.pubsub.v1.Subscriber
    method: newBuilder
    channel_arg: 0
    receiver_arg: 1
    channel_via:
      - { owner: com.google.pubsub.v1.ProjectSubscriptionName, method: of, arg: 1 }
```

`registration` is `{owner, method, channel_arg, receiver_arg, channel_via?}` — the one
call site that binds a receiver to a channel. **`channel_arg` reads through the backward
value walk** (spec 2026-09-22 §1b, §2b; this is the first style migrated to it, §3c). It
says what it always said — *this position carries the destination* — and what changed is
only how far the engine can see from there. *This paragraph used to describe a two-rung
capture ladder, each rung capped at one hop: the literal at the declared position, then ONE
`source` link back to a `channel_via`-named call. Both rungs are the walk now.*

A string literal at that position still resolves directly — `Subscriber.newBuilder(String,
MessageReceiver)` is a real overload alongside the `ProjectSubscriptionName` one — and so
does a value that arrived from anywhere the walk can follow: a parameter of the enclosing
method (each caller its own row, §1c), a value a local callee returned, a chain several
calls long. Where the value came from a producing call this module never read, the identity
table (§1f) says which of that producer's arguments IS the value —
`ProjectSubscriptionName.of`'s own `name` argument, which is where `channel_via` used to say
it and where the hoist reads it from today. **Only a `string` literal becomes a `path`**: a
declaration reference arrives as a `symbol` and an assembled address as an `expression`, and
publishing either as a destination would be a wrong address at `resolved` rather than a
missing one. Anything else is `path` NULL, `unresolved` — the registration was made, only
its channel is unread.

**Several paths that agree about this slot are ONE destination.** A registration inside a
helper called from two places is two bindings; if both read the same subscription — or
neither reads any — it is one row, because a destination is what a row is keyed on and an
unresolved wire identity never dedups downstream.

**`receiver_arg` is the argument that names the handler**, read one of two ways depending
on what the compiler resolved it to: a `lambda`-kind argument names its own synthetic body
method ([D00](D00-fact-schema.md) §5a) — the lambda IS the handler, whatever the declared
interface's method is named. An `instance`-kind argument (a `NEW`-produced named class)
names `<type>#<handler_method>` only when that type's own declared `interfaces` include the
declared `interface` — **direct implementers only**: the fact carries a class's own
interface table, never a superclass's, so a subclass of an implementing class is a stated
one-hop limitation, not a gap to close later.

**Either way the receiver only names the method; the `handler` written is the method
*symbol*, joined out of the scanned symbol facts and copied verbatim.** A call argument's
own `symbol` is always the *bare* descriptor — no module coordinates, and for an `instance`
receiver no signature either ([D00](D00-fact-schema.md) §5a) — so a `handler` assembled by
gluing that descriptor to the catalog's `handler_method` would name nothing any fact ever
emitted, and would join to no `symbols` row: a decorative string in a column the graph is
supposed to be able to follow. The engine matches the bare form against the declared method
symbols instead, and writes the one it found.

Anything else — the receiver uncaptured, an `unresolved` kind, a registered instance whose
type does not implement the declared interface, or a receiver whose handler method no
scanned document declares (the implementer lives outside this module) — resolves `handler`
to NULL: the subscription is still consumed, only who handles it is unread, never
fabricated.

**The registration is the evidence.** A class implementing the declared interface but
never handed to a matching registration call site derives nothing at all — implementing an
interface is not, on its own, an endpoint. This is the failure mode this style exists to
prevent: a phantom endpoint conjured from a class's shape alone, with no call anywhere in
the scanned code that ever wires it to a channel.

**This style needed no execute-terminal — and that was wrong; see §1b-i.**
A registration whose framework requires a later ACTIVATION call is not a boundary
until that call is reached, which `registration.started_by` now declares (`OI-64`).
What follows is why the ARGUMENT-passing shape still needs no terminal of its own.
`fluent`'s `terminal`/`terminal_via_argument`
(§2, above) exists because a *built* HTTP request is not yet a *sent* one — a
`Request.Builder` built and logged, never executed, made no call. Binding a receiver to a
subscription has no such gap: the registration call itself IS the intent, in a way a built
request is not, so `interface_implementation` derives directly off the registration site
with no further join to prove the subscription actually ran.

Per registration call site: one row per resolved channel tuple, `direction`/`protocol` the
catalog's own declared fields, `method` always NULL (the style is verbless — a subscription
has no verb), `caller`/`peer` always NULL (the deriving method is a `handler`, never a
`caller`, and a channel is never split into a peer, §2d). **A resolved row's wire identity
includes `handler`**: two registrations of the *same* channel by the *same* handler
collapse to one row (the usual duplicate-registration merge every style keeps), but two
*different* handlers registered on the same channel — two `@KafkaHandler`-shaped consumers
sharing one subscription, say — each keep their own row; dropping `handler` from the key
would silently discard the second registration's own evidence. **`request_shape`/`response_shape`
are always NULL** — `PubsubMessage` is a declared no-shape envelope: the registration names
an identity and, where readable, a handler, never a payload. This is the same
honest-absence precedent a future messaging catalog whose payload is likewise opaque
(`jakarta.jms.Message`) is expected to keep: NULL means "no shape to root", not "unread".
`evidence` is `compiler`; rows enter the same `endpoints` table as every other style,
merging and counting the same way.

### `config_join`

The declaration is not in the code at all. **The code carries a name — a bean's own
method name — and configuration says what the name means** (§2d). A `config_join`
catalog reads exactly one input, the `resolved_config` table [M04](M04-resolver.md)'s
pass 2 produced, and does three jobs with it: `address_from_config` DERIVES endpoint rows
from a key template, `indexed` DERIVES them from a LIST of items under one prefix (below),
and `media_from_config` STAMPS declared media onto rows other
engines already minted. The blocks are optional and independent; a `config_join`
catalog declaring none is a broken file.

```yaml
style: config_join
protocol: kafka           # the default; a resolved binder may say otherwise (§2c)
direction: inbound        # the default; each suffix rule carries its own
requires: [resolved_config, typed_signatures, implemented_interfaces]
matches:
  address_from_config:
    key: "spring.cloud.stream.bindings.{binding}.destination"
    binding:
      from: bean_name
      unselected_binds: sole      # or `all`; `all` is the default
      selected_by: spring.cloud.function.definition
      selection_separator: ";"
      composition_separator: "|"
      suffix:
        - { when: { implements: java.util.function.Consumer }, then: "-in-0",
            direction: inbound, payload_arg: 0 }
        - { when: { implements: java.util.function.Supplier }, then: "-out-0",
            direction: outbound, payload_arg: 0 }
        - { when: { implements: java.util.function.Function }, then: ["-in-0", "-out-0"],
            direction: [inbound, outbound], payload_arg: [0, 1] }
    binder_key: "spring.cloud.stream.bindings.{binding}.binder"
    default_binder_key: spring.cloud.stream.default-binder
    binder_protocols: { kafka: kafka, rabbit: amqp }
```

**`key` is a template carrying exactly one placeholder, `{binding}`**, and a key naming
no binding is refused: it would resolve the same address for every bean. `binder_key`
takes the same check, being as per-binding as `key` is; `default_binder_key` does not,
since naming no binding is exactly what makes it the module-wide fallback.

**`binding.from` is `bean_name` or `annotation_value`** — the two sources implemented, and
anything else is refused rather than read as one of them. The DESTINATION half is identical
for both and is `resolved_config` alone; what differs is where the name being asked about
comes from, and what happens to a name configuration never answers.

#### `binding.from: annotation_value`

The name is the value of a named ARGUMENT on a named annotation — a channel name written on
the method the framework wires to that channel — rather than a declared method's own name.

```yaml
matches:
  address_from_config:
    binding:
      from: annotation_value
      channels:
        - { annotation: org.springframework.integration.annotation.ServiceActivator,
            arg: inputChannel, direction: inbound }
        - { annotation: org.springframework.integration.annotation.ServiceActivator,
            arg: outputChannel, direction: outbound }
```

**`channels` is a non-empty list of `{annotation, arg, direction}`**, one entry per
`(annotation, attribute)` pair the framework spells a name with; `direction` defaults to the
catalog's own and is checked against [D00](D00-fact-schema.md)'s closed set. It is an
attribute SET and not an annotation's attribute list — most attributes of a channel-bearing
annotation are not channels, and one of them is usually a plain `String` too, so reading
whatever is written files a question about a name nobody wrote.

Three rules this source has and `bean_name` does not, each because a channel name is not a
bean:

- **The annotation's target must be a METHOD.** The same annotation is `@Target`-legal on an
  ANNOTATION TYPE, which is how a module composes its own stereotype; nothing subscribes
  there. (`scheduled_work`'s own conjunct, and `derive_endpoints.sql`'s
  `handler-is-a-method` join on the wire side.)
- **The value must be a non-empty STRING**, taken verbatim. An array, a nested annotation or
  a number is not a channel name; an expression still carrying a `${…}` placeholder is asked
  about exactly as written, resolved by nothing on the way in.
- **A name whose destination configuration never answered derives NOTHING** — no row, and no
  ghost row. A bean is a declaration whose address is merely unread; a channel names an
  in-process pipe, and whether it reaches a broker at all is the thing nobody answered, so a
  `path` NULL row would assert a boundary no declaration in the module makes. It is not
  silence either: `gaps` files it (below).

**`key` is therefore OPTIONAL for this source and required for the other.** A framework whose
channels have no standard configuration key declares none: the catalog then asks
configuration nothing, derives nothing, and files every channel it finds as a question.
Requiring a key there would force a template to be invented, which is a convention no
framework states — and D02 places a project's own convention in that repository's catalog,
never in a built-in.

**`gaps`: the `channel_destination` hand-off.** One question per `(channel, handler)` whose
destination configuration did not give, carrying `candidates: [{channel, handler}]` and a
trail naming the reason — no key template was declared, or a key was built and
`resolved_config` holds no value every environment agrees on. It is a `gaps` function rather
than a write inside `run` because what feeds a channel (`channel_bindings`) is known when every
engine has run ([M04](M04-resolver.md)); it rides the same seam
`supertype_derived`/`injected_client`/`annotation_driven` use. Inert for a `bean_name`
catalog — whose unresolved bindings already answer for themselves with a row — and for a
`media_from_config`-only one.

**Two more words on this source**, both optional and both read by `channels` whatever
else the catalog declares (spec 2026-10-24 §3a):

- **`container`** on a `channels` rule names the repeatable CONTAINER of the rule's
  annotation. Two uses of a repeatable annotation on one method reach the class file as
  the container alone (JLS 9.7.5), so a rule naming only the member reads neither; each
  use the container holds is read as a use of the member on the same method, through the
  same `folded_rows` `annotation_driven`'s `mapping.annotations[].container` uses. One
  container beside ONE annotation — a rule whose `annotation` is a list and declares a
  container is refused, since a container folds into a single member.
- **`injected`** is a second rule list, for a channel named on an INJECTION POINT rather
  than on a method: a field carrying the annotation, or a method or constructor parameter
  carrying it (read from its declaration's signature, where a parameter's annotations
  live). Each entry is `{annotation, arg, direction, direction_by_type}`:
  `direction_by_type` maps a direction to the injected TYPES that take it — the field's
  declared type, the parameter's erased one — and `direction` is every other type's. The
  field, or the declaration whose parameter it is, is the channel's handler or caller.

```yaml
      injected:
        - annotation: [org.eclipse.microprofile.reactive.messaging.Channel,
                       io.smallrye.reactive.messaging.annotations.Channel]
          arg: value
          direction: inbound
          direction_by_type:
            outbound: [org.eclipse.microprofile.reactive.messaging.Emitter, …]
```

#### `wiring` — channels a connector carries to a broker

`spring-integration.yml`'s channels are in-process pipes whose destinations no configuration
key states. A SmallRye Reactive Messaging channel is the other case: a CONNECTOR carries it
to a broker, the connector is chosen by configuration or by the classpath, and the
connector's own attribute names the destination (spec 2026-10-24, rulings 1-2). `wiring`,
beside an `annotation_value` binding, states that whole rule as data; a catalog declaring
it may not also declare `key` (one catalog-wide key would answer for every connector), and
`wiring` under `bean_name` is refused.

```yaml
matches:
  address_from_config:
    binding: { from: annotation_value, channels: [...], injected: [...] }
    wiring:
      keys:
        inbound: ["mp.messaging.incoming.{binding}.{attribute}",
                  "quarkus.messaging.incoming.{binding}.{attribute}"]
        outbound: ["mp.messaging.outgoing.{binding}.{attribute}",
                   "quarkus.messaging.outgoing.{binding}.{attribute}"]
      quote: { containing: ".", with: "\"" }
      connector_attribute: connector
      connector_names: ignoring_case          # or `exact`, the default
      booleans:
        true_values: ["TRUE", "1", "YES", "Y", "ON", "JA", "J", "SI", "SIM", "OUI"]
        ignoring_case: true
        trimmed: true
      disabled_when: { attribute: enabled, is: false }
      orphans:
        attach: sole_connector
        unless: { key: quarkus.messaging.auto-connector-attachment, is: false }
      connectors:
        - name: smallrye-kafka                # a READ entry
          by: scripts/probes/cp51_smallrye_connectors.md
          protocol: kafka
          coordinates: [io.quarkus:quarkus-messaging-kafka,
                        io.smallrye.reactive:smallrye-reactive-messaging-kafka]
          destination: { inbound: topic, outbound: topic }
          default: "{binding}"
          unread_when:
            inbound: [{ attribute: topics }, { attribute: pattern, is: true }]
        - name: smallrye-mqtt                 # a COUNTED entry
          by: scripts/probes/cp51_smallrye_connectors.md
          coordinates: [io.quarkus:quarkus-messaging-mqtt,
                        io.smallrye.reactive:smallrye-reactive-messaging-mqtt]
          directions: [inbound, outbound]
```

| Word | Meaning |
|---|---|
| `keys` | Per direction, every SPELLING of a channel attribute's key: templates carrying `{binding}` (the channel name) and `{attribute}`. Every spelling is read; where two give one value it is that value, where they give different values the attribute is unread and the reason names both keys. Every direction a channel rule names must have templates. |
| `quote` | A channel name containing `containing` is wrapped in `with` inside a key, unless it starts with it already. |
| `connector_attribute` | The attribute naming a channel's connector. A channel with it configured is CONNECTOR-MANAGED. |
| `connector_names` | How a configured name matches a connector's: `exact` or `ignoring_case`. |
| `booleans` | How the configuration system converts a boolean: `true_values` (strings — quoted, since YAML reads `ON` as a boolean), compared `ignoring_case`, after the value is `trimmed`. An EMPTY value is no value (the setting's default applies), and every value not in `true_values` is `false` — the converter's own rule, never "anything but `false` is true". Required by any `is` below. |
| `disabled_when` | `{attribute, is}`: a connector-managed channel whose attribute converts to `is` produces no channel at all — no row, and it is not in the orphan sets. |
| `orphans` | Optional. `attach: sole_connector` (the one rule) attaches to every ORPHAN of a direction the one connector of that direction in the module's dependency set; `unless: {key, is}` switches it off where that key, configured alike in every environment, converts to `is`. Absent, only configured channels are wired. |
| `connectors` | The connector table, every entry carrying `name`, `by` (the probe record that read it) and the `coordinates` that put it in the dependency set, in one of two shapes. A READ entry adds `protocol` (D00's closed set), `destination` — the attribute naming its destination per direction it serves — `default`, a template (`{binding}` = the channel name) for an unconfigured destination, and optional `unread_when` per direction: `{attribute, is?}` rules under which the destination is unread (configured at all, or converting to `is`). A COUNTED entry adds only `directions`: a connector the framework counts and this catalog reads no wire for. Names are distinct under `connector_names`. |

**The rule `_wired` applies**, which is Quarkus's `WiringProcessor` (CP-50) read as data:

1. A connector-managed channel is wired to its configured connector whatever the dependency
   set holds — a configured connector wins over attachment and is never an orphan. A name
   the table does not know, a COUNTED connector, a connector with no side for the channel's
   direction, an empty value, or a connector attribute the spellings or the environments
   disagree on: no row, a `binder_protocol` question.
2. An unmanaged channel whose NAME the other direction also carries is an in-memory pipe and
   gives nothing.
3. Every other unmanaged channel is an ORPHAN: under `orphans`, it takes the one connector
   in the dependency set serving its direction; two or more is no row and a
   `binder_protocol` question carrying each; none is no row and a `binder_protocol`
   question with `binder` NULL saying no connector in the table is in the dependency set.
   EVERY entry in the dependency set counts, a counted one included — the framework counts
   every connector it finds, not the ones a catalog can read — so Kafka beside MQTT is two,
   and a sole COUNTED connector is attached and is a question naming it. "None" is never
   silence because the engine can only see zero TABLED connectors, not zero connectors: a
   connector whose coordinates no entry lists is still the sole one the framework attaches.
   The converse is a boundary coordinates cannot cross: an UNTABLED connector beside a
   tabled one makes the tabled one look sole, so it is attached here where the framework
   attaches neither.
4. A wired channel's row takes its connector's `protocol`, never the catalog's own
   `protocol:` line — which a row-minting catalog must declare and nothing in this mode
   reads. Its `path` is the destination attribute's agreed value, or `default` where the
   attribute is configured under no spelling. An `unread_when` rule holding, a disagreement,
   or an EMPTY configured value leaves the row with `path` NULL, `unresolved`, and a
   `channel_destination` question.

**Unlike the key-template mode, a wired channel whose address is unread still derives a
row**: the connector is the declaration that the channel reaches a broker, so the boundary
exists and only its address is unread — `bean_name`'s rule, not the channel index's. No
`read_by` edge is written; that edge lets a feeder's engine join an in-process channel to
its handler, and a wired channel's feeder is the connector this pass already read.

**Questions carry `reason` in their candidates**, because the candidate is what the rendered
document prints: a `binder_protocol` candidate is `{binding, binder, reason}` (`binder`
NULL where no single name was read), a `channel_destination` one `{channel, handler,
reason}`. Filed only where the module's build passes the dependency gate, as
`bean_name`'s are.

#### `binding.from: bean_name`

**A candidate is a declared method whose RETURN type matches a suffix rule**, tried two
ways in that order: equality against the declared interface's own descriptor, then the
`implemented_interfaces` join for a scanned type that declares it. The equality half is
what a library's functional interface reaches — an interface the module does not itself
compile has no symbol fact and can never appear in any class's interface table — and the
join half is for a module's own named implementation. Suffix rules are tried in declared
order; two methods sharing a bean name keep the first in symbol order (NFR-1).

**`then`, `direction` and `payload_arg` are read in parallel.** A scalar `then` is one
row; a LIST is the both-halves-at-once case (§2d), where one bean derives two rows
through the same key template. `direction` and `payload_arg` may each be a scalar
(applying to every suffix) or a list of the same length (one per suffix) — which is what
makes that case expressible as data, since each half of a two-argument functional type
carries a different payload position and a different direction, and neither is derivable
from the suffix string without the engine learning a framework's naming convention. A
rule stating no `direction` takes the catalog's own; `payload_arg` defaults to 0.

**Row shape.** Verbless (`method` always NULL), `evidence: compiler`, `peer` always NULL
(a destination is never split into a peer, §2d). **`handler` versus `caller` follows
[D01](D01-graph-schema.md) §3's direction rule, not the style**: an inbound binding's
bean method is the row's `handler`; an outbound one's is its `caller`, `handler` NULL.
`request_shape` roots from the functional type's own type ARGUMENT at the declared
position — the interface itself is machinery and never reaches a shape column — and is
`request_shape` on both directions, the reply-row precedent ([D01](D01-graph-schema.md)
§3): an outbound row's payload is what it sends, and `response_shape` is reserved for a
response the row actually receives, which a binding has none of.
**`handler_signature` is always NULL**, exactly as it is on every other pass-computed
row (`single_call`, `fluent`, a `reply` row): the payload is decided here, and the
owner-keyed contract update is guarded on that column precisely so a row that answered
for itself is not answered again from a signature whose return type is the functional
interface.

**Protocol is resolved per match (§2c)**, most specific first: the binding's own
`binder_key`, then `default_binder_key`, each looked up in `binder_protocols`. A
configured name absent from that map leaves the row on the catalog's own declared
protocol — an unmapped name is a gap to grow the catalog from, never a guessed protocol.
`binder_protocols`' values are checked against [D00](D00-fact-schema.md)'s closed set,
like every other protocol a catalog writes.

**Six honesty rules, none of them silence:**

- **A missing key still derives a row.** The bean exists and the binding was declared;
  only the address is unread. `path` NULL, `resolution: unresolved`, handler named
  (§2d: "an unresolved address is not an absent endpoint").
- **An entry naming no single readable bean derives ONE row naming nobody.** `path`
  NULL, `handler` AND `caller` NULL, the catalog's own declared direction — no functional
  shape was read to say otherwise. Two entries land here: a **composed** one, which is not
  decomposed because picking one of the halves would be an invention, and a **ghost** one,
  a name the selection states that no candidate answers to (a bean renamed, deleted, or of
  a shape this catalog's interfaces do not describe). The ghost case must derive a row and
  not silence: its most common real cause is configuration still selecting a bean the code
  has since renamed, and silence makes that indistinguishable from a module that never
  selected it. These are the only endpoint rows in the schema that name no symbol at all.
  They share `(protocol, direction, NULL, NULL)` with each other and with a missing-key
  row, and each stays its own row: a NULL path never dedups, in the pass or in SQL.
- **A destination is written verbatim.** This engine never interprets what it reads: a
  resolved value still carrying a placeholder expression keeps that expression as its
  `path`, and the row still resolves, because the address WAS found. Rows keep
  expressions; `resolved_config` keeps values; the per-environment answer is the
  `resolved_peers` join's (§2d, job 3), never a rewritten row.
- **Agreement across environments is required for every single-valued answer — an
  ADDRESS as much as a stamp.** A destination key resolving to two different values in two
  environments derives the row with `path` NULL and `resolution: unresolved`, exactly as a
  missing key does: `path` is one column, an endpoint row is environment-neutral by design,
  and folding two real answers into one would invent a third that neither environment gave.
  Both values stay in `resolved_config`, which is where a per-environment question is
  answered.
- **A stamp lands only on agreement.** Every environment must resolve the same class, and
  the class must be in `values`; an environment that resolves a different one, one that
  never resolved the key, and a class the catalog does not know all stamp nothing. A stamp
  never overwrites a non-NULL column. The unstamped column is not a claim that nothing was
  declared — the class name is in `resolved_config` either way.
- **An explicitly EMPTY selection selects nothing.** "Nobody said anything" and "somebody
  said: nothing" are opposite statements. A `selected_by` key absent from configuration —
  or declared but resolvable in no environment — falls to `unselected_binds` below; a key
  that RESOLVED, to an empty value or to separators alone, is a select-nothing statement
  and derives no row. Collapsing the two would bind every bean in the module against a
  configuration that said the opposite: the one place this style could fabricate a
  boundary rather than degrade.
- **`unselected_binds` says what binds when the selection key names nobody**, and it is a
  CARDINALITY rule (F2 §3.4). Two values: `all` (the default — every candidate binds) and
  `sole` (one candidate binds where there is exactly one; two or more bind **nothing**).

  This exists because a framework may refuse to choose. Measured
  (`scripts/probes/w13_stream_binding.md`): Spring Cloud Function's
  `normalizeFunctionDefinition` opens its guard with `eligibleFunction.size() == 1`, so
  with two eligible functions and no definition configured the definition stays empty and
  nothing binds. `spring-cloud-stream.yml` said the opposite in prose — "absent, every
  candidate binds, **the framework's own default**" — and derived one endpoint per bean
  for an application that serves neither. A sentence naming the framework as its
  authority, saying what the framework does not do; nothing had compared it to the code.

  **Two or more under `sole` files one `unselected_binding` question per candidate.** It
  filed none at first, on the reasoning that the framework binds nothing so "no row" is
  the complete answer — which needed the count taken by the engine to EQUAL the count the
  framework takes. It does not: the framework counts registered BEANS, and
  `config_join.bindings._candidates` counts every declared method returning one of the declared
  interfaces, with no `@Bean` conjunct. A suppression here is therefore not evidence that
  the framework suppressed, and suppressing silently lost a real single-bean binding
  (OI-60).
- **A configured binder name absent from `binder_protocols` derives NO ROW and files a
  `binder_protocol` question** (F2 §3.4). It used to take the catalog's own declared
  `protocol:`, described in place as "a gap to grow this map from, never a guessed
  protocol" — the parenthetical was false, and a test pinned the fallback under a name
  that stated it (`..._falls_back_to_its_protocol`).

  **This is the one defect in the analysis that leaves the bundle.** `protocol` is
  identity and DR-5 gates linking on protocol equality, so a row published on a protocol
  nobody read links into another consumer's graph against endpoints this module never
  speaks to, and fails to link to the ones it does. Measured before the fix: a module
  bound to `rocketmq` derived a row on `kafka`, complete, confident, with no question
  anywhere. NO configured name at all is a different answer and still takes the catalog's
  declared protocol — nothing was configured, so the catalog's own declaration is the only
  statement there is (§2c), which is a declaration rather than a fallback.

The SELECTION key is the one place environments are unioned rather than required to
agree, because it decides which rows EXIST rather than what a single-valued column holds:
entries are taken in environment order, so a bean selected in production binds in
production. An endpoint row says a boundary exists, never which profile it exists under.

#### `indexed` — items under a list prefix, each with fields

The third address form (spec 2026-09-21 §7b; `spring-cloud-gateway-properties.yml`,
`gateway-properties-routes`). A framework whose declarations are a LIST in configuration —
Spring Cloud Gateway's routes, `spring.cloud.gateway.server.webflux.routes[N]` — has no bean
name and no annotation to ask configuration about; the item itself is the declaration, and
its fields are the address. The config layer already flattens a list to `key[N].field`;
this block reads exactly those keys.

```yaml
matches:
  indexed:
    prefix: spring.cloud.gateway.server.webflux.routes      # measured: GatewayProperties.PREFIX, CP-29 row 1
    item:
      predicates: { field: predicates, grammar: shortcut, positional: _genkey_ }
      path:   { name: Path,   args: [patterns, matchTrailingSlash], gather: list_tail_flag }
      method: { name: Method, args: [methods], gather: list }
      requirements:
        Header: { kind: header, args: [header, regexp] }
        Query:  { kind: query,  args: [param, regexp, predicate] }
        Cookie: { kind: cookie, args: [name, regexp] }
      pass_through: [Host, After, Before, Between, RemoteAddr, Weight, XForwardedRemoteAddr, CloudFoundryRouteService, ReadBody]
      peer: { field: uri, direction: outbound }
```

**`prefix` and `item` are required**; `item.predicates` is `{field, grammar, positional}` with
`shortcut` the one grammar this engine reads — `Name=a,b`, the name before the FIRST `=`,
the rest tokenised on `,`, each token bound positionally (`PredicateDefinition(String)`,
CP-29 row 3) — and `positional` the key prefix the map form (`predicates[M].name` +
`predicates[M].args.<field>`) may also spell for a positional argument. `path`, `method` and
each `requirements` entry are `{name | kind, args: [<field>, …], gather?}`: `args` is the
FIELD ORDER positional arguments bind into (the factory's `shortcutFieldOrder`), and `gather`
is one of `list` (every argument into field 0 — `Method=GET,POST`) or `list_tail_flag`
(every argument into field 0 except a trailing `true`/`false`, which is field 1 — `Path`'s
`matchTrailingSlash`; needs two fields), absent meaning positional N is field N. A
requirement's `kind` is one of the stash readers' four; `peer` is `{field, direction?}` with
the direction checked against D00's set and defaulting to the catalog's; `pass_through` is a
list of names that narrow WHO is served and nothing about the address. Anything else is
refused by file.

**Per item.** `Path` → one inbound row per pattern; no `Path` → `/**` (the DSL sibling's
rule). `Method` → one row per verb, published exactly as written (`Method=get` matches
nothing in the framework — `MethodRoutePredicateFactory` compares by identity, CP-29 row 9 —
so no spelling is changed); no `Method` → `method` NULL, resolved (the DSL catalog's
rendering; no fan-out). `Header`/`Query`/`Cookie` → request requirements written to the
combinator's `route_requirements` stash against every inbound row of the item — `caller` and
`handler` NULL, `required`, the regexp as written as the value (§2k) — and joined by the
requirements pass. A pass-through contributes nothing. `peer` → one outbound row per item
with the field's value VERBATIM as `path` and `peer` NULL (what the DSL sibling publishes);
no such field → no target row. An unknown predicate name, or a shortcut with no `=` → the
item's rows `unresolved` with whatever address they read. `id`, `order`, `metadata`,
`enabled` and `filters[M]` are not read — `filters` rewrite the UPSTREAM path at runtime and
the served path is the predicate's, a stated boundary (`OI-111`).

**Gathering reads every argument, keyed or not.** The two gathering normalisers read
`args.values()` and test no key (`ShortcutType.normalize`, CP-29 row 7): in the map form
EVERY argument of a gathering predicate is collected whatever it is keyed —
`args.pattern: /x/**` is one pattern, `args.patterns: [/a/**, /b/**]` two — positional
`<positional>K` by K, then the remaining keys in flattened order. **A scalar is ONE value,
never split on `,`**: `methods: PUT,PATCH` binds a verb the framework never matches, so
`method` reads NULL and the inbound row `unresolved` (a phantom verb is the one thing not to
publish); `patterns: /a/**,/b/**` is one verbatim pattern the framework parses and is
published as written. **The tail flag is found BY VALUE**, not as the last value —
`resolved_config` carries no declaration order (`OI-113`): the one `true`/`false` literal
among `Path`'s gathered values is the flag wherever it sits; two such literals, one under a
gather with no flag (`Method=true`), or a gather left EMPTY once the flag is removed
(`Path=true`) is unread — the inbound rows `unresolved`, `path` NULL where no pattern was
read, the target row untouched.

**Environments, three ways, per key.** Every key of an item is settled across the
environments `resolved_config` holds: one agreed value → the value; two or more distinct
values → the ITEM is diverged — no rows, and one `environment_divergence` question filed
from `gaps` (key `…routes[N]`, candidates `{key, values}` per diverging key: a route that
differs between environments is one question, not a row); a key resolved in NO environment
→ that field is unread, the item's other rows are minted — `uri` unread → a `path` NULL
`unresolved` target row, a predicate unread → the inbound rows `unresolved`. Two items
collapsing to one address keep the INTERSECTION of their requirements (spec 2026-09-19
§4d's rule, restated here rather than imported from the combinator), and any unresolved
alternative makes the kept row `unresolved`; a row whose `path` is NULL carries no
requirements, because the stash joins on `path`. **Row shape**: `evidence: compiler`,
`caller`/`handler` NULL on every row, `peer` NULL; the item's inbound rows and its target
row share the catalog's `protocol`, because a catalog carries one `style` and this block
carries `direction` per rule (spec §0b A6). A `config_join` catalog declaring `indexed`
derives rows (`derives_rows`) and is ordered with the deriving catalogs.

**Ordering: `config_join` runs LAST**, after every call-site and annotation style,
whatever its own declared direction (§3) — it was the first style to need that, and
`schema_operations` later joined it. A style
that enriches rows other engines minted cannot run before those rows exist. The
consequence is real and not an accident: its rows are also the last to face §5's
insert-if-absent guard, so a wire identity another catalog already recorded stays that
catalog's row. **Within the style, every catalog declaring `address_from_config` runs
before every catalog that only stamps**, for the same reason one level down — filename
order must not decide whether a stamp arrives before the rows it was meant to enrich.
Direction and filename remain the tiebreaks after that rank. **One catalog shape runs
FIRST in the whole loop instead** (spec 2026-09-21 §3b): a `config_join` file whose whole
effect on the loop is the `read_by` end of the channel edge — an annotation-valued binding,
no `key` (so it mints no row), no media block (so it stamps nothing) — has nothing to
order after the observing engines and one thing to order before them: the channel names
the bean fold's name rung reads, in the same loop (`writes_only_the_channel_edge`, read by
the style's `ENGINE` as `CHANNEL_NAMES`). `spring-integration.yml` is exactly this shape. A channels catalog
that ALSO declares a `key` or a `wiring` keeps the style's last turn — its rows must — and its
names reach no engine that ran before it. `smallrye-reactive-messaging.yml` is the shipped
instance, and it costs nothing: a wired channel writes no `read_by` edge, so no engine reads
its names.

**Every join this style makes is RECORDED with its full trail, and verified later.** The
trail is `resolved_config` (the key, its value, the file that won it, per environment)
plus the row's own `catalog_id` — enough for a reader, or a later pass, to reconstruct
exactly which key produced which address. §2d's second authority layer — an LLM
**verifying** a doubtful join, a human curation settling what it disputes — is deferred
to a later phase: the seat is deferred, never the evidence, and nothing here is ever the
sole source of an address an LLM invented.

### `schema_operations`

The ninth style, and the first whose evidence is neither a call site, an annotation nor a
configuration key: **a schema file states the operations outright**. A schema-first
service — a hand-built runtime wiring, no mapping annotation anywhere — derives nothing
at all without it, and the schema is the contract that service publishes.

```yaml
style: schema_operations
protocol: graphql
direction: inbound
detect: { coordinates: [] }     # the evidence is a file in the repository, not a dependency
requires: []                    # nothing scanner-produced is read
matches:
  schema_operations:
    schema_format: graphql      # which declared shapes this catalog speaks for
    operations: { query: query, mutation: mutation, subscription: subscription }
```

**What it reads is the module's `declared_shape` universe** — the facts the one
descriptor interpreter emits — and one field of one of those facts answers the whole root
question: `DeclaredShapeFact.role` ([D00](D00-fact-schema.md) §5) names the operation root
a type serves. **So this style parses no schema and re-derives no root name.** Which type
is the query root is a fact because a schema can *rename* its roots (`schema { query:
MyQuery }`), and no pass outside that one interpreter may learn a schema format. That is
also why there is no `root_types` table here: it would be a catalog guessing at something
already read. `schema_format` is the gate that makes the catalog's declared `protocol`
true of the rows — `role` is neutral across formats, and a root declared by some other
schema language is some other protocol's operation. A role the `operations` map does not
name derives nothing, the same "an unmapped value is a gap, never a column value to
invent" answer `config_join` gives an unknown binder.

**What it derives** is one row per field of a root type, at [D01](D01-graph-schema.md)
§3's root-operation identity — `method` from the `operations` map, `path` the field's own
`wire_name`. `resolution` is `resolved` (the schema states the operation outright, and
nothing about the address was left unread); `evidence` is the DECLARING SHAPE's own tier,
carried rather than restated, so a repository schema is `declared` and one the build
embedded would be `compiler`; `handler` and `caller` are both NULL, because a schema names
no code and the wiring that would is explicitly not read (a COVERAGE boundary).
`request_shape` is NULL for the same kind of reason — a root field's ARGUMENTS are what
the operation takes, and the interpreter deliberately does not project them.

**A `role` of `operation` derives PER SHAPE instead, and the engine says so** (Phase 2I).
Where `query`/`mutation`/`subscription` name a root type whose FIELDS are the operations,
`operation` names a shape that IS one — a WSDL input element is the whole request payload,
not a type some field returns — so iterating its fields would mint an endpoint per element
of a request body. One row comes from the shape itself: `path` is the shape's own schema
name (the QName), `method` is NULL because SOAP is verbless, and `request_shape` is **not**
NULL here but a self-reference to that same shape, because the wrapper element is what
goes on the wire. `response_shape` stays NULL and takes no stamp at all: the interpreter
marks input elements only, so no fact links an operation to what its output message names,
and an output join would be invented rather than read. `handler`, `caller`, `evidence` and
`resolution` read exactly as above. This is the one place the engine matches a role name
rather than reading it off catalog data; the catalog must still NAME the role to be read at
all, but the value it maps the role to is never consulted, since a WSDL input element names
no operation KIND for a `method` column to spell.

```yaml
# wsdl-schema.yml — framework-neutral, one file for one style, and its own
# because a contract belongs to no framework.
style: schema_operations
protocol: soap
matches:
  schema_operations:
    schema_format: wsdl
    operations: { operation: operation }   # a GATE; the value is never read
```

**Agreement with the annotation catalogs rides two existing mechanics, not a new rule.**
The style runs in the §3 runs-last group, so its rows meet the same insert-if-absent guard
every call-site style meets, LAST — an operation an annotation already derived keeps
THAT row, with the handler symbol only the annotation knows. A second statement then
stamps `response_shape` onto every matching identity that still has none, which reaches
the style's own rows and any annotation twin alike. **That stamp is deliberately transient
on an annotated row**: the shape pass runs after every engine and re-answers both payload
columns for any row still carrying a `handler_signature`, so an annotated operation ends
up publishing the types its own handler really serializes and the schema's declared type
is what a row with nothing else to say keeps. That is the no-class↔type-join rule arriving
by ordering rather than by a second guard. The declared response is a SCHEMA-NAME reference
within the declared universe; no join to a bytecode-derived class is attempted anywhere on
this path.

### `supertype_derived`

The tenth style, and the first that derives from a SUPERCLASS rather than a call site, an
annotation, a configuration key or a declared interface (Phase 2O Task 5). gRPC's own
generated server base (`<Service>Grpc.<Service>ImplBase`) is reached by `extends`, and a
Spring/net.devh gRPC service registers by bean scanning — there is no registration call
site for `interface_implementation` (above) to gate on, and no `implements` edge either.
The evidence is structural and pattern-free instead: protoc compiles the generated classes
INTO the module's own output, so both the extends edge
([D00](D00-fact-schema.md) §4's `relationship_kind: extends`, capability 9.13's
`superclass`) and the identity-building call sites the generated class makes are already in
the workspace's own facts.

```yaml
style: supertype_derived
protocol: grpc
direction: inbound
requires: [call_site, string_constants, superclass]
matches:
  supertype_marker:
    service_name_call: { owner: io.grpc.ServiceDescriptor, method: newBuilder }
    method_name_call: { owner: io.grpc.MethodDescriptor, method: generateFullMethodName }
  members: overridden_public_methods
```

**Where the identity comes from is a call-site argument, never a field value** (ruling R11,
superseding an earlier draft's `identity_marker: {constant: SERVICE_NAME}`):
[D00](D00-fact-schema.md) §5's `constant` fact kind has no producer in this codebase, so a
compile-time constant's VALUE cannot be read off the field that declares it. It is still
recoverable from bytecode alone, because the compiler inlines such a constant at every use
site (JLS 13.1/13.4.9): the service identity is `service_name_call`'s own FIRST argument,
read on the class whose facts make that call; the wire method name is `method_name_call`'s
own SECOND argument, one per RPC method the generated class builds a descriptor for. Both
markers are `{owner, method}`, never a combined `Owner.Fqn#method` string — every catalog
value is refused if it carries a `#`, reserved for the SCIP symbol grammar the fact stream
itself uses.

**The match has TWO conjuncts, and the marker call's PRESENCE is the first of them.** A
class matches only where its extends target is itself in the module's facts **and** that
target's own outer class MAKES one of the marker calls. Presence, not readability: whether
the call's arguments can be read is a separate question, answered after the match, and it
decides only resolved-versus-unresolved. Without the first conjunct the match reduces to
"extends a module-local class and publicly overrides one of its methods", which every
abstract-base/template-method pair in an ordinary repository satisfies — and each would then
mint an inbound boundary plus a ledger question on no protocol evidence at all. That is not
unresolved-is-an-answer; it is its converse failing: **no evidence means NO ROW, never an
unresolved one** (fix round 2, C-1).

**`members: overridden_public_methods`** is this style's one vocabulary word: a method the
implementing class declares under the SAME NAME as one the supertype INHERITS OR DECLARES,
PUBLIC on the implementer's own copy. "Inherits" is structural: the supertype's own methods
plus those of every type above it, its superclasses and the interfaces it implements,
transitively and default methods included, as far as this workspace's facts reach. It has to be,
because protoc-gen-grpc-java puts every handler as a default method on the nested
`<Service>Grpc$AsyncService` interface, and `<Service>ImplBase` implements it while declaring
only its constructor and `bindService`. Read on the base class alone, no real generated service
ever matched. The visibility is checked on the implementer's copy (an override may only
widen visibility, never narrow it, so the supertype's own copy need not be checked). "The registration is the evidence"
restated one level over: a class merely extending the generated base, overriding none of
its methods, derives nothing at all.

**One row per `(wire method, overridden method)` pair the marker calls and the overrides
agree on.** The wire method name in the row's own `path` always carries the literal
call-site string verbatim — **never derived by casing the compiled override's own method
name**, which is not invertible (a `mixedLower`-shaped transform can collapse more than one
proto spelling onto one compiled identifier). The one casing operation this style performs
runs the OTHER way: decapitalizing the wire name it already read, to find the matching
override name among what bytecode itself declared.

**That lookup is not injective either, and both of its failures REFUSE rather than guess**
(fix round 2, I-1). Where two wire names decapitalize onto ONE override — `GetOrder` and
`getOrder` are two distinct RPCs and both compile to one `getOrder` — **both** are refused:
deriving a row for each would carry the same handler symbol twice, and at least one of those
attributions is false. The class derives its unresolved fallback row and a `service_identity`
question naming the collision. Where an override no wire name reaches at all is found beside
siblings that DID correlate (`mixedLower` can move a proto name further than decapitalization
inverts), the correlating siblings still derive and the uncorrelated override is filed as a
`service_identity` question — a visible gap, never a silent drop.

**Where the constants cannot be read at all — CP-8(b)/(d) falsifying, not the supertype
being absent — the row still derives** ([D02](D02-catalog-schema.md) §2's unresolved-is-an-
answer): `path` the supertype's own bare descriptor verbatim, `resolution: unresolved`,
`handler` NULL, plus one `service_identity` open question naming the implementer class and
the reason. A supertype whose own facts never reached this workspace at all (a published
`*-grpc-stubs` jar, consumed without the library opt-in) derives NOTHING — not even the
unresolved fallback, which is reserved for a LOCALLY SEEN supertype.

`direction`/`protocol` are the catalog's own; `method` is always NULL (gRPC is verbless,
like every non-HTTP protocol); `caller`/`peer` are always NULL (the deriving method is a
`handler`); `request_shape`/`response_shape` are written NULL — this style contributes the
handler symbol only.

**They do not STAY NULL where a descriptor also covers the identity, and that took a fix**
(round 2, C-2). This style is not in §3's runs-last group, so its row is inserted first, and
`schema_operations`'s own insert at the identical `(protocol, direction, method, path)` is
then a no-op under the insert-if-absent guard. Its STAMPS are not: running last is exactly
what lets it fill `request_shape` and `response_shape` — and, riding the latter's `shape_id`,
the `unary | server-streaming | client-streaming | bidi` streaming word — onto the row that
survived, each stamp guarding its own column on `IS NULL` so a first writer is never
overwritten. The merged row therefore carries BOTH halves: this style's handler symbol and
the descriptor's own contracts. Before the fix it carried strictly less than the descriptor
row alone would have, which inverted the whole redundancy the two halves exist for.

**Three optional keys serve a generated wrapper around the generated service class**
(spec 2026-10-25 §3a, §3b; probe CP-53). The wrapper's own outer class makes no marker call,
so without them the gate above refuses it. A catalog declaring none of them matches exactly as
described above; `grpc-java.yml` declares none of these three, and `grpc-quarkus.yml` declares all three:

```yaml
matches:
  # … supertype_marker and members as above …
  service_supertype: io.grpc.BindableService
  served_by_annotation: io.quarkus.grpc.GrpcService
  delegating_bean: { implements: io.quarkus.grpc.MutinyBean, delegate_field: delegate }
```

| key | shape | what it changes |
|---|---|---|
| `service_supertype` | one dotted type | A supertype whose outer class is unmarked still matches when it implements this type (directly or through its supertypes) **and** its nest's code reaches exactly one marked outer class (`shapes/identity_calls.py`'s `delegated_outers`). The identity and wire names are that marked class's. Two marked classes reached is no match, no row and no question. |
| `served_by_annotation` | one dotted annotation type | Every implementer, in every form, must declare this annotation on the class itself; an inherited one does not count (the framework reads the declared annotation, CP-53 row 9). |
| `delegating_bean` | `{implements, delegate_field}`, both strings | For each module class B that directly implements `implements`, the declared type I of B's field named `delegate_field`. The module class implementing I (and carrying `served_by_annotation`) is the handler, under the identity and wire names of B's superclass; its candidate methods are the ones I declares, correlated as `members` correlates them. B's superclass must have no subclass but B, and no module class may extend a class nested in the marked class that superclass delegates to (CP-53 row 10, read structurally); otherwise the bean is skipped and the extends form applies. Two or more such implementors: no handler row (the unresolved fallback row at B's superclass), and one `service_identity` question naming all of them, because the framework takes the first in an order the bytecode does not fix. B itself is never a handler: it carries no `served_by_annotation`. |

Each is shape-checked when present; a malformed value refuses the catalog.

**Two more keys name the CLIENT side, and this style's engine does not read them**
(spec 2026-10-25 §3d). `resolve/passes/rpc_hops.py` does: a call from a generated client stub to an
RPC the module serves lands on its handler (D01 §3, `hops`). They sit in this style's
`matches` because the pass reads the same `supertype_marker` to find the wire method a stub
calls. `grpc-java.yml` declares both:

```yaml
matches:
  # … supertype_marker and members as above …
  client_stub_supertype: io.grpc.stub.AbstractStub
  client_call_owner: io.grpc.stub.ClientCalls
```

| key | shape | what it changes |
|---|---|---|
| `client_stub_supertype` | one dotted type | A class whose `type_hierarchy` ancestry reaches this type, through library rows too, is a client stub; its methods are the callers a hop is written for. |
| `client_call_owner` | one dotted type | The type whose static methods send a stub's call (`ClientCalls#blockingUnaryCall`, `#asyncUnaryCall`); a stub method's first call into it is the hop's `ordinal`. |

Both are required together, each one string, beside a `supertype_marker`; a malformed pair
refuses the catalog as the keys above do (`rules/client_keys.py::client_keys_of`, which the
pass also calls, since it reads a catalog the engine may have skipped). More than one
declared catalog carrying them refuses the resolve, naming every file: two could name two
different stubs, and the pass does not choose.

### `injected_client`

A second, separate style from `supertype_derived` — injection is a different SHAPE of
evidence (a field, or a method or constructor parameter, the module declares and a framework
populates, never a class the module itself extends), and the rule that a style is a shape of evidence, not a framework, forbids
fusing the two into one engine, even though both read the same kind of identity-building
call site.

```yaml
style: injected_client
protocol: grpc
direction: outbound
requires: [call_site, string_constants, annotation_args, typed_signatures]
matches:
  field_annotation: net.devh.boot.grpc.client.inject.GrpcClient
  identity_marker:
    service_name_call: { owner: io.grpc.ServiceDescriptor, method: newBuilder }
```

**An injection point is a field or a parameter, one rule.** `field_annotation` is joined to the
type its own injection point declares: a field's, or the annotated parameter's of a method or
constructor, read off the method's `signature.parameters[].annotations` (D00 §5a). Both go through
the same fence and identity read, and a field and a parameter of one stub type are one row.

**One row per injected stub, at the SERVICE level.** `method` stays NULL and `path` is
`<protoPackage>.<Service>` — the stub type's own outer class marker call, read exactly as
`supertype_derived` reads it (R11: a call-site argument, never a field value), or the stub
type's own bare descriptor verbatim where that call cannot be read. The injection declares
that the module TALKS TO the service; it does not declare which methods, and deriving one
row per service method would fabricate a boundary nothing here observes — per-method
outbound rows wait on a later phase's call graph, which can read the stub's own calls. An
unreadable identity derives the same unresolved-fallback-plus-gap pair
`supertype_derived` derives.

**The fence: an outbound row derives only for a service this module does NOT itself
implement.** Stated by SYMBOL NAME rather than by identity, because the fence must still
fire when the injected stub's own identity is unreadable (a module implementing a service
against PUBLISHED stubs has no local `SERVICE_NAME` to read either): does any of this
module's own classes carry an `extends` edge whose OUTER class matches the injected stub
type's own outer class? The extends RELATIONSHIP is a fact of the module's own class even
when its target lives in an unscanned jar — what the jar withholds is the identity, not the
edge — so this test survives the published-stubs-jar case an identity-based fence could not.
An edge whose subclass is nested in that SAME outer class fences nothing: it is the generated
class's own structure, not the module implementing it. protoc emits two in every
full-protobuf `<Service>Grpc` (`<Service>FileDescriptorSupplier` and
`<Service>MethodDescriptorSupplier` extend `<Service>BaseDescriptorSupplier`). Counted, they
fenced every stub a module compiles itself, and its client rows vanished with no question.

**A wrapper's identity is the identity it delegates to** (spec 2026-10-25 §3a). Where the
injected type's outer class makes no marker call, the identity is that of the one marked outer
class its nest's code reaches (`shapes/identity_calls.py`'s `delegated_outers`); two reached is
no identity, so the unresolved row and its question. Quarkus's Mutiny stub is one: its
constructor builds grpc-java's own stub on `<Service>Grpc`.

**Two optional keys serve a framework that generates a client class around the stubs**
(spec 2026-10-25 §3b; probe CP-53). A catalog declaring neither reads exactly as described
above; `grpc-net-devh.yml` declares neither, and `grpc-quarkus-client.yml` declares both:

```yaml
matches:
  # … field_annotation and identity_marker as above …
  interface_client: { implements: io.quarkus.grpc.MutinyClient }
  served_by_annotation: io.quarkus.grpc.GrpcService
```

| key | shape | what it changes |
|---|---|---|
| `interface_client` | `{implements}`, a dotted type | Every module class that directly implements `implements` is keyed by the FIRST other interface it declares, and by no later one (the framework reads no further, CP-53 row 3). An injected type that is such a key, with exactly one class under it, is read as that class, so the row takes that class's identity. Two or more classes under one key: the injected type is read as itself, which gives the unresolved row and its `service_identity` question, because the framework's map keeps one of them in an order the facts do not state. |
| `served_by_annotation` | one dotted annotation type | An `extends` edge fences only when its subclass, or a module class below it through `superclasses`, declares this annotation on the class itself (CP-52 row 7, CP-53 row 9). An unannotated abstract base between the generated base and the annotated class is not a bean, so the class below it is served through its edge. A generated bean extending a generated base carries none and has nothing below it, so it fences nothing. |

Each is shape-checked when present; a malformed value refuses the catalog.

`direction` is always the catalog's own `outbound`; `handler`/`caller`/`peer` are all
NULL — the injection names no calling method of its own (a field declaration, not a call
site) and no handler. This is gRPC's SECOND identity form on [D01](D01-graph-schema.md)
§3's own table (`<protoPackage>.<Service>`, no method) — it links to nothing until a later
phase makes it per-method, the same honest-coarseness precedent SOAP's own two forms set.

### `derived_resource`

The twelfth style, and the first whose rows nobody DECLARED (Phase 2O Task 6). Spring Data
REST exposes a CRUD HTTP API from a repository INTERFACE — no controller, no mapping
annotation, no string in the module that is a URL. Not `annotation_driven` with `members:`:
that style reads a path and a verb OFF each member, while here the route table is fixed BY
FRAMEWORK RULE per repository — six verb/route combinations whose existence depends on
which CRUD contract is extended — plus one search route per query method.

```yaml
style: derived_resource
protocol: http
direction: inbound
detect:
  coordinates: ["org.springframework.boot:spring-boot-starter-data-rest", …]
requires: [annotation_args, implemented_interfaces, generic_interfaces]
default_produces: ["application/hal+json"]
matches:
  repositories:                     # contract fqn -> the CRUD methods it has, as Java writes them
    org.springframework.data.repository.CrudRepository:
      ["findAll()", "findById(ID)", "save(T)", "delete(T)", "deleteById(ID)"]   # T: entity, ID: its id
  routes:                           # the rule table; `needs`: the methods a route requires ONE of,
    - { method: GET,  item: false, needs: ["findAll()"] }     # in the framework's lookup order.
    - { method: POST, item: false, needs: ["save(T)"] }       # EVERY route names one
    - { method: GET,  item: true,  needs: ["findById(ID)"] }
    - { method: DELETE, item: true, needs: ["delete(T)", "deleteById(ID)"] }
  item_segment: "{id}"
  search_segment: search
  resource_annotation: org.springframework.data.rest.core.annotation.RepositoryRestResource
  member_annotation: org.springframework.data.rest.core.annotation.RestResource
  path_attribute: path
  exported_attribute: exported
  no_repository_bean: org.springframework.data.repository.NoRepositoryBean
  crud_methods: [save, findAll, findById, …]   # a declared method is a QUERY method only if not one of these
  base_path: { key: spring.data.rest.base-path }
  detection_strategy:
    key: spring.data.rest.detection-strategy
    strategies:                     # flags: public_only | annotated_only | honors_exported
      default: [public_only, honors_exported]
      all: []
      annotated: [annotated_only, honors_exported]
      visibility: [public_only]
```

**`detect.coordinates` is mandatory for this style and refused when empty** (§1): the rule
is conditional, and applying its consequent to a module that does not declare the library
would mint an entire REST API for every plain Spring Data JPA module in every analysed
repository.

**`needs:` is mandatory on every route, and a route without one is refused at load**
(W53, `G-46`). A route naming no required method asserts the framework serves it for
EVERY contract the table enumerates, whatever that contract licenses — the strongest claim
this style can make. The example above carried `- { method: GET, item: false }` for four
phases and the claim was FALSE: a bare `org.springframework.data.repository.Repository`
declares no methods at all, so Spring Data REST's collection GET — guarded by
`exposesFindAll()` — is not among the methods it assembles, and such a repository serves
`OPTIONS` on its collection and nothing else
(`scripts/probes/w53_data_rest_collection_read.md`). The refusal is in the loader rather
than in a test because the unconditional route is precisely the one an author writes
without noticing they have made a universal claim.

**A switched-off CRUD method takes its routes away** (OI-613). For each route the framework
picks ONE of the `needs` methods: the first that exists on the repository interface, looked up
with the entity's and the identifier's own types (`deleteById(Long)`) and then with `T` and `ID`
erased (`deleteById(Object)`, what a generic shared base declares). Where that method's
`member_annotation`, or the nearest one it overrides, has `exported_attribute` false, the route
does not exist. So `deleteById(Long)` switched off removes the DELETE, and a repository that also
writes `delete(Order)` keeps it. `T` and `ID` are the only type variables; every other parameter
is a full class name. A method that only one of `repositories` and `needs` names, or an entry not
written as a method, is refused at load. A method's own `exported` is honoured under every
detection strategy.

**WHICH repositories are exposed is configuration, not a constant** (CP-2(0),
`scripts/probes/cp2_data_rest.md`, verified live). The default exposes every PUBLIC
repository honouring `exported = false`; `annotated` exposes only annotated ones — which
empties the un-annotated case this style exists for — `all` ignores both visibility and
the repository's own `exported`, and `visibility` ignores that `exported` alone. The engine reads the key
READ-IF-PRESENT and derives NOTHING when configuration names a strategy the catalog does
not enumerate, or names different ones per environment: which repositories are exposed is
the precondition of every row, and an unanswered precondition produces no rows.

**The collection path** is `path=` when the annotation gives one, else the entity's own
simple name — first character uncapitalized, then pluralized by `domain/pluralize.py`
(a port of Evo Inflector's rule set, which `spring-data-rest-core` depends on
non-optionally, so a working Data REST application always pluralizes). The ENTITY type
comes from capability 9.14's `generic_interfaces`: `interfaces` erases
`CrudRepository<Order, Long>` to a bare symbol, and the walk crosses interfaces DECLARED
IN THIS MODULE only (the `@NoRepositoryBean` base pattern; a base repository shipped in
another jar is a stated boundary).

**Rows publish at `resolved` / `declared`** — the mirrored rule IS the framework's rule
(DR-6, the 2I `reversed_package` precedent) — except where `spring.data.rest.base-path`
differs between environments, in which case one row carries the configuration EXPRESSION
as its prefix at `unresolved` and an `environment_divergence` question is filed. `handler`
is NULL on a CRUD row (framework code serves it, and no fact in the module names a symbol
for it) and the query METHOD's own symbol on a search row.

**Ordering (§3): this style is in the runs-last group.** A predicted route must never
displace an observed controller's row, and `derive_call_endpoints.sql`'s insert-if-absent
guard only means that if every observing style has already written.

### `supertype_dispatch`

The thirteenth style (Phase 2O Task 7b), and the second to read a SUPERCLASS — a sibling of
`supertype_derived`, deliberately not a widening of it. There the supertype is a generated
base the module COMPILES IN, whose own identity-building call sites carry the address, and
the match is gated on those calls appearing in the module's facts. Here the supertype is an
abstract base shipped in a DEPENDENCY, which the workspace never scans and which makes no
call anything could read, so the address comes from somewhere else entirely: **a type-level
annotation carries the address, the supertype fixes a dispatch contract, and the members the
class overrides name the operations.** Three pieces of evidence, jointly.

It is not `annotation_driven` either, and for the reason that engine states about itself: its
derivation joins METHOD symbols, and *"a type-level annotation mints no row of its own"*
(`derive_endpoints.sql:398-400`). Routing this shape through `members:` plus the
`path_fallback` that key requires would compose the type's address with each member's own
NAME — one fabricated address per member, none of them served (2O design §3b).

```yaml
style: supertype_dispatch
protocol: http
direction: inbound
requires: [annotation_args, type_annotations, typed_signatures, superclass]
matches:
  supertype: jakarta.servlet.http.HttpServlet
  address:
    annotation: jakarta.servlet.annotation.WebServlet
    args: [urlPatterns, value]
  members: overridden_dispatch_methods
  dispatch:
    - name: doGet
      parameters: [jakarta.servlet.http.HttpServletRequest, jakarta.servlet.http.HttpServletResponse]
      method: GET
  bypassed_by:
    - name: service
      parameters: [jakarta.servlet.http.HttpServletRequest, jakarta.servlet.http.HttpServletResponse]
```

**`supertype` matches the DIRECT superclass, by bare descriptor.** `superclasses` carries one
hop, and its target is module-prefixed even when it lives in a dependency jar
(CP-9 rows 27-28), so — unlike `supertype_derived` — the target being a module-local symbol
is neither required nor possible. A class reaching the supertype through an intermediate base
of its own is a STATED BOUNDARY, never a guess at what the intermediate declares.

**`address` is `{annotation, args}`, and `args` is an ALIAS SET of the argument
spellings that carry the address — exactly one of which a declaration writes.** Aliased
attributes reach the fact stream as their own distinct keys, so both must be named; more than
one present derives NOTHING rather than a winner, because a declaration writing both is one
the framework itself refuses to deploy, so the module serves nothing and either value would be
a fabricated address. Order-independent by construction. **Each value is its own
endpoint** — one declaration is N addresses, never one — and each is published VERBATIM: an
address argument may be a pattern grammar with its own precedence rules, and normalising one
would publish an address no probe covered. The RAW annotation table is read, never the
composed one: the frameworks reached by this style read the literal annotation written on the
class, resolving neither meta-annotations nor inheritance, and reading the composed view would
derive rows for a shape nothing serves (§8.1 rule 4).

**`members: overridden_dispatch_methods`** is this style's one vocabulary word, and its
selector is `{name, parameters}` — **a member is identified by its name AND its parameter
types in order** (GUIDELINES §8.1's language rule; arity is a consequence of that list, never
the rule). A same-named member whose parameter types differ overrides nothing, the supertype's
own implementation still applies, and a name-only selector publishes an address the framework
answers 405 to — measured, CP-9 rows 18 and 26.

**No visibility is read, and that is mirroring rather than relaxing.** An override may only
widen the visibility of the member it overrides, never narrow it (CP-9 row 24), so a member
declared under the supertype's own name and parameter types IS the override at every
visibility the language permits, whichever of [D00](D00-fact-schema.md) §5's four `visibility`
words it carries. (Before `G-73` the column was two-valued and a reduced-but-legal
declaration read `other` with no way to say which — the same conclusion, for a cruder
reason.)

**`bypassed_by` discards the CLASS, never merely the member.** A class overriding the
supertype's own dispatch ENTRY POINT has replaced the lookup the table describes, and serves
every operation alike (CP-9 rows 14-15). Deriving the table's entries anyway would publish the
ones it names and withhold the ones it does not — a wrong answer, not a partial one. The key is
REQUIRED and may be empty: a supertype with no bypass says so, because an omitted bypass is
indistinguishable from a forgotten one and the forgotten one publishes wrong verbs. **A second reading, in the `fluent` style only** (plan
2026-11-22-python-django-core-inbound Task 5): there a `bypassed_by` name the class writes as a
value (a class attribute, not a method), or a call the handler was made through passes as a keyword, changes the
dispatch table in a way not read, and every row the table gives is `partial` rather than
discarded (Django's `http_method_names`).

**One row per handler the MODULE DECLARES.** A dispatch supertype may also serve operations
IMPLICITLY, off a member the module never overrode — measured, it does (CP-9 rows 7-9 and 32).
Those derive nothing: the code serving them is in a dependency this workspace never scanned, so
the row would carry either no handler at all or the symbol of a DIFFERENT member the implicit
path merely calls, and the second is false. A stated under-report in `docs/COVERAGE.md`, on the
same terms as the identical ruling Task 6 made for `derived_resource`'s own HEAD/OPTIONS.

**The complement of that rule decides the DEPLOYMENT question too**, and it is the sharpest
thing this style has to get right. An operation the class explicitly overrode is a handler the
module DECLARED, and a declaration is a code fact — so it derives, even where the deployment
the probe happened to run refuses to route to it. `doTrace` is the worked case: a Tomcat
connector rejects TRACE before dispatch unless `allowTrace` is set (CP-9 row 13), but
`allowTrace` is configuration outside the module that any deployment overrides and no
repository can see, so its default proves nothing (§8's "exclude only on proof, never on
inference"). Measured with the connector out of the way, `service()` dispatches TRACE to
`doTrace` exactly as it dispatches GET to `doGet` (row 31). The row derives and
`docs/COVERAGE.md` carries the connector as a **stated dependency**, in the shape Task 7 used
for Actuator's `exposure.include`. The test to apply is whether the thing withholding the
response is the framework's dispatch or somebody's deployment.

`resolution` is always `resolved` (an address argument is a compile-time constant of the
declaration itself; the one that cannot be read derives no row rather than an unresolved one);
`caller`/`peer` are NULL; and `handler_signature`/`request_shape`/`response_shape` are NULL
together, because a dispatch member's declared parameters are the framework's own request and
response objects rather than the wire payload — a non-NULL `handler_signature` is what tells
`derive_endpoint_contracts.sql` a row wants owner-keyed shape expansion, so writing one would
publish the dependency's API as the module's contract.

**Ordering (§3): NOT in the runs-last group.** Every one of its three evidence pieces is a fact
of the class itself, so it observes rather than predicts.

### `scheduled_work`

The fourteenth style, and the **first NON-WIRE one** (Phase 2O Task 8). It derives into
`scheduled_work` — a table of its own with no protocol, no address and no direction — and
never into `endpoints`: `endpoints` is wire-true, and a method the framework calls on a
clock serves no protocol anyone can address. A row claiming one would be a boundary nothing
serves.

```yaml
# spring-scheduling.yml
style: scheduled_work
# NO `protocol` AND NO `direction`. Their absence is a CLAIM, not an omission —
# see §1: `resolve/passes/endpoints.py` refuses a non-wire style that declares either.
detect:
  coordinates: ["org.springframework:spring-context"]
requires: [annotation_args, nested_annotation_args]
matches:
  annotation: org.springframework.scheduling.annotation.Scheduled
  container: org.springframework.scheduling.annotation.Schedules
  triggers:                       # attribute -> the framework's own word for the schedule kind
    cron: cron
    fixedDelay: fixedDelay
    fixedDelayString: fixedDelay
    fixedRate: fixedRate
    fixedRateString: fixedRate
  disabled:                       # attribute -> the value the FRAMEWORK reads as "never"
    cron: "-"                     # `@Scheduled.CRON_DISABLED`, measured by CP-14
```

**`disabled` is optional, and its absence claims that the framework has no such value.**
Not that nobody looked: `OI-2` was exactly the second state, and what retires it is a probe,
so a catalog claiming a sentinel cites one in `measured:` and a catalog claiming none says
so in prose. A key naming an attribute `triggers` does not is REFUSED rather than ignored —
a sentinel written against the wrong spelling withdraws nothing, silently, which is the
mistake it exists to prevent. The value is compared against the expression the declaration
WROTE, after the "is this a literal we can spell" test and never before it, so an
unreadable value is never attributed to a disable nobody wrote.

**`container` is where extractor capability 9.16 is load-bearing, and the catalog REQUIRES
it rather than degrading.** Two or more `@Scheduled` on one method are folded by javac into
a single `@Schedules` whose `value` is an ARRAY OF ANNOTATIONS (JLS 9.7.5), so on a scanner
that cannot read a nested annotation such a method carries no readable trigger at all while
its single-schedule neighbour carries its own. Requiring the capability makes that scanner
skip the catalog VISIBLY (M04, FR-17) instead of reporting part of a module's scheduled
surface and staying silent about the rest.

**`triggers` is an ALIAS SET, not the annotation's attribute list.** `@Scheduled` also
carries `initialDelay`, `initialDelayString`, `zone`, `timeUnit` and `scheduler`, and not
one of them is a schedule. `initialDelay` is the sharpest: it is a duration, it sits beside
a rate, and reading it would publish the delay before the FIRST run as the interval between
every run. A declaration naming no trigger attribute therefore derives NOTHING — an
absence, not a refusal.

**Every expression is carried VERBATIM and nothing is evaluated.** A `${...}` placeholder
is preserved exactly as written with `resolution: unresolved` beside it, because a
placeholder's value comes from configuration a deployment can overwrite (GUIDELINES §8.2)
and substituting one here would publish a schedule this repository cannot know. `evidence`
is always `compiler`.

**Ordering (§3): NOT in the runs-last group.** A scheduled declaration is a fact of the
declaring class, not an enrichment of a row another engine minted — and its table is
untouched by `endpoints_reset`, so it could not participate in it.

**These rows are deliberately not roots, and the omission is SCOPED rather than permanent.**
[D00](D00-fact-schema.md) §4 documents a `root_kind` set whose members include `scheduled`,
and [D01](D01-graph-schema.md) §5 documents a `trace_of` walk. Neither exists anywhere in
`src/` (entries #7 and #11 of `docs/open-issues.md` OI-83), so nothing here is one
half of a live mechanism. **The omission becomes wrong the moment a `root_kind` producer
ships**: a scheduled method IS a root at that point, and these rows have to be re-examined
as roots rather than left as a table nobody traverses.

### `scheduled_chain`

The sixteenth style, and the **second shape of evidence for `scheduled_work`** (Quartz design
2026-10-28 §3d): a schedule BUILT by a chain of calls rather than declared by an annotation.
Non-wire on the same terms as `scheduled_work` — no `protocol`, no `direction`, its own
table — and, like it, handed every catalog of the resolve so the config model decides what a
placeholder is (`endpoints._bound`).

```yaml
# quartz.yml
style: scheduled_chain
detect:
  coordinates: ["org.quartz-scheduler:quartz"]
requires: [call_site, string_constants, chain_reconstruction]
matches:
  roots:                          # the chain walk's own words (`fluent`, below)
    - { owner: org.quartz.TriggerBuilder, method: newTrigger }
  steps:
    - owner: org.quartz.TriggerBuilder
      method: withIdentity
      captures: { name: arg0, group: arg1 }
    - owner: org.quartz.TriggerBuilder
      method: withSchedule
      captures: { schedule: arg0 }
  terminal: [build]
  default_group: DEFAULT          # the group of a key written without one
  default_schedule:               # the schedule `build()` uses where none was handed over
    { owner: org.quartz.SimpleScheduleBuilder, method: simpleSchedule }
  kinds:                          # schedule builder type -> the framework's kind word
    org.quartz.CronScheduleBuilder: cron
    org.quartz.SimpleScheduleBuilder: simple
  literal_expression:             # the one root whose expression is its string argument
    { owner: org.quartz.CronScheduleBuilder, method: cronSchedule,
      descriptor: "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;", arg: 0 }
  field_sources: { … }            # the field ladder, as every outbound catalog spells it
  bean_model: spring              # (top level) the container that injects a @Bean parameter
  job_root: { owner: org.quartz.JobBuilder, method: newJob, class_arg: arg0 }
  job_identity_step:              # a chain step, as `steps` spells one
    { owner: org.quartz.JobBuilder, method: withIdentity, captures: { name: arg0, group: arg1 } }
  for_job:                        # chain steps added to the trigger chain, one per overload
    - { owner: org.quartz.TriggerBuilder, method: forJob,
        descriptor: "(Lorg/quartz/JobDetail;)Lorg/quartz/TriggerBuilder;",
        captures: { job_detail: arg0 } }    # also job_name/job_group, job_key
  job_key:                        # the calls a key object is built by
    - { owner: org.quartz.JobKey, method: jobKey, name: arg0, group: arg1 }
  pairing:                        # the execute-join: built job and built trigger handed over
    - { owner: org.quartz.Scheduler, method: scheduleJob,
        descriptor: "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)Ljava/util/Date;",
        job: arg0, trigger: arg1 }
  entry_method: { name: execute, parameters: [org.quartz.JobExecutionContext], returns: void }
  supertype_dispatch:             # a template in a jar calling a subclass method
    - supertype: org.springframework.scheduling.quartz.QuartzJobBean
      calls: { name: executeInternal, parameters: [org.quartz.JobExecutionContext], returns: void }
```

**The chain is the `fluent` style's walk, unchanged** (`shapes/chains.py`): `roots`, `steps`
(owner-gated, with `argN` captures), `terminal`, folded last-wins. This style reads three
capture fields off each chain end — `name`, `group` and `schedule` — and every chain end is
one row: two triggers built alike are two rows, and nothing collapses them. A chain that
reaches no terminal derives nothing.

**The schedule is followed with the value walk's chain reader**
(`values.producers_of(..., CHAIN)`) from the `schedule` argument: every call
on a `kinds` type that built it, back along each call's `receiver`, root first — across
returns, helpers and parameters, on the path's own calling contexts (a helper's parameter is
the argument at the call the walk came through). A branch whose every candidate is such a
call on one shared receiver passes through to that receiver, `inexact`. Then:

- **`trigger`** is `kinds[root owner]`; where a builder call was found but no root, the
  builder call's own owner's kind. Where the walk reaches no builder call at all — a factory
  in a jar — it is `kinds[the type the producing call is declared to return]`, read off that
  call's descriptor: a fact the compiler wrote, not a model of the call's body. Otherwise
  NULL, and a chain with no kind and no job is not derived. A chain with **no** `schedule`
  capture runs on the framework's own default, `default_schedule` — `{owner, method}`, a
  static factory whose owner is one of `kinds` (Quartz's `build()` uses
  `simpleSchedule()`): kind `kinds[owner]`, expression `method()`, `resolved`.
- **`expression`**, for a `literal_expression` root (matched by owner, method and, where
  declared, parameter types), is its argument as the field ladder or the value walk reads
  it: a string literal verbatim (`resolved`, or `narrowed` for one of a branch's
  candidates), a `${…}` placeholder verbatim (`unresolved`). Steps after that root are not
  part of it. For every other root it is the chain written as text
  (`shapes/chain_text.py`), constants only — none where a branch was passed through. Anything else is NULL and the row `partial`;
  where the argument's walk ended at a call whose value is read at runtime, that call's bare
  symbol is `expression_source`.
- **`name`** is `group.name` where the walk reads both as one constant each, a missing
  group being `default_group`; NULL otherwise.

**A row is `resolved` only when every part comes from ONE binding of one read.** The key,
the literal root's argument and the job root's class are read in one
`values.resolve_positions` call, WITHIN the path the schedule took to `withSchedule` and the
path the trigger and the job took to the pairing call (`values.producer_paths`, which writes a
descent into a helper as the call that entered it, so a read crossing out of that helper
agrees only with that call). A helper `addJob(jobClass, cron)` called from two places is two
rows, never four; a trigger built in `trigger(cron)` and scheduled by each caller keeps each
caller's cron with that caller's job. A trigger and a job whose paths to a pairing call
disagree on a caller they crossed out to came from two executions, and are no pairing at all
(`Path.two_calls_of_one_helper` tells this from the next case). A pairing no one path holds
because its trigger and job each passed through one helper on a call of its own (the M-1
bound) is read part by part, and every such row is `partial`: **a part no binding ties to the row — the name, the cron, the job's class — is
kept only where every path agrees on it; otherwise it is NULL**, a NULL cron naming in
`expression_source` the method whose parameter it is (each caller hands its own), or the
call the walk stopped at; each part NULL for that reason is named in the row's `untied`
([D01](D01-graph-schema.md)), so the document says `not tied down` rather than `not in the
code`. A job named by a key a `job_key` call builds is paired on the path
the walk took to that call; a constant `forJob(name)` key and an injected bean pair on any
path, being the same on every one.

**The job** (§3c) is found from whatever pairs it with the trigger, through machinery that
already exists, and every pairing it finds counts:

- **`pairing`** entries are the chain walk's execute-join: the engine adds them to the trigger
  chain's `terminal` as a `terminal_via_argument` `{owner, method}` join beside the plain
  terminal, so a trigger nothing pairs still ends a chain, and each chain end lists every
  pairing call the value walk traces its built value to (`ChainEnd.consumers`), across
  returns and parameters. An entry is matched on its `descriptor`; the walk from its
  `trigger` argument must reach this chain's own terminal, and the walk from its `job`
  argument gives the job chain. A collection argument reaches a built value only where the
  walk reaches the collection's elements: one made in a jar is `external`, and no job is
  found from that call.
- **`for_job`** entries are chain steps added to the trigger chain, each capturing one of four
  fields: `job_detail` (the walk from that argument; where it is a `@Bean` method's own
  parameter, the bean the catalog's `bean_model` injects there, `beans.injected_bean`, whose
  method builds and returns the job chain), `job_name` with an optional `job_group` (the job
  chain anywhere in the module with that key, a missing group being `default_group`), or
  `job_key` (the walk to a `job_key` call, whose `name` and `group` arguments are the key).
- **The job chain** is the same chain walk from `job_root`, with `job_identity_step` as its
  one step and the plain `terminal`. Its class is the value walk's answer for the root's
  `class_arg`; a branch between class literals answers each, `narrowed`.

**The handler** is the body the JVM's dispatch rule picks for the job class's
`entry_method` (`dispatch.Dispatch.resolve`; the engine walks no superclass itself). Where
that body is in a jar, the type the search left the workspace at (`Dispatch.boundary`) is
looked up in `supertype_dispatch` — the `supertype` + method vocabulary of
`jakarta-servlet.yml`, one `calls` method per supertype — and that method is resolved the
same way. Any other jar body gives no handler. A method is `{name, parameters, returns}`:
the servlet selector plus the return type, because the JVM resolves a method by its whole
descriptor. Several classes reaching one body are one row, at that row's own resolution;
several bodies from one branch are one row each, `narrowed`; several pairings (paths) are
one row per distinct body. Rows equal but for their resolution are one row, at the weaker
word (one body reached exactly on one path and through a branch on another is `narrowed`).

**`resolution`**: `resolved` where the handler and the expression are both known and the
expression holds no placeholder; `unresolved` where the only gap is a placeholder;
`narrowed` where the only gap is a branch; `partial` otherwise, a NULL handler included. A
chain with neither a kind nor a job is not derived; a row with a NULL handler is not a
trace root (`roots.py`).

**Ordering (§3): NOT in the runs-last group**, on the same terms as `scheduled_work`.

### `error_advice`

The fifteenth style and the **second non-wire one** (Phase 2O Task 8). It derives into
`error_handlers` for the reason `scheduled_work` has its own table: an exception handler is
not a boundary anyone can address, it is what happens INSIDE one that already exists.

```yaml
# spring-advice.yml
style: error_advice
# NO `protocol` AND NO `direction`, on the same terms as `scheduled_work` above.
detect:
  coordinates: ["org.springframework:spring-web"]
requires: [annotation_args, typed_signatures]
matches:
  handler_annotation: org.springframework.web.bind.annotation.ExceptionHandler
  advice_annotations:             # applies to controllers OTHER than itself
    - org.springframework.web.bind.annotation.ControllerAdvice
    - org.springframework.web.bind.annotation.RestControllerAdvice
  controller_annotations:         # its own handlers answer for that controller alone
    - org.springframework.stereotype.Controller
    - org.springframework.web.bind.annotation.RestController
  scope_from: [annotations, basePackages, basePackageClasses, assignableTypes]
  status_annotation: org.springframework.web.bind.annotation.ResponseStatus
  status_from: [code, value]      # an ALIAS ORDER, not a set
  exception_roots: [java.lang.Throwable, java.lang.Exception,
                    java.lang.RuntimeException, java.lang.Error]
```

**TWO container kinds, and they are different claims** — which is why `error_handlers`
carries `declared_by`. An advice class applies to controllers other than itself, to every
controller in the application when it narrows nothing; a controller's own handler methods
answer for that controller alone. A single NULL `scope` cannot tell those apart, and
reporting the second as the first would widen a handler's reach across the whole
application.

**Meta-annotations are followed the way the framework follows them**, for module-local
types: the composition pre-pass (`resolve/rules/effective_annotations.py`) widens both the advice
set and the controller set to every annotation type THIS MODULE declares that is
transitively meta-annotated with one of them — the same mechanism `annotation_driven`'s
type-level gate uses, and for the same reason (§8.1 rule 1: a check for a literal
annotation name rejects a valid custom stereotype). A composed annotation whose type lives
in an unscanned jar is a stated boundary of the pre-pass.

**Exception types: the annotation's value, else the parameter type — and the second half is
deliberately narrower than the framework's own test.** The framework asks whether a
parameter is assignable to the language's throwable root; this workspace can answer that
only where the chain is READABLE, so `exception_roots` names the roots and the engine walks
each scanned class's own `superclass` edges up to one of them. All four are listed rather
than `Throwable` alone because the JDK's own hierarchy is never scanned: a module exception
extending `RuntimeException` reaches its root in one hop and would reach nothing if only the
top were named. A handler whose exception parameter comes from an unscanned jar derives no
row from that parameter, and COVERAGE says so. **The under-report is the only honest
direction**: nothing but a throwable reaches a throwable root, so this can never publish an
ordinary argument as a handled exception.

**One exception type per ROW.** A handler naming three types is three rows: each is a
distinct, separately answerable fact, and an array in one cell joins against nothing.

**`scope_from` deliberately omits `value`**, which is `@ControllerAdvice`'s own alias for
`basePackages`. Reading it verbatim under its own name would record the same scope twice
under two keys and make two identical declarations compare unequal. The consequence is
stated rather than hidden: an advice narrowed only by the bare `value` form records no
scope, which reads as "every controller" — the WIDER claim, so it can never under-report a
handler's reach.

**`status` is NULL where the declaration writes none, and NULL is an answer.** A status
computed inside a `ResponseEntity` body is `fluent` territory — body analysis that derives
no endpoint — and a `@ResponseStatus` on the EXCEPTION CLASS is readable only where that
class is in this module's own facts. Both are stated boundaries of this phase, not gaps
this column fills in.

**Ordering (§3): NOT in the runs-last group**, on the same terms as `scheduled_work`.

### `protocol_hint`

**Reclassifies endpoints other engines already produced** — a streaming response, a
long-poll. It changes protocol, never direction, and it never creates an endpoint.

**Execution amendment (Phase 2H): it is not an engine in the §3 runs-last group, and it
does not "run last with `config_join`".** That sentence predates resolve passes. It ships
as a resolve pass (`resolve/passes/protocol_hint.py`, the 2G `format.py` precedent), and the
pipeline order is: engines → `parse_binding` → **`protocol_hint`** → `self_exchange` → the
format ladder. Both sides of that position are the pass's own contract. AFTER the engines,
because every row must exist before one can be reclassified. BEFORE the ladder, because rung 1 reads `protocol` directly, so a row answered before it
was reclassified would carry the format of a protocol it no longer has. It stays
catalog-declared: the vocabulary below is the whole of what it knows.

```yaml
protocol: http                 # the catalog's own protocol — the SOURCE, never named in the block
protocol_hint:
  protocol: sse                # the TARGET
  hint_media: [text/event-stream]
  hint_returns: ["…annotation.SseEmitter"]
  hint_annotations: ["…annotation.RestStreamElementType"]
  hint_when: {annotation_arg: {annotation: "…annotation.JMSListener", name: value, equals: sqsJmsConnectionFactory}}
```

**Three promises, and they are the whole contract.** (1) It changes `protocol`, never
`direction` — direction is resolved at match time (§2c), and a pass that moved it here
would move a row out from under the question `self_exchange` is about to ask, which reads
both directions on one identity (F5 §6.1). (2) It never creates or deletes an endpoint; the row count is
identical before and after. (3) It only ever moves a row of the SOURCE protocol its own
catalog declares — the block is scoped by the catalog's own `protocol` field, so an HTTP
catalog can only reclassify HTTP rows and the graphql, websocket and messaging rows no
catalog names as a source are untouchable rather than merely untouched.

**Two evidence kinds, media first**, because a row whose own declared media names the
protocol's envelope is the cheaper and stronger read — it is the channel's own
declaration, made in the source. The return-type read exists because a handler may declare
no media at all and still be a stream.

- **`hint_media` reads `produces` ONLY, on every row, whatever its direction** — and this
  is deliberately narrower than the format ladder's rung 2, which folds both media columns
  into one answer. `format` describes one wire and both columns describe it; a PROTOCOL
  hint is the narrower claim *this channel IS an event stream*, and only `produces` can
  evidence it. On an inbound row it is what the route streams back; on an outbound
  one it is what a caller expects to receive — evidence either way. `consumes`, on ANY
  row, means "this accepts event-stream REQUEST BODIES", and a channel is not named after
  what it eats. Reading `consumes` on a client-side row (where it is what the client
  RECEIVES) is refused for that reason alone since W27 deleted the merge: the ambiguity
  that used to make it unreadable — a merged row's `consumes` being either half's, with
  nothing saying which — is gone, and the rule stays because one column with one meaning
  is worth more than the outbound case it gives up, which no shipped catalog produces.
- **`hint_returns` matches a marker type appearing ANYWHERE in the handler's return
  type** — the outer symbol, or any symbol reachable through nested type arguments, to any
  depth. Both halves of that rule are load-bearing because the two real shapes sit at
  opposite ends of it: `SseEmitter` is a flat return whose own symbol IS the marker, while
  `Flux<ServerSentEvent<T>>` carries the marker in the MIDDLE of a two-level chain under
  an ordinary reactive outer type. Matching only the outer symbol catches the first and
  misses the second entirely; matching only nested arguments does the reverse. A row with
  no handler declares no return type and is answered by its media or not at all.

**How the two lists merge across catalogs differs, and on purpose.** The target protocol
is single-valued per source, so two catalogs of a family disagreeing about it is REFUSED
rather than resolved (picking either side would make the answer depend on filename order).
The evidence lists are UNIONED, because they are additive — a family's two catalogs each
name the markers their own artifact declares, and a module pulling in one of them must
still get that one's. `hint_media` is an HTTP media declaration and is therefore
duplicated across the family exactly as `media_formats` is; `hint_returns` names LIBRARY
types and each is declared once, by the catalog whose artifact declares it.

**Two more evidence kinds read off the row's OWNER rather than the row itself** — the
`handler` for an inbound row, the `caller` for an outbound one — and, only where the owner
carries none of the annotation named, its ENCLOSING TYPE (the same nearer-declaration-wins
precedence §2's `annotation_arg` condition already keeps). This is the one widening of what
the pass reads: everything above is a column on the row itself, and these two are the first
and only annotation facts it consults.

- **`hint_annotations` is presence, not comparison** — a list of fqns, and the row
  reclassifies wherever one of them targets the owner or its enclosing type **and the
  owner itself carries none of the declaring catalog's `produces_from_siblings`
  annotations** (amended after the final review). Quarkus's `@RestStreamElementType` is
  the shipped case: a class-level use implies SSE for every method the class exposes,
  which only the enclosing-type fallback reaches, since the annotation names no member of
  its own (CP-19 row 2) — and CP-19 row 2a reads the METHOD-level `@Produces` first, so a
  handler declaring `@Produces("application/x-ndjson")` beside the marker serves what it
  declares and stays `http`. The owner alone is checked, never its type: a class-level
  `@Produces` is the default Quarkus consults after this decision, not before it
  (`protocol_hint.py::_owner_annotated`, `_Hint.media_annotations`).
- **`hint_when` is §2's `annotation_arg` condition** (one per catalog block, parsed once at
  load, never a raw mapping read again downstream) — the row reclassifies where the
  condition HOLDS for the owner, read the same way §2 and §5a already read it: the owner
  first, its enclosing type only on a total miss. Micronaut's `@JMSListener` is the shipped
  case: `@JMSListener("sqsJmsConnectionFactory")` on a class turns a `jms` row into `sqs`,
  while `@JMSListener("activeMqConnectionFactory")` on another class leaves its `jms` rows
  alone — the SAME annotation, discriminated by the one attribute that names the broker
  (CP-21 rows 1a, 3a–3b).

Two catalogs of a family may each declare their own `hint_when` — Micronaut's SQS listener
and producer catalogs each name a different annotation — and the row reclassifies where
EITHER holds, exactly as the union rule above already reads for the other three kinds:
`hint_annotations` unions its fqn lists the same way `hint_returns` does, and each
catalog's parsed `hint_when` condition is collected rather than merged into the others',
so nothing has to agree on one shared condition across a family.

**A stated boundary, not a built one — the pass reads raw facts only** (`OI-92`). The
pass folds the `annotations` table (`conditions.annotation_index`); the inheritance walk's
synthesized rows — the type-level prefix, an inherited mapping and, under
`inherit_siblings`, its siblings — reach only `derive_endpoints.sql`'s `$synthetic`
parameter, never that fold. So a class-level hint annotation declared on an INTERFACE the
handler's class implements is never carried onto the implementor's class, AND a
method-level one declared on an interface method (`@GET @RestStreamElementType(...)` on
the interface, an annotation-free implementor) is never carried onto the implementing
method, even though the walk carried the verb and `@Path` beside it. `hint_annotations`
therefore sees only annotations written on the handler's own declaration or its own class;
the inherited form derives `http` where the framework serves an event stream —
under-classified, never fabricated.

**A malformed block is refused at run start**, four ways, each a case where reading on
would make a broken catalog look like an absent one: an unknown key; a target outside
[D00](D00-fact-schema.md)'s protocol set or equal to the catalog's own; an evidence list
that is not a list of strings, or a `hint_when` §2's own grammar refuses by name; and a
block naming NONE of the four evidence kinds at all, which is exactly what declaring no
block already means.

**One thing outside `endpoints` moves with a row: its `open_questions`.** The ledger
snapshots a wire identity rather than joining to it ([D01](D01-graph-schema.md) §3), and
the payload-binding pass took that snapshot before this one ran — so without the follow-up
a reclassified row's question would publish one protocol while the endpoint published
another. (A `format_conflict` question cannot go stale: the ladder runs afterwards.)
**The ledger match is WIDER than the endpoint match, and that is a stated limitation**: a
question carries three of the six identity columns — no `direction`, `handler` or
`caller` — because a question is about a wire identity, not a symbol. Where two endpoint
rows share `(protocol, method, path)` and only one reclassifies, a question belonging to
the other moves too. Moving is still the right side to err on; a future ledger carrying the
handler could tighten it.

### `filesystem`

> **SPECIFIED HERE, NOT YET USED.** There is no `filesystem` engine in
> `application/resolve/engines/__init__.py`'s `ENGINES`, no shipped catalog declares this style,
> and a catalog that declared it would raise `CatalogError` from `_engine_for`
> (`passes/declared_catalogs.py`) — before any table is touched, so the run aborts rather than
> degrading.
> Everything
> below is design for a phase that has not run — the shape of the evidence, the source
> precedence, and the vocabulary a catalog would use — and none of it describes behaviour
> that exists. Stated in the document rather than left to a grep, per §5.3's second
> corollary.

The declaration is the file's own location. Next.js, SvelteKit, Remix and Nuxt derive the
path from the directory structure and the HTTP verb from an exported symbol's name —
`app/api/users/[id]/route.ts` exporting `GET` is `GET /api/users/:id`. No annotation, no
call, and no string anywhere in the source contains the path.

**Two sources, in order of authority.**

*The build's own manifest, where it exists.* Next.js writes out the resolved route table;
SvelteKit's equivalent varies by adapter. **This is the same category as bytecode** — not an
artifact the build consumes (§DR-4's case) but one it produces, which is the build's own
answer to the question. Every convention is handled for free and stays correct when the
framework adds more, and the framework's conventions are a moving target maintained by
someone else.

*A directory walk, as fallback.* Reading the manifest requires a successful build, which
requires an install and can fail, so a bare checkout must still yield something. A walk
handles the common patterns — nested folders, `[id]` parameters — and records anything it does
not recognise as `partial` rather than guessing. Route groups in parentheses contribute
nothing to the URL; parallel and intercepting routes are rare for API routes specifically.

```yaml
style: filesystem
matches:
  manifest: [".next/routes-manifest.json", ".next/app-paths-manifest.json"]   # ⚠️ internal, unversioned
  walk:
    root: "app"
    endpoint_file: "route.{ts,js}"
    verb_from: exported_symbol_name
    segment:
      - { pattern: "[{name}]",    then: parameter }
      - { pattern: "[[...{name}]]", then: optional_catch_all }
      - { pattern: "[...{name}]", then: catch_all }
      - { pattern: "({name})",    then: omitted_from_path }
```

**A manifest gives paths and nothing else** — not the handler symbol, not the request or
response types. The source still has to be read to connect a path to its code, so the
fallback shares most of its machinery with the primary path rather than duplicating it.

An LLM may verify a walked path against the manifest or the source; a human curation settles
what neither can. As in §2d, an LLM is never the sole source of an address that creates a
link.

## Conditions on an annotation attribute

A return or parameter type is not the only thing a rule needs to look past the mapping
annotation for. Whether a listener declares itself batched, or which JMS connection factory
it names, is also visible only in an annotation's own attribute — and more than one rule
needs to ask it. One closed condition shape serves every such rule:

```yaml
when:
  annotation_arg:
    annotation: <fqn>        # required — which annotation, never "the matched one"
    name: <attribute>        # one attribute name, or a list of aliases, first present wins
    equals: <string>         # exact comparison of the attribute's string form …
    # — or —
    parses_true: true        # … or Java's Boolean.parseBoolean after StringUtils.hasText
```

- **`annotation` is required.** Naming the fqn makes the condition self-contained, so a
  `wrappers` entry — attached to no mapping annotation of its own — can still carry one.
- **`name` is a scalar or an alias list**, read like `path_from`: first present wins. The
  list form exists for an attribute that is aliased in the annotation's own definition —
  only the alias the author actually typed is in the bytecode.
- **Read on the declaration, else on its enclosing type.** The engine looks for
  `annotation` among the annotation rows targeting the owner symbol; only if none is found
  there does it look among those targeting the owner's enclosing type. The nearer
  declaration wins outright — once the owner is found to carry the annotation, its
  comparison is the answer, whether it matches or not, and the enclosing type is never
  consulted. One shape serves `@KafkaListener(batch)` on a method and `@JMSListener(value)`
  on a class.
- **Exactly one comparator is required, `equals` or `parses_true`.**
- **`equals` compares the attribute's string form, case-sensitively**, and matches an
  array attribute if any one element equals. **`parses_true` is Java's
  `Boolean.parseBoolean` after `StringUtils.hasText`** — true for `"true"`, `"TRUE"`,
  `"True"`, false for an absent, empty, blank, or unresolved (`"${listener.batch}"`)
  attribute — measured on Spring's own `KafkaListenerAnnotationBeanPostProcessor`
  (`scripts/probes/cp20_spring_kafka_batch.md` row 2). It is a separate word rather than a
  case-insensitive `equals` because a sibling use of this same condition compares a
  **bean name**, and Micronaut's `Qualifiers.byName` is case-sensitive:
  `SqsJmsConnectionFactory` is a different bean from `sqsJmsConnectionFactory`.
- **The vocabulary is CLOSED.** `when` naming anything but `annotation_arg`, an
  `annotation_arg` carrying a key outside these four, both comparators, or neither, is
  refused by name at catalog load — never silently read as "never fires".

Two consumers: §2a's `wrappers[].when` below, and §2's `protocol_hint`'s own `hint_when`
above.

## 2a. Wrapper declarations

A return or parameter type is often an envelope around the wire payload:
`ResponseEntity<OrderResult>`, `Mono<OrderResult>`, `Flux<OrderEvent>`,
`CompletableFuture<T>`, `Optional<T>`. The scanner records the full generic type verbatim
([D00](D00-fact-schema.md) §5a); knowing which types are envelopes and where the payload
sits is framework knowledge, so catalogs declare it:

```yaml
wrappers:
  - { type: org.springframework.http.ResponseEntity, payload_arg: 0, semantics: http_envelope }
  - { type: reactor.core.publisher.Mono,             payload_arg: 0, semantics: async }
  - { type: reactor.core.publisher.Flux,             payload_arg: 0, semantics: streaming }
  - { type: java.util.concurrent.CompletableFuture,  payload_arg: 0, semantics: async }
  - { type: java.util.Optional,                      payload_arg: 0, semantics: optional }
```

[M04](M04-resolver.md) unwraps recursively at shape-rooting time —
`Mono<ResponseEntity<OrderResult>>` roots the shape at `OrderResult` — and the chain is
consumed where it is produced, never stored on the endpoint: `optional` semantics feed
`required`, `async` and `streaming` feed the flags below, and nothing records the chain
itself on the endpoint row — a second copy could only ever disagree with the columns that
already hold what it decided. `semantics` is a closed set. **`streaming` is NOT what feeds
`protocol_hint`** — an earlier draft of this paragraph said it was, and Phase 2H's
implementation shows why it cannot be: `Flux` is `streaming` on every reactive route in a
WebFlux service, and reclassifying all of them would rename ordinary REST as SSE. The pass
matches a named MARKER TYPE (`hint_returns`, §2's `protocol_hint`) instead. Of the set,
**`optional` is the only value any shipped pass branches on** — it is what makes a rooted
payload's `required` false. `async` stays specified as the marker for the
blocking-call-on-async-path finding (FR-14), which no pass computes yet; `streaming` and
`http_envelope` are labels for a reader. An unfamiliar generic
wrapper with no declaration is **not unwrapped** — the shape roots at the wrapper and the
endpoint records that no wrapper rule matched, so an incomplete catalog degrades visibly
rather than guessing.

**`payload_arg` already positions the payload type argument, so messaging's
`ConsumerRecord<K, V>` needs no new carrier extension** — its payload is simply
`payload_arg: 1`, declared the same way as every other wrapper above. The spec's
`payload_type_arg` carrier extension (§7 permission) is dropped as redundant; recorded
here so it is not reintroduced.

**A wrapper entry may carry `when`** — the same closed condition above ("Conditions on an
annotation attribute") — for a type that is an envelope only where an annotation attribute
says so:

```yaml
wrappers:
  - { type: java.util.List, payload_arg: 0, semantics: envelope,
      when: { annotation_arg: { annotation: org.springframework.kafka.annotation.KafkaListener,
                                 name: batch, parses_true: true } } }
```

A Spring Kafka `@KafkaListener(batch = "true")` handler takes `List<OrderEvent>` where the
wire carries one `OrderEvent` per record — `List` is the envelope, and `spring-kafka.yml`
adds exactly this entry (forward-referenced here; the file itself carries the row). The
same `List` on a non-batched listener is a real `List<OrderEvent>` payload, not an
envelope, so the entry must not unwrap it there: `when` is evaluated once per OWNER — the
condition read on the handler and, failing that, its enclosing type, the same precedence
the condition itself defines — and only the wrappers whose `when` holds for that owner are
handed to rooting alongside every unconditional entry.

**Rooting-only.** Shape EXPANSION (the pass that turns a rooted type into its wire fields)
is global and insert-if-absent, keyed on the type symbol alone: the first catalog to reach
a shared type is the one whose rules describe it for everyone, forever, regardless of which
endpoint asked. A conditional wrapper cannot join that pool — making `List` an envelope
because one handler's annotation said so would make it an envelope for every OTHER
handler's `List`, batched or not, module-wide. So a conditional entry is never part of the
list expansion reads; it exists only at the point an endpoint's payload is rooted, decided
fresh for each owner.

**Refused: a `when` on a type another catalog names unconditionally.** The sort-order
hazard `spring-kafka.yml`'s own `wrappers` comment describes for an unconditional COPY
(§1b's same lesson, applied to a block that stayed per-catalog) runs the other direction
too: if one catalog's `wrappers` names a type with no condition at all, a second catalog
cannot make that same type conditional — the first catalog's own endpoints would still see
it as an envelope everywhere, while whether anyone ELSE'S endpoints did would depend on
which catalog happened to load first. Caught once, before any endpoint is processed, and
named by both files rather than left to be discovered downstream.

---

## 2b. Classification declarations

Endpoints are not the only boundary a trace can stop at. "This call touches a database",
"this call hands work to another thread" — that is framework knowledge too, so catalogs
declare it with the same matching machinery, producing a **call-site classification**
instead of an endpoint:

```yaml
classifications:
  - { match: { owner_hierarchy: org.springframework.data.repository.Repository },
      terminal: persistence, target: database }
  - { match: { owner: java.sql.Connection },
      terminal: persistence, target: database }
  - { match: { owner: java.util.concurrent.ExecutorService, method: submit },
      terminal: async_handoff }
  - { match: { annotation: org.springframework.scheduling.annotation.Async },
      terminal: async_handoff }
```

`terminal` and `target` come from [D00](D00-fact-schema.md)'s closed sets — a catalog can
use them, never extend them. This is what gives `trace_of` its `persistence` and
`async_handoff` terminals, and FR-14 its call-in-loop and blocking-on-async findings.

**A classification never creates an edge or an endpoint.** It decorates a call site the
graph already holds — the same property that keeps overlays incapable of inventing
structure. (`throws` needs no catalog: throw sites are recorded by the scanner directly,
and declared exceptions ride the typed signature.)

## 2c. Resolving `direction`, `protocol` and `format` per match

`protocol`, `direction` and `format` are declared on the catalog as **defaults**, because for
most catalogs they are constant. Three cases break that, and all three are real:

- **`@HttpExchange` is inbound or outbound depending on use.** It normally declares an
  outbound client; Spring 6.1+ also allows *implementing* the interface server-side, which
  makes the same annotation inbound.
- **A `@GetMapping` returning `SseEmitter` is not REST.** Shipped in Phase 2H, and **not
  the way this bullet originally sketched it**: not through `wrappers`' `semantics:
  streaming`, which every reactive route carries, but through `protocol_hint`'s own
  `hint_returns` marker list plus a `produces: text/event-stream` read — and as a
  post-merge pass rather than at match time, because a protocol may be rewritten
  afterwards where a direction may not (§2's `protocol_hint`).
- **Format is rarely constant.** `produces = "application/x-protobuf"` changes the wire; a
  payload type extending a generated message says the same thing; a Kafka `value.serializer`
  says it in configuration rather than code.

So a catalog may declare resolution rules alongside its defaults. **This is the sketch, not
what shipped** — the shipped form is the block below it:

```yaml
protocol: rest
direction: outbound        # the default
format: json               # the default

resolves:
  direction:
    - { when: { owner_implemented_in_module: true }, then: inbound }
  format:
    - { when: { annotation_arg: { name: produces, contains: "application/x-protobuf" } },
        then: protobuf }
    - { when: { payload_hierarchy: com.google.protobuf.GeneratedMessage }, then: protobuf }
```

**Rules are evaluated at match time**, in order, first match wins. `direction` resolution must
complete before §3's inbound/outbound merge, which is why it cannot be a later pass.

### `resolves.direction`, as built (2O Task 10)

Shipped on `spring-http-interface.yml`, the only catalog that declares `resolves` at all, and
read by `annotation_driven` alone. It differs from the sketch in three ways, each of which is a
correction rather than a simplification:

```yaml
resolves:
  direction:
    - when:
        owner_implemented_by_type_annotated:
          - org.springframework.stereotype.Controller
          - org.springframework.web.bind.annotation.RestController
      then: inbound
```

1. **The condition is not `owner_implemented_in_module`.** That one is weaker than the
   framework's own rule and fabricates: Spring dispatches to a handler BEAN, and its handler
   test is one `AnnotatedElementUtils.hasAnnotation(beanType, Controller.class)` call carrying
   no `@RequestMapping` disjunct — measured on spring-webmvc 6.1.6, 6.2.15, 7.0.2 and 7.0.9
   (`scripts/probes/cp7_http_exchange.md`). A plain `@Service` implementing an exchange
   interface is served by nothing, so an inbound row for one invents an endpoint. The shipped
   condition `owner_implemented_by_type_annotated` reads: *the type enclosing this declaration
   is implemented, in this module, by a class carrying one of these annotations*. The fqns are
   catalog data — the same values `spring-mvc.yml` and `spring-web.yml` declare as their own
   `type_annotation` — because which annotation marks a handler bean is the framework's
   convention, never an engine's to know.
2. **The condition vocabulary is CLOSED** (NFR-5), one word today, and a `when` naming anything
   else is REFUSED rather than read as "never flips" — by the engine, where `declared_on` and
   the `mapping` vocabulary are also checked, not by the loader. So is a `resolves` block
   naming any key but `direction` (`format` is named in this section and did not ship, so a
   rule written under it would be one nothing runs), and so is a `then` outside D00's
   direction set or equal to the catalog's own declared direction — a rule that resolves
   nothing is a file claiming a flip it does not perform.
3. **Exactly ONE rule, not a list evaluated in order.** First-match-wins over several
   conditions is this section's stated semantics and nothing shipped needs it; an engine
   honouring one rule while accepting a list would silently drop every rule after the first, so
   a second rule is refused until the semantics is built.

**What a flipped row carries.** The resolved direction, and the handler that goes with it: the
symbol handling a flipped declaration is the IMPLEMENTING type's own member where it declares
one, and the declaring member itself where it does not — a `default` method the implementer
never overrides is still selected and served, because the framework's handler-method walk
covers the type's interfaces (CP-7 Q3). Its address is canonicalized under the rule for the
direction the row TOOK, not the one the catalog declared, which is what lets it merge with the
identical route a controller's own mapping derives (§3's dedup, ruling R12 — there is no
collision detector and this needs none).

**Where the interface gate and the flip meet.** An OUTBOUND catalog declaring
`declared_on: interface` also engages §2's implemented-interface fence, which subtracts every
interface the module implements. The fence and the flip answer the same question with opposite
answers, and the fence's is the coarser: it YIELDS where the flip's condition holds. Shipping
both unconditioned cancels — the fence subtracts exactly the rows the flip must flip, and no
inbound row survives.

**A default that survives unchallenged is not an observation.** If no rule fires and the
endpoint takes the catalog's declared `format: json` — because Jackson is simply the framework
default — that value is recorded at `evidence: declared`, never at the `compiler` or `syntax`
level a `produces` attribute would earn. The distinction matters: an assumed format compared
against an observed one is how a matcher reports agreement it has not established.

**Format also gates comparison.** [D00](D00-fact-schema.md)'s directional structural
compatibility assumes both sides describe the same wire. Two contracts in different formats
are not comparable until one is projected into the other — and the projection is not always
identity. Proto3's JSON mapping renames fields to lowerCamelCase by default, so a `.proto`
field `total_amount` reaches a JSON wire as `totalAmount`. A service defined by a `.proto` but
exposed over REST therefore carries different field names than its own schema states.

### Format, as built: the six-rung ladder

The `resolves.format` sketch above is **not what shipped, and neither is a catalog-level
`format:` default.** Format turned out not to be resolvable per match at all: the evidence
that settles it — a declared MIME string, a configured serializer class, the payload type a
shape pass bound — is spread across columns that do not all exist yet when a match is being
made, and some of it is not on the row at all. So `format` is answered by **one late pass
over the finished `endpoints` table**, after media stamping and after payload binding, and
it stamps [D01](D01-graph-schema.md) §3's two columns on **every** row. `direction`
resolution is unaffected: it still has to complete before §3's merge, for the reason stated
above.

The pass climbs six rungs. **The first rung that answers, wins**, and the answer carries
that rung's resolution tier:

| | Rung | Answers from | `format_resolution` |
|---|---|---|---|
| 1 | Fixed by protocol | the protocol's own constant format, `format_fixed` | `resolved` |
| 2 | Declared media | the row's own `consumes`/`produces`, through `media_formats` | `resolved` |
| 3 | Serializer config | the class the module's configuration names, through `format_from` | `resolved` |
| 4 | Payload hierarchy | the bound payload was described by a **schema**, and the schema names its own format | `narrowed` |
| 5 | Framework default | an ordinary declared payload, plus a default converter present in the module — a marker package family named by any fqn the module names, or a marker dependency coordinate the analysis recorded (`json_default_markers`) | `narrowed` |
| 6 | Nothing | — | `unresolved`, `format` NULL |

**Two rules bind the whole ladder.**

**An assumed format must never look observed.** A framework default is recorded, but at
`narrowed` — never at the tier a `produces` attribute or a configured serializer earns.
That is the §2c rule above ("a default that survives unchallenged is not an observation"),
carried into a column instead of an evidence tier.

**A payload's TYPE does not determine the wire, which is why rung 2 sits above rung 4.**
Proto3 defines a JSON encoding, so a protobuf-typed payload under `produces =
"application/json"` is `format: json` — and the shape's `wire_name` (the `json_name`) is
what a JSON wire carries, while its `name` and `field_number` are what a protobuf wire
does. Reading the wire off the payload's type would be a confident wrong answer exactly
where the proto3 rename above makes the mistake most expensive. Rung 4 is therefore
`narrowed` at best: negotiation the pass cannot see may still put the JSON encoding on the
wire.

**Rung 4 is silent for a schema language that is not also a wire format** (added in Phase
2H, when the first such language arrived). A `declared_shape`'s `schema_format` names the
schema LANGUAGE that described the payload ([D00](D00-fact-schema.md) §5): protobuf and
Avro define an encoding, so "described by this schema" really does suggest bytes; GraphQL
states a type system and leaves the transport to say how it is written, so it suggests
nothing this column can hold. Since `endpoints.format` is closed at
[D00](D00-fact-schema.md) §4's six values (NFR-5) and the stamp applies rather than
decides, a rung 4 that published its input verbatim would put a non-member straight into a
closed column, where a reader cannot tell it from an observation. Such a shape therefore
contributes no candidate and the row falls to a weaker rung or to `unresolved`, which is
the honest answer. Rung 1's `format_fixed` masks this on today's live GraphQL rows — and a
mask is not a rule, which is why the guard is stated and tested rather than left to it.

**A rung that answers with more than one format answers with none.** Two MIME types
meaning different formats, a merged row whose two halves' configured serializers disagree,
a request described by one schema format and a response by another: the row records
`unresolved` and the impasse becomes an `open_questions` row of kind `format_conflict`
([D01](D01-graph-schema.md) §3) carrying the candidates and the trail. **The ladder stops
at a conflict rather than falling through** — a weaker rung breaking a tie that stronger
evidence could not is precisely the guess the ledger exists to avoid.

### The five format vocabularies

Every framework, protocol, MIME, class and package name the ladder compares against is
catalog data; no engine learns one. Three are top-level blocks, one rides inside
`media_from_config` (§2d), and one is read by the payload-binding pass rather than by the
ladder itself.

```yaml
# Rung 1 — a protocol whose wire is constant by definition. Shipped by the
# catalog that owns the protocol, never hardcoded. LIVE SINCE PHASE 2H:
# `format_fixed: {graphql: json}` ships on all four catalogs that own the
# graphql protocol (the three annotation catalogs and `graphql-schema.yml`),
# which closed this branch's documented dead end. PHASE 2I added the second
# such protocol: `format_fixed: {soap: xml}` ships on all five catalogs owning
# `soap` — a SOAP envelope IS an XML document, so no handler-level declaration
# can make it anything else. gRPC still has no catalog, so `grpc: protobuf`
# remains an illustration.
format_fixed:
  graphql: json

# Rung 2 — what a declared MIME string means on the wire. `text/event-stream`
# is deliberately ABSENT, and its absence is a rule rather than an omission:
# it is the ENVELOPE, not the payload, so mapping it to anything would state a
# format nobody declared. It IS read — by `protocol_hint` (§2), which names a
# PROTOCOL from it, a different column and a different claim.
media_formats:
  application/json: json
  application/x-protobuf: protobuf
  application/protobuf: protobuf
  avro/binary: avro
  application/xml: xml
  text/xml: xml

# Rung 5 — markers whose PRESENCE anywhere in the module is evidence that a
# JSON default converter is available. Both Jackson generations: the
# relocation between them is a package rename and nothing else.
json_default_markers:
  - com.fasterxml.jackson
  - tools.jackson
  # The second FORM (2O design §7): a dependency coordinate rather than a
  # package family, because Boot auto-configures the converter from the jar's
  # mere presence — a module can carry it and name none of its packages
  # (checkpoint CP-6, confirmed live).
  - coordinate: com.fasterxml.jackson.core:jackson-databind
```

**A marker has two forms and no third** (2O design §7). A bare string is a **package
family**, matched against every fqn the module names — the annotations it carries and the
call-site owners it invokes; a `{coordinate: "group:artifact"}` mapping is a **dependency
coordinate**, matched against the coordinates this analysis recorded ([D00](D00-fact-schema.md)
§2's `origin`). Anything else is refused at load, the discipline every value in this
vocabulary keeps: a marker nothing recognizes answers nothing, and a rung that answers
nothing reads exactly like a converter that is genuinely absent. The coordinate form
answers only for a dependency this run actually read — a jar nobody opted into is not
recorded, and silence about it is the honest answer rather than a guess.

**The two map tables are unioned across every catalog that declares them**, rather than
scoped to one: a MIME string means the same format whoever wrote it down, and a row that
several engines have contributed to carries no catalog of its own. **Two catalogs
disagreeing about one key is refused, not resolved** — the same table deliberately ships on
more than one catalog of a family (each owns its own protocol), so the collision is a real
editing mistake, and picking either side would make the answer depend on filename order.
`json_default_markers` is a list rather than a map, so it merges without a collision to
have; every marker in it means the same format anyway.

**Every declared format value — in `format_fixed`, `media_formats` and the `format_from`
below — is validated against [D00](D00-fact-schema.md) §4's closed format set before
anything is stamped**: a whole catalog is refused rather than a table half-read, the same
discipline the configuration model keeps. And **`json_schema` is
refused by name**: the design names it, nothing implements it, and a catalog writing it
must fail loudly rather than be read as something adjacent (the reserved-value pattern §2i
already uses for `from_key_prefix`). Note the distinction the Kafka table below turns on — Confluent's
JSON-Schema serializer puts plain **JSON** on the wire and carries the schema out of band,
so it maps to `json`; `json_schema` is about the schema *language*, which is out of scope.

**`format_from` — rung 3 — rides beside `media_from_config`'s `values`** (§2d), because the
rules that say *which* configuration key holds a serializer and *which rows it covers* are
already stated there; a second copy of that machinery keyed on the same configuration would
be two things to keep in step. The two tables answer different questions about the same
declared class — what MIME type it implies, and what is actually on the wire — and **their
key sets deliberately differ**. A schema-registry serializer has no MIME string anyone
registered, so it appears in `format_from` and not in `values`: it stamps no media and
answers rung 3 instead, which is the more honest of the two answers. The reverse also
holds. Where a module both exposes and calls one identity the two rows stand apart (F5
§6.1, W27), each covered by the rules for its own direction — and where their configured
classes mean different formats, that is a real disagreement about one wire, recorded as a
`format_conflict` rather than resolved.

**`parse_calls` — read by the payload-binding pass, not by the ladder.** It says which
payload parameter types mean *this channel carries the wire's bytes* and which calls turn
those bytes into a typed payload:

```yaml
parse_calls:
  bytes_payloads: [java.lang.String, "byte[]"]
  calls:
    - owner_hierarchy:
        - com.google.protobuf.MessageOrBuilder
        - com.google.protobuf.GeneratedMessage
        - com.google.protobuf.GeneratedMessageV3
        - com.google.protobuf.GeneratedMessageLite
      method: parseFrom
      bytes_arg: 0
      payload_from: receiver_owner
    - { owner: com.fasterxml.jackson.databind.ObjectMapper, method: readValue,
        bytes_arg: 0, payload_from: class_arg, class_arg: 1 }
    - { owner: tools.jackson.databind.ObjectMapper, method: readValue,
        bytes_arg: 0, payload_from: class_arg, class_arg: 1 }
    - { owner: tools.jackson.databind.json.JsonMapper, method: readValue,
        bytes_arg: 0, payload_from: class_arg, class_arg: 1 }
    - { owner: org.apache.avro.specific.SpecificDatumReader, method: "<init>",
        payload_from: class_arg, class_arg: 0 }
```

An entry names **exactly one** of `owner` (identity) or `owner_hierarchy` (ancestry),
a `method`, and a `payload_from` of `receiver_owner` (the parse whose receiver *is* the
payload type) or `class_arg` (the parse handed a class literal, with `class_arg` naming its
position). A malformed entry is refused at run start rather than silently matching nothing.

**Why protobuf matches through `MessageOrBuilder` and not through the `extends
GeneratedMessage` the hierarchy evidence elsewhere names.** A plain `extends` is **not in
the fact stream at all**: [D00](D00-fact-schema.md) §5a emits a `supertype` reference only
for a *generic* superclass, and a generated message's superclass is not generic. What the
facts do carry is the message's own `implements …OrBuilder`, and that interface's own
`extends MessageOrBuilder` — an interface chain, which §5a does record. So the marker that
actually joins is `MessageOrBuilder`, and it is listed first for that reason. The three
`GeneratedMessage*` spellings ride along for the case where a generic supertype does name
one (a generated *builder*'s does). The lite runtime reaches none of these and binds
nothing — silence, never a wrong payload type.

**The Avro entry ships inert, deliberately.** `SpecificDatumReader`'s constructor names the
payload type and nothing else: the bytes reach a separately built decoder, never that call.
It therefore declares **no `bytes_arg`**, and no rung can prove the channel's bytes reach
it, so it binds nothing today. It is declared because the entry is where the type will
already be the day a decoder-tracing rung exists — and because an entry that named a
`bytes_arg` it could not justify would bind a payload on the strength of being in the right
method.

---

## 2d. Addresses that live in configuration

Some frameworks put no destination in the code at all. A Spring Cloud Stream `Consumer<Order>`
bean named `handleOrder` reads a Kafka topic named nowhere in the source; the topic is under
`spring.cloud.stream.bindings.handleOrder-in-0.destination`. SmallRye's `@Incoming("orders")`
names a channel, not a topic — that is `mp.messaging.incoming.orders.topic`. MicroProfile's
`@RegisterRestClient(configKey="orders")` finds its URL under `orders/mp-rest/url`.

The pattern is constant: **the code carries a name, and configuration says what the name
means.** Configuration resolution is already a first-class pass, so what is missing is only
the vocabulary for the derivation. Three vocabularies read `resolved_config` this way:
`address_from_config`, below; `indexed` (§2, `config_join`), where the code carries NO name
and the configuration item is itself the declaration — Spring Cloud Gateway's property
routes; and `media_from_config` (end of this section), which stamps a
module's declared media types from the same source rather than an address. A catalog
declares the first:

```yaml
address_from_config:
  key: "spring.cloud.stream.bindings.{binding}.destination"
  binding:
    from: bean_name
    selected_by: spring.cloud.function.definition
    suffix:
      - { when: { implements: java.util.function.Consumer }, then: "-in-0", direction: inbound }
      - { when: { implements: java.util.function.Supplier }, then: "-out-0", direction: outbound }
      # A Function is both halves at once: its one entry derives TWO rows,
      # `-in-0` inbound and `-out-0` outbound, each through the same key template.
      # `direction` and `payload_arg` are read in PARALLEL with `then` — see the
      # `config_join` style (§2) for the as-implemented grammar.
      - { when: { implements: java.util.function.Function }, then: ["-in-0", "-out-0"],
          direction: [inbound, outbound], payload_arg: [0, 1] }
```

**A candidate bean is a method whose return type is, or implements, one of the declared
interfaces** — checked on the returned type through the `interfaces` facts the
`interface_implementation` style already reads ([D00](D00-fact-schema.md) §5a's
`implemented_interfaces` capability) — **and its bean name is the method's own name**,
Spring's own default, stated here so no later pass re-derives it.

**`selected_by` names a configuration key that narrows the candidate set**, read through
`resolved_config`: absent, every candidate binds — Spring's own default when
`spring.cloud.function.definition` is not set. A `definition` value containing `|`
composes two or more functions into one binding and is not decomposed here — the
vocabulary records the whole expression rather than guessing which function contributed
which half.

**Each `suffix` entry carries its own `direction`.** A `Consumer` is inbound, a `Supplier`
outbound; **a `Function` is both halves at once, and its one entry derives TWO rows** —
`-in-0` inbound and `-out-0` outbound, each built through the same key template — rather
than a single row whose direction cannot say which.

**Three layers, in order of authority.** The catalog rule is primary, because this is
framework knowledge and framework knowledge belongs in data — five rules written once beat
every user writing them per project. Where a rule exists but the resolved value is doubtful,
an LLM **verifies** the join and flags disagreement. Where no rule exists or the verification
disputes it, a human curation settles it at precedence 90.

**An LLM may verify this join; it must not be the sole source of it.** A destination is part
of a wire identity, so a wrong one does not produce a visibly odd field — it produces a
*confident link between two services that do not talk to each other*. Where an LLM is
nonetheless the only source, the endpoint carries `evidence: llm` and every link built on it
inherits that precedence and renders as unconfirmed.

**An unresolved address is not an absent endpoint.** If the key is missing from every
configuration source, the endpoint is still recorded with its address as the unresolved
expression. The coverage report names the DERIVATION — by its `catalog_id` and its
`handler`/`caller`, since the bean method exists even where its binding key does not — and
names a missing KEY only where some configuration file actually declared it: a key nobody
wrote leaves no `resolved_config` row to be missing FROM, so there is nothing for the
report to name it by (the no-channel boundary Task 7's review discovered, recorded in
[COVERAGE.md](../COVERAGE.md)). Dropping the row would make a partially-configured module
look like a module with fewer boundaries.

**`media_from_config` stamps declared media onto messaging endpoints from the same resolved
keys, rather than deriving an address:**

```yaml
media_from_config:
  rules:
    - { key: spring.kafka.producer.value-serializer,   fills: produces, on: { protocol: kafka, direction: outbound } }
    - { key: spring.kafka.consumer.value-deserializer, fills: consumes, on: { protocol: kafka, direction: inbound } }
  values:
    org.springframework.kafka.support.serializer.JsonSerializer: application/json
    org.apache.kafka.common.serialization.StringSerializer: text/plain
    org.apache.kafka.common.serialization.ByteArraySerializer: application/octet-stream
```

Each `rules` entry names a resolved config key, which of `consumes`/`produces`
([D01](D01-graph-schema.md) §3) it fills, and the `(protocol, direction)` pair of rows it
applies to; `values` maps the resolved class name to the MIME string it means — the
config-declared evidence kind [D01](D01-graph-schema.md) §3 already reserves a place for.

**A stamp lands only where every resolved environment agrees.** A serializer that differs
across environments leaves the column NULL with the disagreement recorded as a degrade —
[D01](D01-graph-schema.md)'s `consumes`/`produces` are single-valued, so a per-environment
split cannot be forced into one column without inventing an answer neither environment gave
alone. **A stamp never overwrites a non-NULL column** — the same first-writer discipline
every other media-declaring evidence kind already follows. **An unresolved or unknown
serializer class stamps nothing**: the class name still lands in `resolved_config`
regardless, which is what a later format-inference pass reads; a class absent from `values`
is a gap to grow the catalog from, not a guess.

**A second table sits beside `values` in this same block: `format_from`** — the same
configured classes answering the other question, *what is actually on the wire* rather
than *what MIME type this implies*. It is read by the format ladder's rung 3 and specified
in §2c above, here rather than in a block of its own because the `rules` above already say
which key holds a serializer and which rows it covers.

The engine that runs both `address_from_config` and `media_from_config` — `config_join`,
the eighth style — has its own full section in §2 above; this section specifies the
vocabulary the two jobs read, and §2 specifies what the engine does with it, including
the two separators (`selection_separator`, `composition_separator`) that give the list
and composition semantics described in prose here a spelling a second framework family
can override.

**Job 3, peer resolution, is a JOIN and never a write** — `resolved_peers`
(`resolve/passes/resolved_peers.py`, [D01](D01-graph-schema.md)): every client-side row's `peer`
and `path` expressions, substituted against `resolved_config` once per environment by the
one placeholder rule (§2i's delimiters, `default_separator` and `key_matching`). A literal
passes through as itself, and every placeholder is filled. A key with no value and no
default fails the whole expression with that key's own reason and detail. Endpoint rows are untouched, in
every environment.

---

## 2e. Nullability declarations

**Declared in the shape model, not in a catalog (§1b).** The block below is the
grammar; the shipped copies live in `catalogs/shape-models/json.yml` and `pydantic.yml`, and a
catalog reaches it with `shape_model:`. A catalog declaring one of its own is refused.

Which annotation means "may be null" is framework knowledge, so catalogs declare it and
[D00](D00-fact-schema.md) §5a's `nullable` flag is populated from it. Note the question: this
is about the **value**, not about whether the field must appear — those are separate flags in
D00 and separate keywords in every schema format:

```yaml
nullability:
  nullable:
    - org.jspecify.annotations.Nullable
    - org.springframework.lang.Nullable      # deprecated in Spring 7, still in compiled code
    - javax.annotation.Nullable
    - jakarta.annotation.Nullable
    - org.jetbrains.annotations.Nullable
    - androidx.annotation.Nullable
  not_null:
    - org.jspecify.annotations.NonNull
    - org.springframework.lang.NonNull
    - org.jetbrains.annotations.NotNull
  scope:
    - { annotation: org.jspecify.annotations.NullMarked, means: not_null_by_default }
```

**Several of these coexist in one codebase.** A module compiled over a decade may carry the
JetBrains annotations in old code, Spring's in middle-aged code, and JSpecify in new code, all
reaching the same shape. A catalog listing one of them falls back to the language default for
the rest — for Java that is `nullable` at `resolution: partial`, which is a weaker claim than
an annotated field and is recorded as one.

**Bean Validation's `@NotNull` does not belong in this list.** It constrains a value at
validation time and says nothing about whether the field may be omitted from the payload, so
it is a presence-adjacent rule, not a type one. Putting it here would make every validated
field look non-nullable in its type.

**`NullMarked` is a scope, not a field marker.** JSpecify's default-non-null applies to a
package or class, so a field with *no* annotation inside a `@NullMarked` scope is `not_null` —
the absence carries meaning, and only a declared scope rule recovers it.

**Two facts about reading these that [M03](M03-scanner.md) has to face.** JSpecify is
`TYPE_USE` with `RUNTIME` retention, so it lands in `RuntimeVisibleTypeAnnotations`. And the
older annotations are mostly `CLASS`-retention, landing in the *Invisible* attribute
instead. Neither table can be skipped — the scanner reads both.

---

## 2f. Serialisation naming

**Declared in the shape model, not in a catalog (§1b).** The block below is the
grammar; the shipped copies live in `catalogs/shape-models/json.yml` and `pydantic.yml`, and a
catalog reaches it with `shape_model:`. A catalog declaring one of its own is refused.

`shape_fields.wire_name` is the identity ([D01](D01-graph-schema.md) §5), and a source field
name is not it: `customerId` reaches the wire as `customer_id` under a snake-case strategy, or
as whatever `@JsonProperty` says. Which annotation carries the name, and what happens when
none does, is framework knowledge:

```yaml
serialization:
  name_from:
    - { annotation: com.fasterxml.jackson.annotation.JsonProperty, arg: value }
  ignore:
    - com.fasterxml.jackson.annotation.JsonIgnore
  default_strategy: as_declared      # as_declared | snake_case | kebab_case | upper_camel
  accessors:                         # optional; which methods name a property
    - { prefix: get }
    - { prefix: is, wire_type: boolean }
```

**`accessors` is read only where a type's fields describe nothing.** Fields come first
and keep every shape that already had one; the accessors answer the types whose wire
contract is not in their fields at all. An **interface** is the whole case: it declares
no fields, so `Page<T>` and `Slice<T>` — the most common paginated Spring response —
expanded to a zero-field shape however well the type was reached.

**A prefix may constrain the return's `wire_type`.** `is` names a property only on a
boolean, which is jackson-databind's own `findNameForIsGetter`; without the constraint
`isoCode(): String` becomes a field called `oCode`. The name is then Jackson's
`legacyManglePropertyName`: a bare `get()` names nothing, and the leading run of capitals
is lowercased whole before the remainder is appended (`getURL` → `url`, `getURLValue` →
`urlvalue`).

**Only public, non-static, non-synthetic, zero-argument methods that reach a wire type.**
Each clause drops something a looser rule would publish as a wire field: a private
accessor, a static one, a bridge method javac generated, `getScaled(String)` — and, for
the last clause, `void getNothing()` and `Void getNothing()`, both of which reach no wire
type at all. That last test is on the projected `wire_type` rather than on the return's
presence or its name: the scanner always writes a `returns` reference, so "the key is
absent" never described void, and "the symbol is `void#`" would have missed
`java.lang.Void`.

`hasNext()` and `nextPageable()` are dropped too, but by the PREFIX rule above rather than
by any clause here — both are public, non-static, non-synthetic, zero-argument and return
a value. This paragraph used to name them as its own examples, which credited the wrong
rule with the work.

**Accessors are collected across the scanned ancestry**, in JVMS 5.4.3.3's order, with
the first declaration of a property name winning. `Page` declares only `getTotalPages`
and `getTotalElements`; `getContent()` — the accessor the payload travels in — is on
`Slice`. Reading only the named type would publish a paged response whose metadata is
present and whose content is missing.

**Substitution is by variable name across that ancestry**, so `Page<T> extends Slice<T>`
binds `getContent(): List<T>` to the argument `Page` was given. A hierarchy that renames
the variable leaves the field holding an unbound one, which names no type: the field is
undescribed and the shape stays open, which is the answer it had before this existed.

**`default_strategy` is a declaration, not an observation.** A module may configure a strategy
globally, in which case the value the catalog states is a default that configuration overrides
— so a `wire_name` derived from the default carries `evidence: declared`, while one from an
explicit annotation carries the evidence of the code that declared it. Comparing a declared
name against an observed one is how a matcher reports agreement it has not established
(§2c).

**A field the catalog says to ignore produces no `shape_field` at all.** It is absent from the
wire, and a shape carrying it would fail DR-5's directional comparison against a peer that
correctly omits it.

### Naming read off calls (plan 2026-11-08-python-fastapi-inbound N12, N13)

A serialiser that names a field by the call that made its class-body value (pydantic's
`price: Decimal = Field(alias="Price")`) is declared with these keys, all in
`catalogs/shape-models/pydantic.yml`; `shapes/model_naming.py` and `shapes/model_fields.py` read
them and know no serialiser by name. The field's class-body value is read through the value walk
(`values.producer_paths`), so a helper returning the call is followed; one read per field with
a value, one configuration fold per class, each kept for the pass.

```yaml
serialization:
  name_from:                 # the OUTPUT name: the first written on the call
    - { fqn: pydantic.fields.Field, arg: { keyword: serialization_alias } }
    - { fqn: pydantic.fields.Field, arg: { keyword: alias } }
  input_name_from:           # N13: the name a request is read under, the first written
    - { fqn: pydantic.fields.Field, arg: { keyword: validation_alias } }
    - { fqn: pydantic.fields.Field, arg: { keyword: alias } }
  alias_priority: { fqn: pydantic.fields.Field, arg: { keyword: alias_priority }, equals: 1 }
  name_generator:
    config_field: model_config                       # the class-body name holding the config
    arg: { keyword: alias_generator }
    by_name: [{ keyword: populate_by_name }, { keyword: validate_by_name }]
    functions:                                        # each with the probe that read it
      - { fqn: pydantic.alias_generators.to_camel, strategy: camel, by: <probe> }
  required: no_default
  defaults:                  # where a call making the value writes a default
    - { fqn: pydantic.fields.Field, default_arg: [{ arg: 0, keyword: default }, { keyword: default_factory }],
        required_when: { arg: { arg: 0, keyword: default }, equals: builtins.Ellipsis } }
  private_prefix: "_"
```

- **`name_from` with `fqn`**, the call's own name (beside the `annotation` form): the output name is the first entry
  written on the call the value ended at, else the generator's name for the field, else the
  name. **`input_name_from`**: the input name, likewise. **The naming calls in the field's
  `Annotated` metadata** (its `annotation_value`, D00 §5a) are read too, as pydantic merges them
  (`FieldInfo.from_annotated_attribute`, task 9 review M1): the metadata's calls in written
  order, then the value's, each overriding only what it writes (`alias` writing both names); a
  plain value is the default. A literal `alias_priority` that
  `equals` the stated number lets the generator replace both.
- **`name_generator`**: the object the class's `config_field` holds, whatever class makes
  it, merged over its
  written bases in written order, the last base winning, then the class's own (ruling R2,
  pydantic's `ConfigWrapper.for_model`, not the C3 order). A field takes the first generator
  set on its way from the model to the class declaring it (an inherited field keeps the alias a
  parent's generator gave it where the model sets `None`). `functions` maps a function to a
  strategy word: `camel` and `pascal` are pydantic's `to_camel` and `to_pascal` exactly, and
  `humps_camelize` is pyhumps 3.8's `humps.main.camelize` exactly (`humps_camelize.md`; user
  approval 2026-11-09, plan 2 final review M2: it differs from `to_camel` on `is_2fa_enabled`,
  `HTTP_code` and `ID`). **A generator no entry names is not
  guessed at**: the fields it names get `wire_name` NULL at `unresolved`, and the shape is open
  (§2g's rule). A `by_name` argument written `True` makes a renamed field accept its own name too.
- **`required: no_default`** (the one rule): a field is required where it writes no default (a
  bare `x: int = ...` writes none, as `required_when` says; re-review R2-3),
  read by `defaults` on each naming call in merge order (a call its `required_when` holds for
  writes none). **A default not read is not a default** (task 9 review M2): a value made by
  a call that is no naming call (sqlmodel's own `Field`, a helper the walk does not see into), or
  a default argument in an unpacked `*args`/`**kwargs`, leaves `required` unread: the row
  publishes `required` NULL (unknown) at `partial`, never a guess (ruled 2026-11-09). A field
  with no value at all is required. A `TypedDict` key the
  language marks not required (`modifiers.not_required`, D00 §5a) is not required whatever the
  model says. Without the key, `required` keeps the wrapper rule (`optional` wrapper).
- **`private_prefix`**: a name starting with it is no field.
- **`excluded_when: {arg: <reference>, equals: <value>}`** (task 9 review M4, ruled 2026-11-09):
  the naming-call option that drops a field from OUTPUT (pydantic's `exclude=True`), merged as
  names are. The field leaves a shape only output reaches, stays in one only input reaches,
  and stays at `partial` in one both reach or whose direction is not known, since one shape
  holds both directions (N13 B). An option written as no literal leaves the field at
  `partial`. **Every source of a shape counts** (task 9 re-review R2-1, R2-5), read before
  any shape is expanded: each endpoint column by the row's direction (an inbound row reads
  its request and writes its response, an outbound row the reverse, a `both` row each both
  ways), through the column's `item` chain and every field of a body assembled from several
  parameters (`fields`), and every payload a parse binds (`parse_calls`, read on input).
- **`serializers: [<method>, …]` and `serializer_names_when: {arg, equals}`** (plan 3 N4,
  approved 2026-11-17; R14): a body argument that is a call to one of these methods on a model
  (`json=order.model_dump(by_alias=True)`) carries the RECEIVER's shape, the dict or text the
  model's serialiser writes. `serializer_names_when` says when those calls write the shape's
  WIRE names: the named argument must be written with that value
  (`model_dump()` without `by_alias=True` writes the fields' own names, measured on the fixture's
  `OrderIn`, so naming the wire alias there would be a lie). Where it does not hold the body is
  not described (no shape), never named by a guess. Both keys are optional;
  `serializer_names_when` is refused without `serializers`. The receiver's written type is read
  as a parameter's is (OI-428).
- **`open_when: {arg: <reference>, equals: <value>}`** (task 9c, approved 2026-11-09):
  the configuration argument (read off `name_generator`'s configuration, merged as the
  generator is, the last class writing it winning) whose literal lets a model take keys
  no field declares (pydantic's `extra='allow'`). Such a shape is open. So is one whose argument
  is written as no literal, or whose configuration is not read: it may be that one. A class body's dict display with text keys is
  read as the `dict(...)` it builds (the scanner writes it so).
- **`output_fields: [{decorator, name_from?, absent_when?}]`** (task 9c): a method carrying the
  decorator is a field written on OUTPUT and never read (pydantic's `@computed_field`), typed
  by what the method returns. Its name is `name_from` written as a literal, else the
  generator's name for the method's, else the method's; it is required unless `absent_when`
  is written. It is no field of a shape only input reaches, a field of one only output
  reaches, and `partial` in one both reach or whose direction is not known (N13 B). The
  decorator is read off the value the class body writes the method's name (D00 §5a), or off
  the header's `methods` for a library class.
- **`output_open_when: [{decorator} | {method, also_input?, except_declared_by?}]`** (task 9c):
  what builds a model's output from something other than its fields. A method on the model's
  way up carrying the decorator (`@model_serializer`) opens a shape output reaches. For a
  `method` entry, the nearest declaration of that method on the way up opens it, unless it is
  the one `except_declared_by` declares (the base's default, which the framework does not
  call); `also_input` opens a shape input reaches too. What the method does is not read.
- **A library base's fields** (task 9c): a base read from a type header whose class body was
  read (D00 §5 `type_header`) contributes its fields as a scanned class does, read by the same
  reader off the same kind of facts, and no longer opens the shape
  (`reaches_an_unscanned_SUPERCLASS`). A base with no header, or a header whose body was not
  read, keeps the shape open: under the `c3` lookup (D00 §5 `module.lookup`) EVERY written
  base at any depth counts, since each one's fields are the subclass's (review M1); under the
  JVM's, only the superclass chain.
- **Class-statement keywords** (review C1): a class's `keywords` (D00 §5a) are read as a
  further configuration call, merged after the class's own `config_field` value, which
  pydantic's `ConfigWrapper.for_model` does (`pydantic_field_sets.md` §13): `class A(BaseModel,
  extra='allow')` is open, and its `alias_generator=` names its fields.
- **A name only a never-running arm declares** (`if TYPE_CHECKING:`, D00 §5a
  `modifiers.never_runs`) is no field, as a `ClassVar` is none.
- **A field read under another name** (task 9c): a field whose input name differs from its
  published (output) name, or whose input name is not read (`AliasChoices`), leaves the shape's
  input field set described under names a request does not send, so a shape input reaches (or
  whose direction is not known) is open; one only output reaches is not. The field itself stays
  `partial`, as below.
- **Resolution (N13 option B).** One shape per type, under the output names. A field whose
  accepted input names differ from its output name is `partial`: a `validation_alias`, a
  `serialization_alias` beside another input name, `by_name` on a renamed field. So is one whose
  names the code does not let us read: an argument written as no literal (an `AliasChoices`,
  an `alias_priority` from a call), an unpacked `**kwargs` at the call (mealie's
  `UpdatedAtField`), a configuration not read, two paths that disagree. The field's resolution is
  the weaker of this and its nullability's.

---

## 2g. Types with a known wire form

**Declared in the shape model, not in a catalog (§1b).** The block below is the
grammar; the shipped copies live in `catalogs/shape-models/json.yml` and `pydantic.yml`, and a
catalog reaches it with `shape_model:`. A catalog declaring one of its own is refused.

Some types are objects in code and something else entirely on the wire. `java.time.Instant`
is an ISO-8601 string; `java.math.BigDecimal` is a number; `google.protobuf.Timestamp` has
`seconds` and `nanos` fields and serialises to an RFC-3339 string. **Expanding them
structurally produces a shape no payload can match** — `BigDecimal` would contribute
`intVal`, `scale`, `intCompact` and `precision`, none of which exists on the wire.

Which types these are is **serialiser knowledge, not language knowledge**: `Instant` is an ISO
string under Jackson's `JavaTimeModule`, epoch millis without it, and whatever a custom
serialiser says. So a catalog declares them:

```yaml
known_types:
  - { type: java.time.Instant,           wire: string, format: date-time }
  - { type: java.time.LocalDate,         wire: string, format: date }
  - { type: java.math.BigDecimal,        wire: number }
  - { type: java.util.UUID,              wire: string, format: uuid }
  - { type: google.protobuf.Timestamp,   wire: string, format: date-time }
  - { type: google.protobuf.StringValue, wire: string, nullable: true }
```

This is the boundary against the extractor's own projection (§D1 of the Phase 2A plan): the
extractor converts what the **language** leaves no choice about — primitives, their boxes,
`String`, arrays, collections. A catalog converts what the **serialiser** decides.

**Optional keys on an entry:** `format` (`null` writes no format, the Python projection's
spelling of none), `nullable`, and `by`, the probe that read the entry. **A collection entry**
(`wire: array` or `map`) holds what its reference's last argument describes, as a scanned
collection does: the Python projection's collections are mirrored in `pydantic.yml` for a type
form read as a bare symbol (`response_model=list[Order]`, §2's response rule), and
`tests/architecture/test_known_types_mirror_the_projection.py` holds the mirror to
`typing_rules._WIRE_TYPES`.

**A sequence holding several types by position** (`tuple[int, str]`) has no one item type: no
`item` is published and its owner is open. A `map`'s item is its last argument, as before.

**A third-party type with no entry here is not guessed at.** Expansion stops, the shape is
marked open, the type reference is kept, and [M04](M04-resolver.md) reports the type that
stopped it — so the catalog grows from observation rather than from a structural guess about
what looks "simple".

---

## 2j. What a call reaches — `terminals`

**A top-level, optional block** (F7 §8.2, W30). It answers [D00](D00-fact-schema.md) §4's
`terminal_kind` for a call whose callee's body this workspace did not read, and it exists
because that set had no producer for two phases for a reason D00 states plainly: *a
data-access call is `persistence` only to something that knows the callee is one.* This is
where that knowledge is written down.

```yaml
terminals:
  - { owner: jakarta.persistence.EntityManager, kind: persistence, target: database }
  - { supertype: [org.springframework.data.jpa.repository.JpaRepository],
      kind: persistence, target: database }
  - { scanned_by: org.mybatis.spring.annotation.MapperScan, packages_from: value,
      kind: persistence, target: database }
```

`kind` is a member of D00's `terminal_kind` set; `target` is `persistence`'s own sub-field
(`database`, `cache`, `file`) and is omitted for every other kind. Each rule names exactly
one of three ways to recognise the callee, and **each exists because a real framework needs
it** — measured on three repositories before any of them was written:

- **`owner`** — the call lands on the library type itself. `EntityManager` is 82 of
  `spring-petclinic-rest`'s 102 classified terminals; `RedisTemplate` is 41 of
  `mall-admin`'s 240 and is the rule whose `target` is `cache` rather than `database`.
- **`supertype`** — the owner implements a declared type, read from the
  `superclasses`/`implementations` FACTS in JVMS 5.4.3.3 order — **not** from the
  `type_hierarchy` table, which the same pass writes after the edges, so reading it there
  returned nothing at all. `jhipster-sample-app`'s repositories are its own interfaces
  carrying no annotation; the class file says they implement `JpaRepository`, 68 of that
  corpus's 70. **The match is transitive but stops at the first unscanned type**, so a
  catalog must name the level a USER extends: naming only Spring Data's base `Repository`
  classified ZERO, because a framework's own interface has no facts here and the walk
  never sees what it extends.
- **`scanned_by`** — an annotation names PACKAGES and every type inside them qualifies.
  `mall-admin`'s MyBatis mappers carry no annotation; `@MapperScan({"com.macro.mall.
  mapper"})` on a config class is how MyBatis registers them, and that is 199 terminals.
  `packages_from` names the attribute holding the list and defaults to `value`. A package
  matches its own subpackages and never a sibling whose name merely shares a prefix.

**None of the three is a name match, deliberately.** `*Mapper` and `*Repository` are naming
conventions and §8.1 forbids a rule weaker than the one the framework applies: matching by
name would claim every unrelated type ending that way, and miss every one named otherwise.

**Routes are tried owner, then supertype, then scanned package** — most specific first, so
a catalog can name one type out of a scanned package and have that win.

**Where it lives.** On the family's base catalog, the rule `config_model` already follows:
a terminals-only file cannot be a catalog (`style` and `matches` are required and it
declares no boundary), and every catalog is loaded regardless of gating, so the rules reach
every module.

---

## 2h. Type carriers and call wrappers

Two more argument-resolution declarations, both read through the `instance` argument kind
([D00](D00-fact-schema.md) §5) — the concrete type a `NEW` or constructor call produced at
the call site, never the declared parameter type:

```yaml
type_carriers: [org.springframework.core.ParameterizedTypeReference]

call_wrappers:
  - { type: org.springframework.http.HttpEntity, payload_ctor_arg: 0 }
```

**`type_carriers` names a supertype whose own generic argument is the payload** — a
different shape from §2a's `wrappers`, which name an envelope a payload sits *inside*.
`new ParameterizedTypeReference<List<OrderView>>() {}` is an anonymous subclass, and the
generic supertype reference [D00](D00-fact-schema.md) §5a's class symbol fact carries is
exactly what names `List<OrderView>` back out. When a response or request `instance`
argument's type subtypes a declared `type_carrier`, the engine resolves the payload through
that supertype reference instead of through the declared parameter type — the same
array-of-shape descriptor already built for a directly-typed response, reached one hop
later. "PTR" is named here, in the catalog, and never in the engine.

**`call_wrappers` names a constructor argument that holds the real payload.**
`new HttpEntity<>(orderRequest)` is itself a `call_site` fact — a constructor invoke — and
the outer call's `instance` argument that names `HttpEntity` carries a `source` id pointing
at that constructor's `receiver` ([D00](D00-fact-schema.md) §5) — the constructed value's
own id, shared by both facts. Not its `result`: `<init>` returns void, so a constructor
call site's `result` is `null` by construction and could never carry the join.
`payload_ctor_arg: 0` tells the engine which of the constructor's own `arguments` is the
payload; the engine follows exactly that one hop and stops. Beyond one hop, or where no
`call_wrappers` entry matches
the `instance` type, the body stays `unresolved` — an envelope Sextant does not know is not
one worth guessing through. Every `call_wrappers` entry is also hoisted into §1f's identity
table, as the wrapper type's `<init>` with that argument: one spelling along, the same
three fields.

---

## 2i. The configuration model

Which files matter, in what order, and what a placeholder means is framework knowledge
too — Spring's own layering of `application.yml` over `bootstrap.yml`, its own profile
spellings, its own `${key:default}` grammar — so it is catalog data, read by
[M04](M04-resolver.md)'s pass 2 ([D01](D01-graph-schema.md)) rather than assumed by the
engine. **The model is a new top-level, optional catalog block, one per framework family.**
Spring's ships in 2F:

```yaml
config_model:
  sources:                      # precedence order, lowest first
    - { pattern: "bootstrap{-profile}.properties" }
    - { pattern: "bootstrap{-profile}.yml" }
    - { pattern: "application{-profile}.properties" }
    - { pattern: "application{-profile}.yml" }
  profiles:
    from_filename: "{-profile}"
    from_document_key: spring.config.activate.on-profile
    default_profile: default
    active_keys: [spring.profiles.active]     # the profiles an environment has ACTIVE
    include_keys: [spring.profiles.include]   # active beside them
    default_keys: [spring.profiles.default]   # active only where no profile is
    group_prefix: spring.profiles.group       # `<prefix>.<name>`: active wherever `<name>` is
    by: scripts/probes/cp45_active_profiles.md
  placeholders:
    open: "${"
    close: "}"
    nest: "{"                      # the opener counted for depth (CP-48 row 2)
    default_separator: ":"
    by: scripts/probes/cp48_placeholder_nesting.md
  key_matching: relaxed          # relaxed | exact
```

**`sources` is precedence order, lowest first** — a later source in the list, and a
profile variant of any source, both win over what came before. Each entry's `pattern` is
matched against files under the module's resource roots; a module missing a listed source
simply contributes nothing from it. WITHIN one source, precedence is three tiers, lowest
first — an unlocked base document, a document of that same base file activated by
`from_document_key`, then a separate profile-variant FILE named by the filename marker —
so an inline activated document never outranks a same-profile variant file, Spring's own
real resource order.

**Profile spelling is a closed three-mechanism vocabulary** — `from_filename`,
`from_document_key`, and `from_key_prefix` (reserved for Quarkus's `%dev.` prefix style,
documented now, unimplemented until a Quarkus catalog exists). **The filename marker
generalizes: a `{profile}` (or `{-profile}`) placeholder may sit ANYWHERE in a source
pattern** — `application{-profile}.yml` for Spring, `{profile}.json` for a node-config
layout whose whole filename is the profile — with the empty match naming the base file.
No regex-in-YAML anywhere; the placeholder grammar is delimiters plus a default separator,
which covers every surveyed ecosystem.

**`active_keys`, `include_keys` and `default_keys` name the configuration keys that decide
which profiles are ACTIVE in an environment** (conditional-beans, ruled 2026-10-22; `by:` is
CP-45, which read the three names and the rule for them off the Spring jars). The environments
stay the profile FILES the sources declare; these keys say which profiles each has active, for
a `@Profile` condition to be judged against: in the base environment the literal profiles of
`active_keys` and `include_keys` (else `default_keys`', else `default_profile`); in a profile
file's environment `p`, `p` and the included ones — a profile named only in the base's active
list is `unresolved` there, since the activation selecting `p` replaces or extends the list —
and a value that is a placeholder nothing fills leaves every profile it could name
`unresolved`, with the placeholder in the reason. Only the base configuration sets these keys
(CP-45 row 7), so only the base's resolved values are read. A value is a comma-separated list,
whitespace removed, or a list flattened to `key[0]`, `key[1]`; the exact key is matched, not a
relaxed spelling. **`group_prefix` names the profile groups** (CP-45 row 8, `expandProfiles`):
the base's `<group_prefix>.<name>`, a list read the same way, makes its profiles active wherever
`<name>` is, `<name>` staying active itself — transitively, each profile expanded once, so a
cycle ends — and a member takes the certainty of the profile activating it (active, or
`unresolved` with the reason naming the group). A model with no `active_keys` leaves each
environment's active profile its file's name alone.

**`placeholders` declares the open/close delimiters, the opener counted for nesting and the
default-value separator** a `${key:default}` expression resolves through — nothing more
(`by:` is CP-48, which read Spring's rule off `PlaceholderParser`). A placeholder ends at the
closer that BALANCES it, each `nest` passed on the way raising the depth: Spring counts the
closer's partner `{`, not the whole `${`, so a bare brace inside a placeholder nests too.
`nest` defaults to `open`. An opener with no closer is text, and the scan resumes after it.
The key is the text before the first separator (a placeholder there resolved first), the
default all that follows; where the key resolves to nothing the default is resolved in turn
through the same lookup, so `${a:${b}}` is `b`'s value — a cycle through it still a cycle. No
escaping rules live here (CP-48 row 10 records Spring's, not modelled); delimiters and one
separator are what every surveyed placeholder grammar reduces to.

**`sources` may name a file the CODE names — `{arg: {keyword: env_file}}`** (plan 3 Task 4, N3).
The entry is one unprofiled source whose file is the string (or tuple of strings, the later
overriding the earlier) written as argument `env_file` of a config call whose RESULT a
`model_config` class-body field holds (`settings_form`, below); its rows are the `default`
environment. A new analyze step (`stages/named_config_files.py`, after the scan and before the
read loop) reads only the files so named, inside the module and nowhere else; application code
opens no file (ports). The file is read by a dotenv reader selected by name
(`ingress/read/dotenv.py`, python-dotenv 1.2.4's syntax and `${NAME}` / `${NAME:-default}`
expansion, probe `pydantic_settings_rules.md`). The built-in ignore rules still apply to a named
file except the two dotenv patterns (`.env`, `.env.*`): `secrets/app.env` is refused, and a user
`.sextantignore` is honoured (`IgnoreRules.matches_beyond_dotenv`). The file name is
resolved against the module root (pydantic-settings resolves it against the process working
directory, so the two agree only where the service runs from its module root). A name written through a
variable is read by nobody; the field that reads it is `external` and `resolved_peers` names the
expression in `unresolved_detail`. A file listed in `sources` by `arg` is the only
source of a **declaration-only catalog** (§1): `pydantic-settings.yml` has no `style`.

**`sources` may name the MODULES that hold a setting — `{from_module_holding: <word>}`**
(ruling R3 of 2026-11-25, design note approved 2026-11-25). `<word>` is a word of `matches`
that a catalog names a setting with (`root_setting`; `django.yml` writes `root_setting:
ROOT_URLCONF`). Each module that holds that setting is a source, and **its dotted module name is
the environment** (`weblate.settings_docker`), as a profile file's name is one on the JVM. A
module holds a name it writes and a name a `from m import *` gives it (D00 §5). Every name such
a module holds is a key: `resolve/passes/settings_modules.py` (after the call edges, before the
engines) writes one `resolved_config` row per name per settings module, and an `external` row
("`K` is not set") where another settings module holds a name this one does not, as a profile
gets. The value is the value walk's answer at the module's own name: a written literal is its
text (`False`, `5`), a read of the process environment its expression
(`${WEBLATE_DEBUG:-False}`), the repository's statement and never the deployed value. A name
with no one value has a reason of the general list and a detail: several values (a list, a
write under a test), a class or function reference, `None` and an empty list are
`not_readable`; a value the walk did not read keeps the walk's reason. The form matches no
file, so the file pass skips it; a value that is no word is a `CatalogError`. It is written in
`pydantic-settings.yml`, the Python family's one config model (`config_model_of` takes one
model per module), and the setting's name stays in the catalog that owns it. A module with no
such setting (Flask, FastAPI, a reusable Django app) gets no row from it and stays `default`.
**Which of those modules are environments (ruled 2026-11-26, D3).** A settings module that
another settings module takes a name of (`from .base import *`) is a building block and no
environment, unless code starts a process with it. The start is a stated environment read
(§1f `environment_reads`) of a key the model's `profiles.active_keys` names, with the module's
dotted name as its written default: `os.environ.setdefault("DJANGO_SETTINGS_MODULE",
"bookwyrm.settings")`. `active_keys` has the role it has for Spring (`spring.profiles.active`):
the key that selects which settings a process has. Measured: zulip `zproject.computed_settings`
is no environment (`zproject.settings` builds on it, nothing starts it); bookwyrm keeps both
(`celerywyrm.settings` builds on `bookwyrm.settings`, which `manage.py` starts). A model with
no `active_keys` keeps every module. Stated limit: a start written `os.environ[key] = module`
is not read (zulip, 3 scripts, each for a module `manage.py` starts too).

**Test settings are no environment (ruled 2026-11-26).** The module the test tool's settings
file names with a key of `active_keys` (`DJANGO_SETTINGS_MODULE = weblate.settings_test` under
`[tool.pytest.ini_options]`) is test settings where it builds on another settings module:
only the tests select it, so it is test code, no environment and no builder, and a start with
it (weblate's `scripts/benchmark-search.py`) keeps nothing. A named module that builds on no
other is the one the deployment runs too (bookwyrm's `pytest.ini` names `bookwyrm.settings`).
The settings file reaches the resolve as facts: `ingress/read/pytest_settings.py` reads the
file pytest would choose at the module's root (claimed by name, as a dotenv file is) into a
document of language `pytest`, one config entry per setting written as one text; no source
matches that language, so it gives no `resolved_config` row. The test settings module and
the script are still scanned (ruled "B"): their own call edges stay in the data. Stated
limits: the settings file is looked for at the module's root only; a development module the
pytest settings name, that builds on a base and that `manage.py` starts too, is read as test
settings (0 of 4 projects); `addopts = --ds=...` is not read.

**`key_names: upper_case`** on that source (ruled 2026-11-26) says which names are keys: only
a name that is upper case by the language's own test (`str.isupper`), which is Django's rule
(`Settings.__init__`: `if setting.isupper()`). A helper name the module holds
(`default_loaders = [...]`) is then no key and gets no row. `upper_case` is the one value;
another value, or the word on a source that is no `from_module_holding`, is a `CatalogError`.
Absent: every name is a key.
Stated limits: OI-554 (a template module is an environment; a module the repository does not
ship is none; which module a process selects is not read), OI-568, OI-569.

**`settings_form` — how a settings class names the key each field is read from** (plan 3 Task 5,
N2, R24; one block, in `pydantic-settings.yml`, read by the value walk's settings rung,
`resolve/base/settings_fields.py`). Its keys:

```yaml
settings_form:
  config_field: model_config                    # the class-body field holding the configuration
  supertype: pydantic_settings.main.BaseSettings   # a settings class has it in its lookup order
  prefix: { keyword: env_prefix }
  target: { keyword: env_prefix_target, default: variable, name: [variable, all], alias: [alias, all] }
  name_from: [validation_alias, alias, name]    # first present; `name` is the field's own name
  case_insensitive: { default: true, unless: { arg: { keyword: case_sensitive }, equals: true } }
```

A class whose C3 lookup order reaches `supertype` is a settings class; its configuration is the
object `config_field` holds, merged over its bases with the class itself winning
(pydantic's own merge). A field's key is the first name `name_from` finds (a keyword of the call
that made the field's class-body value, or the reserved entry `name`), with the `prefix`
prefix where `target` says the chosen name takes it (`target.name` lists the values under which
the declared name is prefixed, `target.alias` those under which an alias is; the default
`variable` prefixes names only, as the probe measured), upper-cased unless `case_insensitive`
is switched off. **A rule written as no literal leaves the key unknown** (R4): the field is
`unresolved`, never a guessed key. The field's class-body literal is rendered into the
expression `${KEY:-default}` through the model's `placeholders.default_separator` (R25) and is
the value only where nothing the deployment sets says otherwise: `resolved_peers` answers per
environment. A Python instance field takes no class-body default in the plain value walk (OI-447);
the rung is the only place a default is read. Read for a module whose config model carries a
`settings_form`; cost measured 0.087 s per read (GUIDELINES section 8.7).

**`key_matching` is a closed two-value set governing how a `config_entry`'s normalized
`key_path` ([D00](D00-fact-schema.md) §5c) is compared against a catalog-declared key
template.** `relaxed` tolerates Spring's own RELAXED binding — kebab-case, camelCase and
`ENV_VAR` style all matching one canonical key; `exact` requires a literal match. A
catalog declares which its framework uses; the pass never guesses. It governs LOOKUPS
only — a `${...}` reference, and later a catalog's own key-template join — never the
layering merge itself, which always keys on a `config_entry`'s own exact `key_path`:
relaxed binding is Spring's own binding-time concept, not a file-reading one, so two
different spellings in config files stay two different keys at merge time regardless.

**`remote_prefixes` is an optional list of literal string prefixes** naming a
config-server or `spring.config.import`-shaped value — Spring's own model declares
`["configserver:", "optional:configserver:"]`. The pass checks a key's WINNING raw
value (before any placeholder substitution — an import URL is a literal, never itself a
`${...}` reference) against this list; a match resolves [D01](D01-graph-schema.md)'s
`external` reason (its detail names the matched prefix) rather than a value the pass could
never truthfully read from files alone. A model declaring no `remote_prefixes` simply never
emits it.

---

## 2j. Field sources — the imperative address ladder

An address is as often fed to a client imperatively — a field, a constructor parameter, a
bound properties object — as written at the call site. Which annotations carry
configuration onto those is framework knowledge, so it is catalog data too: an OPTIONAL
`matches`-level block on any client catalog, read by the shared argument ladder that
`single_call` and `fluent` both use (2F design §4).

```yaml
matches:
  field_sources:
    value_annotation: org.springframework.beans.factory.annotation.Value
    properties_annotation: org.springframework.boot.context.properties.ConfigurationProperties
    prefix_from: prefix
    getter_prefixes: [get, is]
```

**A catalog declaring no `field_sources` never consults the ladder at all** — its rows are
exactly what they were without it. Where one does, an address argument the scanner read as
a `field` ([D00](D00-fact-schema.md) §5) climbs four rungs, in order:

1. the field's own `value_annotation` expression, returned verbatim;
2. the constructor parameter the field was assigned from
   ([D00](D00-fact-schema.md) §5's `field_write`) and ITS own `value_annotation`
   expression — a parameter's annotations live only inside the constructor's signature,
   never as an annotation fact of their own;
   - **2a. the enclosing declaration's OWN parameter**, where the address argument IS that
     parameter passed straight through ([D00](D00-fact-schema.md) §5's `parameter` kind):
     rung 2's terminal read, reached without the field. An injected value assigned to a
     field and an injected value handed straight to a configuring call are the same
     declaration, and only the second carries no `field_write` to follow. Bare parameter
     references only — a value merged from a parameter and anything else reads
     `unresolved`, which is the honest answer and not a case to widen;
3. a `properties_annotation` prefix (read from the annotation argument `prefix_from`
   names) plus the relaxed-bound property name — §2i's own `key_matching` rule, reused
   rather than re-implemented. The property is read either from a properties FIELD the
   argument reads directly, or — the realistic idiom — from a zero-argument accessor
   whose result the address argument is, followed exactly one hop through
   [D00](D00-fact-schema.md) §5's `arguments[].source` within the same caller. An
   accessor name is de-prefixed by `getter_prefixes` (declared, so no language's own
   accessor spelling enters the engine) and then relaxed-bound against the type's own
   declared field names, so the expression carries the spelling the configuration key is
   written in;
4. nothing matches — the argument stays exactly what it was, and the row is the same
   honest `unresolved` it was before.

**Every rung yields an EXPRESSION, never a value** — rungs 1 and 2 return the one the
facts already carry, rung 3 synthesises `${prefix.name}` — so the engine reads the
argument as that expression exactly as if it had been a literal at the call site, and
everything downstream (CP-2's split, composition with a `base`, dedup) behaves identically
for both. Values stay in `resolved_config`, and the per-environment answer stays a join
([D01](D01-graph-schema.md)). A base built by computation — a concatenation, a setter, a
method's return value — reaches no rung and is a named gap, not a guess.

---

## 2k. What an inbound endpoint demands of a request — `request_params`, `request_requirement`, `request_reads`

Spec 2026-09-19 §5 (`inbound-request-requirements`). Every REST outbound row already records
the headers and query parameters the call SENDS (`endpoint_metadata`, W29); these three keys
are how an inbound catalog records what the endpoint's framework DEMANDS — a header, a query
parameter, a cookie — one `endpoint_metadata` row per entry, `direction = inbound`, `caller`
the handler symbol, `kind ∈ {header, query, cookie, param, form}` (`form` a field of a form body, a
`request_reads` kind for an API that names the form as one, Django's `request.POST`,
approved 2026-11-30; `param` only for the two APIs
that cannot tell query from form: Spring's `@RequestParam`/`params=` and the Servlet
`getParameter`, said on the entry), `value` the framework's OWN spelling of the demanded
value or NULL — a literal for Ktor's `header(name, value)` and Spring's `params = "view=summary"`,
the regex AS WRITTEN for Spring Cloud Gateway's `header("X-Request-Id", "\\d+")`, which the
framework matches as a whole-string regex (`Pattern.asMatchPredicate` for `header`,
`String.matches` for `query`/`cookie` — spring-cloud-gateway-server-webflux 5.0.0, CP-26
row 6; a consumer compares values for equality only where the spelling is a literal,
[M06](M06-stitcher.md)) — `evidence:
compiler`, and **`requirement`** stating what the FRAMEWORK enforces — `required` (it rejects
a request without it), `optional` (it serves one without it), `absent` (it requires it
missing) — or NULL where the code states nothing ([D01](D01-graph-schema.md) §3, A3). A read
whose name is not a string literal writes `name` NULL, `resolution: unresolved`: "this
handler reads a header it does not name" is a different statement from "reads none". One
pass, `resolve/passes/request_requirements.py::record_request_requirements`, writes all three
mechanisms once per resolve, below `apply_protocol_hints` (an entry names its row by the
row's identity columns, and `protocol` is final only there); the insert is insert-if-absent
on the full row, because two catalogs can describe one handler. Every key here is optional
and inert unless declared; a catalog declaring none derives exactly as before.

**Mechanism 1 — `request_params`** (§5b), on an `annotation_driven` catalog, read over the
handler's own parameters beside `request_body`:

```yaml
request_params:
  - { annotation: org.springframework.web.bind.annotation.RequestParam, kind: param,
      name_attrs: [name, value], requirement: binder, required_attr: required,
      default_attr: defaultValue, optional_types: [java.util.Optional],
      skip_types: [java.util.Map, org.springframework.util.MultiValueMap] }
  - { annotation: jakarta.ws.rs.QueryParam, kind: query, name_attrs: [value],
      requirement: optional, default_annotation: jakarta.ws.rs.DefaultValue }
  - { annotation: io.quarkus.vertx.web.Param, kind: query, name_attrs: [value],
      requirement: optional, skip_path_variables: true }
```

An entry carries `annotation`, `kind`, `name_attrs` and `requirement`, and may carry
`required_attr`, `default_attr`, `default_annotation`, `optional_types`, `skip_types`,
`skip_path_variables` and `fallback_spelling`; any other key, a `kind` outside the closed set,
a `requirement` other than `binder`/`optional`, or a `fallback_spelling` other than
`hyphenated`/`hyphenated-capitalized` is refused naming the file. **`requirement: optional`** is
JAX-RS's and reactive routes' rule — absent → null or `@DefaultValue`, never a 400 (CP-25 rows
9–12); `default_annotation` is informational. **`requirement: binder`** is Spring's
`AbstractNamedValueMethodArgumentResolver.resolveArgument` and Micronaut's route match (CP-25
rows 2–3, 5–8): `optional` when `required_attr` is written as the literal `false`, when
`default_attr` is present in the annotation's written attributes (an unwritten default never
reaches the class file, row 5), when the parameter's erased type is one of `optional_types`,
when a DECLARATION annotation on the parameter is one of the shape model's
`nullability.nullable` spellings (what `hasNullableAnnotation()` reads by simple name, and
what Micronaut's transformers map onto `jakarta.annotation.Nullable`; the type reference's own
`nullable` flag is NOT read, because every Java reference type carries `true` there by
language rule), or when the parameter `declares_default: true` ([D00](D00-fact-schema.md) §6,
R1); else `required`. **The `declares_default` step assumes `kotlin-reflect` on the runtime
classpath**: Spring reads a Kotlin default and `KParameter.isOptional()` only behind
`KotlinDetector.isKotlinReflectPresent()` (CP-25 row 3), so without it `@RequestParam page: Int
= 0` is `required` — nearly always present (Initializr, `jackson-module-kotlin`), stated on the
two Spring catalogs and as `OI-105`. The name is the first of `name_attrs` written as a
non-empty literal, else the parameter's declared name, else NULL and `unresolved` — and the
declared name only where the binder requires it by that name alone: **`fallback_spelling:
hyphenated | hyphenated-capitalized`** names a binder's SECOND spelling of an unwritten name,
the one it retries with when the parameter's own finds nothing (Micronaut's
`AbstractArgumentBinder.doResolve`, CP-25 row 18: `NameUtils.hyphenate(name)` — `pageSize` →
`page-size` — for `@QueryValue`/`@CookieValue`, `hyphenate(capitalize(name), false)` —
`xTenant` → `x-Tenant` — for `@Header`, both mirrored from the bytecode in
`parameter_annotations.py`). Where that spelling differs from the declared name — exactly for
a query parameter or cookie, case-insensitively for a header, whose names the framework's own
`CaseInsensitiveMutableHttpHeaders` compares that way — the row keeps its requirement and
names nothing (`name` NULL, `unresolved`): a requirement on a name with two accepted spellings
states neither. Where the two coincide (`tenant`) the declared name stands; a written name is
never respelled (that the binder retries the parameter's hyphenated name after a written one
too is `OI-104`, stated). A parameter whose erased type
is one of `skip_types` — the whole-map bindings, which name nothing — is skipped, by exact
erased type; `skip_path_variables: true` drops a name that is one of the row's own path
variables (`{name}`, `{name: regex}`, `{name?}`, `{rest...}`, `:name`), for an annotation whose
read serves path and query alike (Vert.x's `getParam`, CP-25 row 12); an annotation use the
scanner did not read (`args` absent) writes nothing. The type names live on the catalog
because the pass names no language's types. `value` is always NULL: an annotation names a
parameter, it never demands a value.

**Mechanism 2 — route-tree predicates** (§5c): three spellings of one fact, each read where
the engine already reads the call. `mapping.request_requirement_attrs` on an
`annotation_driven` catalog reads `@RequestMapping(params=, headers=)` (above, beside
`discriminators`). On a `combinator` catalog, a `prefixes` rule's or a `pass_through`
continuation's `request_requirement: {kind, name_arg, value_arg?, requirement}` reads the
selector or predicate call it sits on (Ktor's `header`/`param`/`optionalParam`, the
Gateway's `header`/`query`/`cookie`), and the `vocabulary.request_requirement` list reads
predicate factories handed as arguments (`RequestPredicates.queryParam`, `param`) — all in
the `combinator` section above. Requirements sit in the scope with the verb and the media,
are inherited down it, and reach `endpoint_metadata` on every row emitted beneath through the
engine's `route_requirements` stash, `caller` the row's handler. **Two routes that collapse
to one address keep the INTERSECTION of their requirements** — a demand one alternative makes
and another does not is not one the framework enforces there (the Gateway's header-versioning
idiom); fan-out over `all_methods` copies the whole set. `kind` and `requirement` are closed
sets and `name_arg`/`value_arg` lie below the rule's arity, or the catalog is refused.

**Mechanism 3 — `request_reads`** (§5d), a top-level list on any catalog whose handlers read
the request imperatively (`ktor-routing.yml`, `javalin.yml`, the two Servlet catalogs), matched
against the HANDLER BODY's effective call sites of every inbound row, whichever catalog
derived the row — declared once per framework, applied by handler:

```yaml
request_reads:
  - { owner: io.javalin.http.Context, method: header, arity: 1, name_arg: 0, kind: header }
  - { owner: io.javalin.http.Context, method: queryParamAsClass, arity: 2, name_arg: 0, kind: query,
      then: { method: get, requirement: required } }
  - { via: { owner: io.ktor.server.routing.RoutingCall, method: getParameters },
      method: get, arity: 1, name_arg: 0, kind: query, skip_path_variables: true,
      required_when_thrown: io.ktor.server.plugins.MissingRequestParameterException }
  - { owner: jakarta.servlet.http.HttpServletRequest, method: getParameter, arity: 1, name_arg: 0, kind: param }
```

An entry names exactly one of **`owner`** (the call's own type, matched on owner, name and
arity) or **`via: { owner, method }`** (the call that PRODUCED the read's receiver, one
`source` step — Ktor's three containers all end in `StringValues.get(String)`, so only the
producing getter says which value is read, and the owners are the 3.0.3 class overrides a
handler body's bytecode names, `RoutingCall`/`RoutingRequest`, never the interfaces), plus
`method`, `arity`, `name_arg`, `kind`. A `via` read also matches where the producing call has
no owner, no argument, the entry's `via.method` as its name, and a parameter of the body as its
receiver: a Python view whose `request` parameter has no written class (`def view(request):
request.GET.get("q")`), the rule the `kind: method` read has (§2 `fluent`). A JVM call always
names its owner, so this arm matches Python bodies only. Such a read is published only on a
route the entry's own catalog derived: `c.headers.get("X")` on a client object a FastAPI
recipe hands its handler is no read of the request, though `flask.yml` names `headers`. **`arity` is the whole distinction** between a read
and a set on one name: Javalin's `header(String)` reads and `header(String, String)` sets a
response header (CP-25 row 14), so an entry matches its arity alone. A read under a test the scanner recorded (`guards`; `if request.method == "POST":
request.POST["name"]`) writes `requirement` NULL whatever the entry declares: it runs for
some requests only. A bare read writes
`requirement` NULL (A3): the handler reads the value, the framework decides nothing.
**`requirement: required`** is declared only where the API itself refuses the request
(`ParametersKt.getOrFail`); **`then: { method, requirement }`** marks a read whose RESULT is
the receiver of a later call that refuses — `queryParamAsClass(…).get()`, Javalin's
`Validator.get()` throwing on an absent value (row 15) — and writes NULL where the chain ends
in `getOrDefault`, `allowNullable()` or nothing; **`required_when_thrown: <exception>`** marks
a read whose throwing accessor is INLINED into the caller (Ktor's `getOrFail` is `inline`, so
a Kotlin caller carries `get(name); ifnonnull; new MissingRequestParameterException; athrow`
and never the call): the read is `required` when the same body constructs that exception with
the read's own literal name as its first argument, and a bare `get` with the handler's own
`?: throw` stays NULL. `skip_path_variables: true` drops a name that is one of the row's path
variables, for a container that merges path and query (`call.parameters`). A read's
`requirement` is `required` or `optional`, never `absent`; `name_arg` lies below `arity`;
`then` is exactly `{method, requirement}`; anything else, or a key outside the closed set, is
refused naming the file. **Boundaries, stated:** the handler body only, never a method it
delegates to; and a `single_call` row's handler is the REGISTERING method, not the `Handler`
lambda it passes, so a Javalin flat `app.get("/x", ctx -> ctx.queryParam("q"))` writes
nothing — the `ApiBuilder` rows carry the lambda body as `handler` and read fully.

**`kind: method`** (approved 2026-11-23, design 2026-11-23-python-django-redesign §2 item 13,
§4d): a read of the request's METHOD, `{owner, method, arity: 0, kind: method}`, nothing else
(no `name_arg`, no `requirement`, no `via`; anything else is refused naming the file).
Django: `{ owner: django.http.request.HttpRequest, method: method, arity: 0, kind: method }`
(`request.method`). It names no parameter and writes no `endpoint_metadata` row. The route
engine reads it (`request_reads.method_reads`) to doubt an any-method row: where the
handler, or a wrapper the handler's path ran through, makes such a read in its body or in
module code it hands the request to, the row is `partial`, method not read. The scanner
writes an attribute read on a parameter whose class is not known as an ownerless call of
that name, so the entry matches it. Only `django.yml` and `aiohttp-server.yml` declare one, so
no other catalog's rows are doubted
(`tests/application/test_request_requirements.py::test_only_django_and_aiohttp_declare_a_method_read`).

**Mechanism 4 — `request_params` naming a call**, on a `root_kind: entry_point` `fluent`
catalog (design 2026-11-06-reading-decorators §3d, approved), read off the decorators a
command's handler walk passed (§2's `fluent`), by the engine that derives the command:

```yaml
request_params:
  - { owner: click.decorators, method: argument, kind: argument, name_arg: 0,
      requirement: required, required_arg: { keyword: required },
      optional_when: { arg: { keyword: nargs }, equals: -1 }, default_arg: { keyword: default } }
  - { owner: click.decorators, method: option, kind: option, name_arg: all_strings,
      requirement: optional, required_arg: { keyword: required }, flag_arg: { keyword: is_flag } }
```

An entry carries `owner`, `method`, `kind`, `name_arg` and `requirement`, and may carry
`required_arg`, `optional_when`, `default_arg` and `flag_arg`, each `*_arg` an argument
reference (a position, `{keyword: name}` or `{arg: N, keyword: name}`, §2's `fluent`). `kind` is
one of **`argument`** (a positional word), **`option`** (a named value) and **`flag`** (a named
switch that takes no value); `requirement` is the framework's default, `required` or `optional`.

- **The name.** With `name_arg` a reference, the string literal there, else NULL at
  `unresolved`. With **`name_arg: all_strings`** (§1f's rule, design 2026-11-06-reading-decorators
  §3f, approved), every string the call writes positionally, never a keyword's (`help=`): a
  string equal to one of the handler's own parameter names names the parameter the value lands
  in, which nobody types, and each other string is a SPELLING, one row each (an enumerable set is
  exact). `option("-m", "--message", "message")` over `def f(message)` is the rows `-m` and
  `--message`; `option("--dry-run")` over `def f(dry_run)` is one. A positional argument not read
  as a string adds one row with no name, `unresolved`. The rule compares facts with facts and
  holds no framework's convention; a command whose handler is not read has no parameter names
  to compare with and gets no rows.
- **The requirement**, the first answer that applies: a `required_arg` written as a literal
  boolean (one written as anything else leaves `requirement` NULL); **`optional_when: { arg:
  <reference>, equals: <literal> }`** (approved, §3f) — the input is optional when that argument
  is written with that value, of the same type (`nargs=-1`: any number of values, none
  included); written with no literal value, `requirement` is NULL, not read; a `default_arg`
  that is written, `optional` (click's `Argument`); else the entry's default.
- A `flag_arg` written as the literal `True` makes the row's kind `flag`. `value` is NULL and `evidence` is
`declared`. A parameter's type has no column. Any other key, a `kind` or `requirement` outside
its set, a reference in another shape, an `optional_when` that is not exactly `{arg, equals}`
with a literal, or one call named twice, is refused naming the file.

**On an inbound `fluent` catalog of routes** (plan 2026-11-08-python-fastapi-inbound N3, N4,
approved), the same entry is matched on a handler PARAMETER's marker calls, by the engine that
derives each route, once per row (a variable a prefix adds to the path is the path's on that
row alone):

```yaml
request_params:
  - { owner: fastapi.param_functions, method: Header, kind: header, name_arg: { keyword: alias },
      requirement: required, default_arg: [{ arg: 0, keyword: default }, { keyword: default_factory }],
      required_when: { arg: { arg: 0, keyword: default }, equals: builtins.Ellipsis },
      spelling: { replace: { "_": "-" }, unless: { arg: { keyword: convert_underscores }, equals: false } } }
  - { kind: query, requirement: required }
  - { owner: fastapi.param_functions, method: Path }
```

- **The marker.** A parameter's markers are the calls that produced its default and each of
  its `Annotated` metadata elements, on every path (`parameter_markers`, through aliases in any
  file). Of the calls the catalogs name — the entries', `request_body.marker_calls` and the
  bean models' `recipe_calls` — the one that made the default, or the LAST in `Annotated` (FastAPI's
  `fastapi_specific_annotations[-1]`; a non-marker element changes nothing), is the parameter's
  marker. Two paths are two readings; each row any reading gives is written once.
- `kind` is one of `header`, `query`, `cookie` (§3's inbound set); `argument`/`option`/`flag`
  stay a catalog of commands'. **The name**: the string at `name_arg` where it is written, else
  the parameter's own name respelled by **`spelling: { replace: { <from>: <to> }, unless?: {
  arg: <reference>, equals: <literal> } }`** — not respelled where the `unless` argument is
  written with that value, not read (NULL, `unresolved`) where it is written as anything but a
  literal (`Header`'s `convert_underscores`).
- **The requirement.** `default_arg` may be a LIST of references, any written being a default.
  **`required_when: { arg: <reference>, equals: <value> }`** answers `required` where that
  argument is written so, before `default_arg`. This is the ONE form of a condition on a
  call's argument (`base/argument_conditions.py`): the value is a literal, compared by value
  and kind, or the dotted name of a value the code names (`...` is `builtins.Ellipsis`). A
  marker in `Annotated` takes the parameter's own `=` default, `optional` where it `declares_default`, the marker's
  own arguments deciding otherwise.
- **The entry that names no marker**, `{ kind, requirement }`, at most one:
  a parameter carrying none of the catalog's markers that names no path variable is one row
  of that `kind`, named as written, `optional` where it `declares_default` and the entry's
  `requirement` otherwise — only where its type is a scalar (the
  `scalar` binding of §2's `request_body`); any other type is the body rule's.
- **A marked parameter of a class's type** (an `object` the module knows as a class) names no
  one value: the framework reads the class's fields as the parameters (FastAPI's query, header
  and cookie models; plan 2026-11-08-python-fastapi-inbound R25, FastAPI 0.162.0's
  `_get_param_aliases`, `scripts/probes/fastapi_param_models.md`). Where the catalog's shape
  model reads the class's fields (§2f's call-read naming), one row per field, of the entry's
  kind: named by the field's INPUT name (§2f `input_name_from`, else the generator's, else the
  field's own name, which the entry's `spelling` respells — a `Header` model's `x_trace_id` is
  `x-trace-id`, an alias never), `required` where the field writes no default, at the input
  name's resolution (`partial` where the field is read under more than one name, `unresolved`
  with `name` NULL where its input name is not read). FastAPI 0.115.12 differs (it reads no
  field under an alias or a generated name) and is not mirrored. Where the shape model reads no
  fields, one row of the entry's kind with `name` and `requirement` NULL at `unresolved`, never
  the parameter's own name. So too for a type written as text naming no type (a class defined
  inside a function, polar's `SortingGetter`): it may be such a class.
- **No row** for a parameter whose marker is a body marker, a dependency, or an entry that
  states its `owner` and `method` alone (the path's `Path`: the address carries the variable), for a path variable, for a receiver, or for a handler whose parameters are not
  read.
- **The marker classes.** A marker made by constructing its class (`fastapi.params.Depends(f)`)
  is the construction's `<init>` call, named `<owner>.<init>` in `marker_calls` and `method: <init>` on an entry: `parameter_markers` stops at every
  construction, as at a call. **Refused** (DR-6, no row, a `refused_registration` question, the application not
  starting): a marker in `Annotated` beside a marker default (`marked_twice`), a path variable
  with a marker in `Annotated` and a default (`path_variable_default`), and a path variable
  carrying an entry's call or a `marker_calls` call (`path_variable_marked`), checked in that
  order. A refused route is never published.
- **A path not read whole.** An `unmarked` row on a route whose address is `partial` or
  `unresolved` takes that resolution, never `resolved`: the parameter may name one of the
  path's unread variables. A parameter refused on one path and not on another is read on the paths that are not.
- **The recipes the route runs first** (plan 2026-11-08 N5, N6, approved). Every recipe call
  (`injection: names_recipe`, §1c) a handler parameter's marker names, and every element of a
  `dependencies` capture on the route's root (`dependencies: { keyword: dependencies }`, an
  argument capture of §2's `fluent`), of a `router_holds[].dependencies_arg` on each router the
  row is served through and of a `mount[].dependencies_arg` on each include, names the bodies
  that run: a function's own, a class's constructor by lookup order, an instance's class
  `__call__`. Each body's parameters (its receiver aside) are read as the handler's are, on the
  same row's path variables and address, and their own recipe calls in turn, each body once
  (FastAPI's `get_flat_dependant`): their rows are the row's. Each body is a `roots` row at the
  row's address (D01). A recipe parameter's reading never refuses the route; a recipe's body
  parameters are not read (a gap: FastAPI flattens them into the body).
- `caller` is the handler, `value` NULL, `evidence` `declared`, as for a command. Each entry is
  bound to its row and follows it (Ruling 7). An `unmarked` entry, a `required_when` or
  a `spelling` of another shape, or any of them on a catalog of commands, is refused naming the file.

## 2l. What an annotation says ABOUT an inbound endpoint — `metadata_from`

Spec 2026-09-22 §1f. §2k records what an inbound endpoint demands of a **request**; this
key records what a declaration says about the **endpoint** — a fact that qualifies it
without being part of its identity. One `endpoint_metadata` row per attribute value,
written by `resolve/passes/endpoint_attributes.py::record_endpoint_attributes`, below
`record_request_requirements` and for the same reason (an entry names its row by the row's
identity columns, and `protocol` is final only below `apply_protocol_hints`). Optional and
inert unless declared; **no shipped catalog declared it when it landed, so no existing row
moved.**

```yaml
matches:
  metadata_from:
    - { annotation: io.temporal.spring.boot.WorkflowImpl, attribute: taskQueues,
        kind: task_queue }
    - { annotation: io.quarkus.vertx.ConsumeEvent, attribute: local, kind: local,
        absent_value: "true" }        # …the measured AnnotationDefault, quoted
```

The second line's `kind` is `local` and not §2e's table's `delivery`, which this example
followed until Task 9 swept the section: `delivery` + a boolean is ambiguous (true of
what?) while `local` + `true` states the fact the attribute states. The closing paragraph
of this section has the rest of that reading.

**Why a key rather than a path segment.** §1f splits a qualifying attribute into two
classes. A **routing** attribute changes which endpoint a message arrives at (a Temporal
task queue: a worker on `orders` never sees `orders-staging` work); a **behavioural** one
changes what happens once it has arrived (a Kafka `groupId` — every consumer group on a
topic receives every message; a JMS `selector` — the message arrives and is then filtered).
The rule §1f states is that **a routing fact enters the path only when BOTH sides of the
wire can read it**; where only one side can, it is an `endpoint_metadata` entry and the
linking tier uses it as a refinement (two rows whose stated values differ do not link; a row
that states nothing links as before). The task queue fails the both-sides test structurally:
an outbound row comes from the interface declaration, so the caller's side can never read
`setTaskQueue` at all, and a queue in the path would make the inbound row
`{orders}OrderWorkflow` against an outbound `OrderWorkflow` — two halves of one wire that
never match. **An identity half only one side can spell is not an identity.**

**The entry.** Exactly `annotation`, `attribute`, `kind`, and optionally `absent_value`;
any other key, a missing one, or one that is not a non-empty string is refused naming the
file. A `metadata_from` that is not a non-empty list is refused too — a catalog that
declares the key and names no attribute records nothing while reading as though it did.
**`kind` is NOT checked against a closed set**, and that is the column's own rule rather
than a gap: `endpoint_metadata.kind`'s comment — the one on the column itself, in
`src/sextant/storage/duckdb/tables/endpoint_metadata.py`, not in D01 §3, which this paragraph cited until
Task 9 went looking for it — says the
vocabulary is per protocol and the catalog names it, exactly as `semantics` on a wrapper is,
so the six words the shipped catalogs use — `task_queue`, `consumer_group`, `selector`,
`subscription`, and `exclusive` and `local` where an earlier draft of §2e's table said
`delivery` for both (see the closing paragraph below) — need no schema change, and neither
does the next protocol's word.

**Two rules a catalog author cannot otherwise discover:**

- **`absent_value` must be a QUOTED non-empty string.** A YAML `absent_value: true` is a
  boolean and is refused, not coerced. The value lands in a TEXT column beside values read
  off the class file, where a JSON boolean reads back as the lowercase text `true` (the
  same spelling `unless.equals` compares against) while `str(True)` would be `'True'` — a
  spelling nothing else in this repository writes. Quoting it is one character and removes
  the question.
- **An attribute written as the EMPTY STRING writes no row.** A `value` column holding `""`
  states a queue, a group or a selector named by nothing, and the absence of a row is the
  statement that the declaration named none. This is not hypothetical: `@ConsumeEvent`'s own
  `AnnotationDefault` for `value()` is `""` (M8). The same drop applies to a value the pass
  cannot spell — a nested annotation, or a **symbol reference** (D00 §5a spells both a class
  reference and an enum reference that way), because a symbol is not a name anything puts on
  a wire.
- **A literal that merely CONTAINS the type marker `#` is dropped with the genuine symbol
  references, and a written value really can carry one.** The question is asked through
  `names_a_type`, because the marker is the symbol grammar and
  `tests/architecture/test_symbol_grammar_confinement.py` keeps every reading of it in
  `domain/symbols.py` — and that predicate is `'#' in value`, with no attempt to tell a
  descriptor from a string that happens to quote the character. Three of the values this key
  reads pass through a Spring `resolve…` call that accepts SpEL, so `#{…}` is a legal
  spelling of a consumer group or a selector (CP-32 Q6, Q7a); and a JMS selector is, of every
  value in this vocabulary, the one most likely to quote a `#` inside its own expression
  text. Each is a MISS rather than a wrong row, which is the direction NFR-2 asks for, and
  each is stated in the catalog that reads the attribute rather than left for a reader to
  discover from an absent row.

**The rest of the reading rules:**

- **Inbound only, and that is a claim rather than an unlifted limit.** §1f's rule is that a
  qualifying attribute belongs to the side that DECLARES it, and every attribute this key
  reads sits on a listener or an implementation — the receiving side. An outbound entry
  would state a peer's configuration as this module's own. The catalog's *declared*
  direction is not the test, because a catalog may reach `inbound` through a
  `resolves.direction` flip (§2c) — what is refused is a catalog that can never own an
  inbound row at all, and the pass then reads each ROW's own `direction`, final by then.
- **The catalog must declare `requires: [annotation_args]`**, and a catalog declaring the
  key without it is refused. The key reads an annotation's arguments and nothing else, so on
  a scan that does not produce them every attribute would read as absent — and a declared
  `absent_value` would be written against every endpoint the catalog owns, a measured
  default attributed to declarations nobody looked at. The capability gate cannot catch this
  on its own: it skips a catalog that ASKED for a capability it did not get, and one that
  never asked is the silent case.
- **Two declaration sites, NEAREST WINS per annotation.** The annotation is looked for on
  the handler and on the handler's enclosing type, because a listener annotation carrying a
  consumer group sits on the METHOD while a starter annotation carrying a task queue sits on
  the CLASS whose overriding method is the row's handler. Where both carry the same
  annotation only the handler's is read. A union would state both values, and both ways it
  goes are wrong: two consumer groups on one endpoint, one of them a group that endpoint is
  not in; or a measured `absent_value` emitted beside the explicit value contradicting it.
  (§2k's mapping attributes DO union their two sites, and cite the framework method that
  performs the union — `ParamsRequestCondition.combine`. Nothing here has such a citation,
  so a framework that really does union can say so in a later key rather than have this one
  assume it.)
- **An array attribute is one row per element**; a scalar is one row; a boolean is written
  lowercase.
- **A `${…}` value is carried VERBATIM at `resolution: unresolved`.** A placeholder is
  resolved by the framework at startup out of configuration a repository cannot see, and
  this repository never guesses a deployed value.
- **An ABSENT attribute writes `absent_value` where declared and NOTHING otherwise.** A
  framework default never reaches the annotation use — it lives on the annotation TYPE
  (JVMS 4.7.22 `AnnotationDefault`), the same fact `path_fallback` exists for — so a catalog
  that has MEASURED it states it and cites the probe beside the line, and one that has not
  says nothing. Silence is the honest answer where nobody measured the default. `absent_value`
  states what the framework does when an attribute of a *written* annotation was left out; it
  says nothing about a declaration that never carried the annotation, which writes nothing.
- **Each row carries `name` NULL** (a qualifying attribute has a kind and a value and no
  name of its own — the `kind` is the name of the thing), **`requirement` NULL** (it states
  nothing about what the framework demands of a request), `caller` the handler and
  `evidence: compiler`. Rows go through the same insert-if-absent guard §2k's do, so the
  identical entry two catalogs derive is one row.
- **An entry names only an endpoint its OWN catalog minted** (`catalog_id`), and a row
  naming no handler is skipped — there is nothing to read an annotation off.

**The criterion for which attributes belong here is stated so the list is not open-ended**
(§2e): *an attribute a peer would care about* — whether and how a message reaches this
handler. The consumer group, the selector, the durable subscription name and exclusivity
qualify; `concurrency`, `ackMode`, `containerFactory`, `errorHandler` and `autoStartup` are
tuning knobs and do not, and the catalogs say so.

**The criterion decides the list; the attribute's NAME does not, and neither does §2e's own
table.** CP-32 measured every element of every shipped listener annotation before a line was
written, and moved three of them: Micronaut's consumer group is reachable as `value` as well
as `groupId` (the two are `@AliasFor` one another, and javac writes whichever the source
wrote, so a catalog naming one of them misses half the declarations); Micronaut JMS's
selector is `messageSelector` and sits on `@Queue`/`@Topic` rather than on the class-level
`@JMSListener`; and Micronaut JMS declares no durable-subscription element at all, so
`subscription` belongs to `spring-jms.yml` alone. A fourth reading moved a `kind` word rather
than the list: `delivery` + a boolean is ambiguous, so Spring AMQP's `exclusive` is
`kind: exclusive` the same way `@ConsumeEvent`'s `local` is `kind: local`. **The probe runs
before the catalog line, and where it disagrees the list changes, not the probe.**

## 2m. In-process dispatch — `dispatch` and the `dispatch_*` blocks (not a style)

Spec `2026-11-05-in-process-dispatch-design.md`: code hands a value to a framework or a
channel, and the framework calls the handler(s) that receive it. No address goes on a wire, so
it is a trace **hop** (D01 §3 `hops`), never an endpoint row; messaging, which names an address
a broker routes on, keeps its rows. **It is no style**: a setting and five blocks under
`matches` (`dispatch_registrations`, `dispatch_sends`, `dispatch_receives`, `dispatch_views`,
`dispatch_implementations`) that a catalog of an existing style carries, read by passes after
the engines. **A catalog whose `dispatch` names a `key` mints no endpoint row**:
the run leaves it out of the engine loop whole (`passes/declared_catalogs.py`:
no endpoint validation, no run or skip reported), whatever its style. A key catalog declaring
`dispatch: {mechanism}` alone keeps its endpoint rows (its inbound rows are the keys).

```yaml
# pekko-actor-handlers.yml
style: fluent                     # an ordinary chain catalog
protocol: actor                   # every hop it gives is written under it
dispatch: { key: type, match: first, mechanism: pekko-actors }
requires: [call_site, chain_reconstruction]
matches:
  roots:                          # the chain walk's own words, one per builder
    - { owner: org.apache.pekko.actor.typed.javadsl.Behaviors, method: receive,
        descriptor: "(Ljava/lang/Class;)Lorg/apache/pekko/actor/typed/javadsl/BehaviorBuilder;" }
  steps:                          # one per registration overload, each carrying its call
    - { owner: org.apache.pekko.actor.typed.javadsl.BehaviorBuilder, method: onMessage,
        descriptor: "(Ljava/lang/Class;Lorg/apache/pekko/japi/function/Function;)L…/BehaviorBuilder;",
        captures: { case: arg0 }, repeats: [case] }
  terminal: [build]
  dispatch_registrations:         # what each registration's arguments mean
    - { owner: org.apache.pekko.actor.typed.javadsl.BehaviorBuilder, method: onMessage,
        descriptor: "(Ljava/lang/Class;Lorg/apache/pekko/japi/function/Function;)L…/BehaviorBuilder;",
        class_arg: 0, handler_arg: 1 }
  dispatch_sends:                 # where a value is handed over
    - { owner: org.apache.pekko.actor.typed.ActorRef, method: tell,
        descriptor: "(Ljava/lang/Object;)V", value_arg: 0 }
```

- **`dispatch: {key, match, mechanism}`** — how the catalog's dispatch works, required beside
  any block below (checked at load, `dispatch_blocks.dispatch`). `mechanism` names the dispatch
  mechanism the catalog belongs to (`akka-actors`, `pekko-actors`, `spring-events`: data, a
  name of the author's choosing): a send, a delivering handler and an inbound key reach only
  the registrations of catalogs naming the same one, so one framework's value never lands on
  another's handler. A catalog whose inbound rows are KEYS carrying a class (a `channel_via`
  entry naming `class_arg`: `pekko-receptionist`, `pekko-cluster-sharding`) declares
  `dispatch: {mechanism}` alone, saying whose registrations serve its keys; its rows stay
  endpoint rows. The loader requires the setting on every such catalog and refuses a send or
  key catalog's mechanism that no registering catalog (registrations, implementations,
  receives, or an annotation mapping) names (`dispatch_blocks.check_mechanisms`). `key`: `type`, the handed value's class
  picks the handler (Akka and Pekko, Spring and CDI events), or `object`, the receivers of
  the same channel object take it (a queue, a channel). `match`: `first`, the first
  registration in its group the value matches (a behavior tries its cases in order); `all`,
  every matching registration (listeners); `one`, each value to one receiver decided at run
  time, so a hop to each.
- **`dispatch_registrations`** entries are `{owner, method, descriptor, class_arg |
  value_arg, handler_arg, predicate_arg?, returns_value?}`, checked at load
  (`dispatch_blocks.dispatch_registrations`): every position an argument the descriptor has, no
  argument read for two meanings, never both `class_arg` and `value_arg`, and at least one of
  `class_arg`, `value_arg`, `predicate_arg`.
  - `class_arg` — the key's class, a class literal (`key_type`);
  - `value_arg` — a constant the value must equal, by identity (`key_value`);
  - `predicate_arg` — a predicate the registration also tests: it never shadows a later
    one. With no class and no value (`onCommand(Predicate, h)`) it tests every value;
  - `handler_arg` — the handler, a method reference or lambda (`shapes.arguments.handler_of`);
  - `returns_value` — the handler's return is a value handed to its own receiver
    (`delivers`): `resolve/passes/dispatch_hops.py` continues the hop from each class it returns.
- **A `fluent` catalog carrying `dispatch_registrations`** describes registrations: its chain
  ends are registration GROUPS, not endpoint rows. The run leaves it out of the
  engine loop whole (`passes/declared_catalogs.py`: no endpoint validation, no run or
  skip reported) and `resolve/passes/dispatch_registrations.py` reads it into
  `dispatch_registrations` (D01 §3) after the engines. The chain is the shared walk
  (`shapes/chains.chain_ends`), receiver to result, in the `fluent` words: a registration
  returning a NEW builder is followed through its result; one returning `this` is a
  `returns_receiver: true` step, so a builder held in a local and given its registrations
  statement by statement is one chain. Each executable chain end is one group. A root's owner
  also matches a call made through a type inheriting its method (`Dispatch.heirs`, JVMS
  5.4.3.3), as for every chain catalog.
- **`case: argN`** with `repeats: [case]` on every registration step carries the call in
  chain order; a registration's position is its place in that capture, and its meaning is
  looked up per call from the block by its exact overload — one capture, never one per field,
  since an overload without a field would misalign parallel captures. Each step capturing
  `case` needs exactly one `dispatch_registrations` entry per owner (refused at resolve
  otherwise).
- **An entry no step names** (`messageAdapter(Class, f)`, `ActorContext.ask`'s reply mapper
  at argument 4) is a registration made on its own: each of its call sites — through the
  declared owner or a type inheriting it (`Dispatch.heirs`) — is a group of its own,
  `<caller>#<ordinal>`, at position 0. A handler argument that is a constructor reference
  (`Wrapped::new`) names the constructor.
- **`dispatch_sends`** entries are `{owner, method, descriptor, value_arg}`, checked at load
  (`dispatch_blocks.dispatch_sends`): `value_arg` an argument the descriptor has, no other key.
  A block any style may carry. `resolve/passes/dispatch_hops.py` reads each call site (owner, an heir
  of it, name and parameter types) and writes its hops into `hops` (D01 §3) under the
  catalog's `protocol`, which a catalog declaring sends or a `returns_value` entry must carry
  (refused at load otherwise, `dispatch_blocks.dispatch`) although it mints no endpoint row. The
  value at `value_arg` is read by its kind: an `instance`'s class; an `enum` constant or a
  static `field` by identity (its class and its own symbol); a `lambda` through each class its
  body returns (a constructor reference: its owner); a static call's result
  (`Event.instance()`, an `unresolved` argument whose `source` is that call's `result`)
  through each class the module's own body of that method returns. **A value none of those
  names is read by its DECLARED type** (ruled 2026-11-05): any other call's result (an
  instance call, `new E().setA(a)`'s chained setters; a library method), and a return the body
  does not name, by the call's descriptor's return type; a `parameter` by the method's
  declared parameter type; an instance `field` by the field's declared type. The value is
  that type or a subtype, so every registration of the type or a supertype is certainly
  reached, and those hops are true under every `match` (`dispatch_cases.certain_cases`,
  ruling 14 as corrected 2026-11-05). What the type cannot say is said by the not-read row. A
  registration MAY TAKE some subtype of the value where it names a strict subtype, or a type
  unrelated to the declared one unless both are known classes (a type the module itself
  declares that is no interface, never a dependency's header, or a type some class extends: a
  subclass extends no unrelated class, but may implement any interface), or where it is a value
  registration whose constant's class is not such a class or not read. Under `all` and `one`,
  any such registration of the mechanism makes the send write the not-read row beside its
  certain hops, never a stop naming the type as if nobody handled it (`publish(DomainEvent e)`
  with a listener of an unrelated `Auditable`). Under `first`, such a case before the group's
  first certain unpredicated case leaves the group not read. **A keyless registration** (key,
  value and object NULL, not predicated: a generic or qualified listener kept keyless, a case
  the walk did not read) may take ANY value, so it makes every send of its mechanism also not
  read, whether the value is read exactly (`new Command()`) or by its declared type, under
  `first` when it comes before the group's first certain case: never a stop naming the class
  as handled by nobody. Finality is not read, so a final declared type is treated as subclassable
  (not read where it could have been, never false). Anything else (an
  array element, a `merge`, a primitive or array declared type) is not read, and the row says
  so (`(key not read)`).
  A value's class reaches a registration of any of its supertypes: the scanned and headered
  ones, the `type-models/` conformance past a JDK class nothing scans, and the root type (the
  `subtype: "*"` entry). It is asked only of the registrations of the sending catalog's
  `dispatch.mechanism`, and an inbound key's class likewise: a dispatch never crosses
  frameworks.
- **An `annotation_driven` catalog declaring `dispatch`** (`spring-events.yml`) reads its
  `mapping` as registrations, not routes (`annotation_driven.registrations`): each method
  carrying one of `mapping.annotations`, in the annotation set the endpoint derivation itself
  matches on (folded containers, module-local composed annotations), is one registration per
  key, its group the method itself and its handler the method. The key is each class named
  under the first present `mapping.path_from` attribute (`@EventListener(classes = {A.class,
  B.class})`: two rows, in the order written); where none is present, `mapping.path_fallback:
  payload_type` keys it by the type of the parameter the catalog's `request_body` rule picks
  (its erasure, the class a value is dispatched by). `payload_type` is the one fallback a
  registration takes — every other word composes an address — and any other is refused when
  the catalog is read. A method giving no class keeps one row with no key: it matches nothing.
  `match` is the catalog's. `protocol` names the hops its `dispatch_sends` give: `in_process`
  ([D00](D00-fact-schema.md) §4) for a framework with no wire.
- **`mapping.selected_by_parameter: [<annotation fqn>, …]`** (`cdi-events.yml`,
  `cdi-async-events.yml`) selects a method by a PARAMETER annotation instead: each method with
  a parameter carrying one of the names (`@Observes`, which javac writes in the method's
  `RuntimeVisibleParameterAnnotations`, CP-59 finding 9) is one registration keyed by THAT
  parameter's erased type, wherever it sits among the others (the framework injects those:
  `init(@Observes StartupEvent ev, Vertx vertx)` is keyed `StartupEvent`). Read only on a
  catalog declaring `dispatch`; anything but a list of names is refused when the registrations
  are read (a bare string would select nothing). Such a catalog writes `annotations: []`. Two
  kinds of observer one framework notifies from different sends are two catalogs, one
  mechanism each: CDI's `fire` notifies only `@Observes` observers and `fireAsync` only
  `@ObservesAsync` ones (CP-59 finding 10, ArC 3.17.5), so `cdi-events` and `cdi-async-events`
  never reach each other's registrations. An observer of an event nothing in the module fires
  (`@Observes StartupEvent`) is a registration no hop reaches, and no endpoint row.
- **Two shapes keep a parameter-selected registration with no key** (it matches nothing:
  missing, never false), because the framework matches more than the erased type: a parameter
  whose type carries type arguments (`@Observes List<String>`, which a `List<Integer>` does not
  reach), and a parameter also carrying a QUALIFIER: an annotation whose type is
  meta-annotated by one of the catalog's DI bean model's `qualifier_meta_annotations` (§1c;
  `bean-models/cdi.yml` names `jakarta.inject.Qualifier` and `javax.inject.Qualifier`:
  `@Observes @Named("x") E`, an application's `@Express`). Qualifier-ness is the container's
  knowledge, declared once in its bean model, so a catalog declaring `selected_by_parameter`
  must name a `bean_model` declaring `qualifier_meta_annotations` and is refused at load
  otherwise (`model_attachment.bean_model_of`). A qualifier is decided by that meta-annotation — a
  module annotation type's own annotation facts, a library type's `type_header` class-level
  annotations — never by "any other annotation": `@Observes @Priority(10) E` keeps its key. The
  fire sites' qualifiers (`@Inject @Express Event<E>`, `select(…)`) are not read, so a qualified
  observer is reached by no hop even where a matching qualified fire exists (a missing hop;
  `@Observes @Any E` too, `@Any` being a qualifier).
- **`dispatch_implementations`** entries are `{owner, method, descriptor, value_arg}`, checked
  at load (`dispatch_blocks.dispatch_implementations`): a registration made by IMPLEMENTING the
  interface `owner` (`ApplicationListener`). Each module type below it (`Dispatch.subtypes`,
  transitively, through headered library types) that declares the method itself — joined by
  name and the declared, erased descriptor — registers it, keyed by the type of its parameter
  at `value_arg`, a group of its own at position 0. For a generic implementation the join finds
  the compiler's synthetic bridge (`modifiers.synthetic`, D00 §5a; javac writes no
  `bridge_of`), which is carried to the method it forwards to by the rule the annotation
  inheritance walk applies (`effective_annotations.synthesis_target`: the same class's one
  same-name, same-arity method not synthetic); where that is not exactly one method, or the
  method has no parameter at `value_arg`, the row is kept with no key (it matches nothing).
  So is a method whose parameter is GENERIC — a type variable (`Base<E> implements
  ApplicationListener<E>` declaring `onApplicationEvent(E)`, which javac erases to the bound
  and writes no bridge for) or a type with type arguments — because the framework dispatches by
  the type each subclass binds, never by the erasure (`annotation_driven.generic_parameter`,
  ruled 2026-11-05). The same rule keeps every registration kind's generic parameter keyless:
  an annotated listener's payload parameter (`@EventListener on(T e)`, `on(Envelope<X> e)`)
  and a parameter-selected observer's. General: Micronaut's `ApplicationEventListener<E>` has
  the same shape.
- **`dispatch_receives`** entries are `{owner, method, descriptor, object: receiver | argN,
  handler: enclosing | lambda_arg}`, checked at load (`dispatch_blocks.dispatch_receives`; `argN`
  must be an argument of the descriptor): a
  call that takes a value from an object key's channel (`take`, `receive`), the object it
  takes from, and where the code handling the value is — the method making the call, or the
  function it is given. Read by `dispatch_registrations._receive_rows`: each call site is a
  registration (a group of its own at position 0) keyed by the object at the position `object`
  names — the receiver, or argument N of a static helper handed the channel (Guava's
  `Queues.drain(queue, …)`, `guava-queues.yml`) — followed by `ObjectKeys`, the value walk's
  object reader (through locals, parameters across callers, helper returns and fields, to a
  construction or a call whose body is not here; a declared null check, `not_hand_offs`,
  returning its argument's type is passed through — and where every path past it ends at an
  object not read (`this.q = Objects.requireNonNull(q)`, `q` injected), the check's own call
  is the key, the one object it hands back — and a path that comes back to where it
  started — a cycle, such as a coroutine lambda's `create` copying its captured `this.$ch` —
  adds no object), its handler the method making the call (`handler: enclosing`) or the function
  it hands the value to (`handler: lambda_arg`).
  The key has three stated bounds, each over-linking (two queues read as one, never one missed): a field read is answered by every write of that field, so two instances of one class each holding a queue in it are one object; two objects one module helper makes (`newQueue()` called twice) are one; and two objects one library call site hands back are one. A null check no catalog declares (Guava's `Preconditions.checkNotNull`) splits one queue into two keys instead, a missing hop.
  **`handler: lambda_arg`** (a flow's `collect { }`) names three more words, all required with
  it and refused beside `enclosing` (`dispatch_blocks._check_lambda_arg`): `handler_arg`, the index of
  the object argument holding the function; and `handler_method` with `handler_descriptor`, the
  method the library calls on it with each value, by name and the interface's erased
  descriptor (`emit`, `(Ljava/lang/Object;Lkotlin/coroutines/Continuation;)Ljava/lang/Object;`).
  The reader (`dispatch_registrations._function_handler`) reads a compiled lambda (the
  `lambda` argument kind) as its body, as every handler argument is read; otherwise it takes the argument's class — a new
  instance's, or, for a closure capturing nothing, the class of the shared instance the compiler
  reads as a constant of its own type — joins the method on it, and carries the compiler's bridge
  to the method it forwards to (`effective_annotations.synthesis_target`, as for
  `dispatch_implementations`). Any other argument (a parameter, a library object), or a class not
  declaring the method itself, gives the row a NULL handler: not read, never the enclosing
  method, which is not the code handling the value. A `lambda_arg` receive read without
  `handler_arg` and `handler_method` (a catalog built by hand) is refused where read. Users:
  `kotlinx-flows.yml`'s five `collect` entries (CP-59 finding 20).
- **`dispatch_views`** entries are `{owner, method, descriptor, object: receiver | argN}`,
  checked at load (`dispatch_blocks.dispatch_views`; read only under `key: object`): a call handing
  back a VIEW of the object at `object` — another reference to the same object (a read-only
  wrapper, a flow reading a channel) — which `ObjectKeys` passes through to that object instead
  of ending at it. A call making a new object from the values (a mapping operator) is not one.
  First user: `kotlinx-flows.yml` (`asSharedFlow`, `asStateFlow`, `receiveAsFlow`,
  `consumeAsFlow`, CP-59 finding 22).
- **`dispatch: {key: object}`** pairs with `dispatch_sends`, `dispatch_receives` and
  `dispatch_views` only: the
  loader refuses `dispatch_receives` and `dispatch_views` under `key: type` and a class-keyed block
  (`dispatch_registrations`, `dispatch_implementations`, an annotation mapping) under `key:
  object`, since read under the other key either matches nothing. An object-keyed send is a hop
  to every receive registration of its mechanism on the same object (D01 `hops`), the value's
  class never asked; `match: one` (each value to one consumer, decided at run time) and `all`
  give the same rows, every receive on the object. First user: `jdk-blocking-queue.yml` (CP-59
  findings 12-16): `put`, both `offer`s and `add` as sends, `take`, both `poll`s, both
  `drainTo`s and the no-argument `remove()` as receives (`remove(Object)` and `removeIf`
  discard values nothing handles, so neither is one),
  on `BlockingQueue`, `BlockingDeque`, `TransferQueue` and the seven `java.util.concurrent`
  classes, since javac writes the receiver's static type as every call's owner. Then
  `kotlinx-channels.yml` (CP-59 findings 17-19, kotlinx-coroutines 1.11.0, `match: one`):
  `send` and `trySend` on `Channel`, `SendChannel` and `ProducerScope`, and `receive`,
  `tryReceive`, `receiveCatching` and `iterator()` (a `for` loop, and the inlined `consumeEach`) on
  `Channel` and `ReceiveChannel`, the inline-class results under the mangled JVM names the jar
  declares (`trySend-JP2dKIU`); and `kotlinx-flows.yml` (findings 17, 18, 20, `match: all`):
  `emit` and `tryEmit` on `MutableSharedFlow` and `MutableStateFlow`, `setValue` (`value =`) and
  `compareAndSet` (the inlined `update { }`) on `MutableStateFlow`, and `collect` on the five flow
  types as `handler: lambda_arg` receives; the terminal receives `first`, `firstOrNull`, `single`
  and `toList` (`handler: enclosing`) and `collectLatest` (`handler: lambda_arg`, its block a
  compiled lambda), each handed the flow as argument 0 (finding 23); and the four views above.
  Both files name one mechanism, `kotlinx-coroutines`: a channel read as a flow is collected by
  the flows file's receives, and the object decides. Stated bounds: a flow made from another's
  values by an operator (`map`, `filter`, `onEach`) is the operator's result, another key, so its
  collectors match no send (missing hops); `launchIn` and other terminal operators are not
  receives; a send through a data class's property keeps one `(key not read)` stop beside its hops
  (the generated `copy(…)` writes the field from a parameter nothing in the module passes); a channel held in a local or
  parameter of a `suspend` function and used after a suspension point is a receiver the facts do
  not name (the state machine merges the local with its spilled slot), so its send is a stop
  saying its object was not read.

**Ordering (§3):** not in the engine loop at all; the registration pass runs right after the
gRPC hop pass, and the dispatch hop pass right after it.

## 3. Ordering

Engines run in a fixed order because later passes depend on earlier ones: inbound first,
then outbound, then the styles that ENRICH what those produced — `config_join` and
`schema_operations`. **Inbound no longer precedes outbound to make them merge** (F5 §6.1,
W27): a path a module both exposes and calls now keeps two rows, and
`resolve/passes/self_exchange.py` files a `self_exchange` question naming each side and its
address. Merging asserted that the thing called IS the thing served, which is a claim about
the far end of a call; it keyed on `(protocol, method, path)` and `peer` is not part of
endpoint identity (RC-5), so the fixture's call to `${soap.billing.uri}` was published as
the module's own served operation. The order between the two directions is now merely the
order they were written. The enriching styles still come after both, whatever direction
their own catalog file declares, because a stamp cannot reach a row that does not exist
yet.

`schema_operations` is in that group for the same reason twice over: it stamps a declared
response shape onto rows other engines minted, and its OWN rows meet §5's insert-if-absent
guard last on purpose — a schema states an operation, an annotation states the operation
AND the code serving it, so running afterwards is the whole of what makes the annotation
row the one that survives. First-writer agreement by ordering, with no second rule to keep
in step. **Within the runs-last group the same reason applies one level down**: a style
whose catalogs may either DERIVE rows or only stamp them runs every deriving catalog
first, or a stamp arrives before the rows it was meant to enrich. Direction and filename
remain the tiebreaks after both ranks.

`derived_resource` joins that group for a reason of its own (Phase 2O Task 6): its rows
are PREDICTIONS from a framework rule rather than readings of a declaration, so where a
real controller serves the same URL the observed row is the one that must survive — and
insert-if-absent only means that once every observing style has written. (2O design §2b
also said "and before `config_join`". That half is not implementable and is not
load-bearing: within this group the ranks above decide, there is no per-style rank, and
the two mint disjoint identities — HTTP routes versus messaging destinations.)

**`protocol_hint` is no longer in this list** (Phase 2H). It ships as a resolve pass
rather than an engine, and its position is stated where it runs: after the engines' merge
and before the format ladder (§2's `protocol_hint`).

**The order is a property of the engine style, not of the catalog file.** A catalog cannot
request a position. **One exception, decided by what a catalog DECLARES rather than by a
request** (spec 2026-09-21 §3b): a `config_join` catalog that only writes the `read_by` end
of the channel edge — annotation-valued binding, no `key`, no media block; today
`spring-integration.yml` — runs before every engine, because the `fluent` engine's bean fold
reads those channel names in the same loop (§2, `config_join`'s ordering paragraph).
Order-dependent by construction, pinned end to end
(`test_the_channel_index_is_written_before_the_engine_that_resolves_a_name_through_it`);
`metadata.json`'s `skipped_catalogs` list order moves with it.

---

## 4. Every catalog ships a conformance fixture

A catalog is not accepted without a tiny repository that uses the framework, and the exact
endpoint list expected from it. The fixture runs in CI.

Without this, a catalog is an assertion. With it, a catalog is tested — and adding a
framework stays *one YAML file and one fixture, with no engine change and no existing test
modified*.

**One narrow exception, and it is stated rather than taken quietly (Phase 2H).** A catalog
whose only surface is a **programmatic registration call** may ship fixture-less, on three
conditions together: the rows are pinned over synthetic `call_site` facts against the
**real loaded catalog** (never an invented one, so the shipped file's own arities and
argument positions are what the test exercises), every assumption the fixture would have
settled is written down as a limitation, and the boundary is recorded in
[COVERAGE](../COVERAGE.md) rather than left to the catalog file. The reason is that such a
fixture is not small: registering a handler programmatically means a configuration class,
a framework's own registry interface on the compile classpath and a callback body, all to
pin one literal argument.

`spring-websocket.yml` (`WebSocketHandlerRegistry.addHandler`) is the first instance, and
it carries the cost the exception implies: its `arity: 2` assumes a single-path call
compiles to exactly two call-site arguments, which no bytecode has confirmed, and a
multi-path call matches no row at all. A catalog under this exception is weaker evidence
than one with a fixture, and the sentence above — "without this, a catalog is an
assertion" — is exactly what it trades
against, so the exception is for this one shape and does not generalise to an
annotation or configuration catalog **on the strength of the shape alone**, where the fixture
is usually cheap.

**Phase 2I is worth recording before the second instance, because it narrowed the exception
rather than widening it.** `jakarta-jws-client.yml` — generated client stubs, whose
declarations live in a dependency by definition — was pinned over synthetic facts for exactly
one task, and then got a real fixture of a shape this document had not had before: a **sibling
module built and consumed as a jar**, opted into by the analysed fixture's own `.sextant.yml`
(§4a), deriving its one endpoint through the real commands in CI. A catalog whose subject
matter is compiled libraries is fixturable after all; it just needs a library.

**The second instance: `jakarta-servlet.yml` and `javax-servlet.yml` (Phase 2O Task 7b).**
They are ANNOTATION catalogs, which the paragraph above says the exception does not cover on
the strength of the shape — so they take it on a different ground, stated here rather than
assumed. **The reason is a dependency, not a shape.** A servlet fixture compiles against a
servlet API, which puts `jakarta.servlet:jakarta.servlet-api` (and, for the second catalog,
`javax.servlet:javax.servlet-api`) into CI's offline priming — a dependency change §7 puts out
of an implementation task's scope without instruction. The fixture is cheap to WRITE and not
cheap to LAND, which is a different sentence from the one 2H was written against.

**What ships instead**, satisfying the exception's three conditions with unusually strong
compensating evidence: the rows are pinned over synthetic facts against the **real loaded
catalogs** (`tests/application/test_supertype_dispatch.py` loads the shipped files, never a
copy); every assumption is written down; the boundary is recorded in
[COVERAGE](../COVERAGE.md). And the fact shapes those synthetic facts mirror were not
imagined — CP-9 ran the committed extractor over real compiled servlet class files on three
containers and recorded what reached the fact stream (`scripts/probes/cp9_servlet_shapes.md`,
rows 20-30). What is still missing is narrow and real: nothing runs the DERIVATION end to end
over that bytecode in CI, so a change in the fact stream's shape is caught by re-running the
probe rather than by the suite.

**The condition that closes it** (§9: an omission states what would make it wrong): a servlet
API present in CI's offline priming. The day one is primed — for this or any other reason —
the ground above evaporates, and these two catalogs get the fixture D02 §4 requires of every
other annotation catalog. **Two instances is the count, and it is not a trend**: each was
admitted for a reason of its own, written down where the catalog is, and a third needs its own
ruling rather than a citation of these.

---

## 4a. Catalog rules over an extracted library

Every style above reads facts, and since Phase 2I some of those facts can come from a
**dependency's own bytecode** rather than from the module's output — the libraries a module
names in `.sextant.yml` ([D04](D04-config-and-exclusion.md) §2a). No style changed to allow
it and none is opted out of it, so what each one then claims has to be stated:

- **A call-driven style derives only where the module's own call sites reach the library's
  types.** `single_call`, `fluent`, `combinator` and `interface_implementation` all root in
  a call this module makes, so opting a library in cannot fabricate call-evidenced rows; at
  most it adds the declarations those calls resolve against.
- **An annotation-driven OUTBOUND catalog derives from the interface alone**, which is the
  mechanism's purpose: a generated client stub is annotated exactly as it would be inside
  the module, and a row derived from it says the module calls that operation because the
  module compiled against the stub.
- **An annotation-driven INBOUND catalog derives from annotations alone too, and that is
  the claim the opt-in has to carry.** A jar holding `@RestController` or `@Endpoint`
  classes derives inbound rows whether or not component scanning ever reaches them, and
  Sextant cannot see component scanning. So **naming a library asserts it is part of this
  module's runtime surface** — the reader's own claim, made once, per library, never
  inferred from the dependency tree. Every such derivation carries its origin coordinate
  into the facts ([D00](D00-fact-schema.md) §2), the rendered document
  ([D06](D06-bundle-format.md) §5b) and the exported `documents` table, so the assertion
  stays visible instead of being laundered into module-observed evidence.

**The assertion is retractable, which is what makes it a decision rather than a
commitment.** Removing a coordinate from `.sextant.yml` removes its rows on the next run:
the library fact subtree is discarded whole before anything is written, because a fact file
is written whole and a library that is no longer scanned would otherwise overwrite nothing
and be read straight back out of the same workspace.

---

## 5. What a catalog must not contain

- **No code.** If a framework cannot be expressed in a style, that is an argument for a new
  engine, not for an escape hatch.
- **No language names.** Catalogs match on symbols. This is why one Spring catalog serves
  both Java and Kotlin.
- **No ordering requests.**
- **No conditional logic across catalogs.** Two catalogs may both match; both produce
  endpoints, and duplicates on one identity IN ONE DIRECTION dedup. The two directions are
  never folded together (F5 §6.1).

---

## 6. Where catalogs live

Built-in catalogs ship with Sextant. ~~A repository adds its own — for an in-house client
library — through `sextant.yml` ([D04](D04-config-and-exclusion.md)). Both sets are loaded
together and neither is privileged.~~

> **Amendment (2026-09-05, principles sweep `A-C9`).** **There is no mechanism by which a
> repository catalog could load.** `YamlCatalogSource` globs the installed package's own
> directory and nothing else, and the `sextant.yml` D04 §2 specifies is never opened — see
> that section's own amendment. The sentence above is struck rather than deleted because
> NFR-9 names this as the supported extension path and a reader needs to know it is not one;
> project catalogs are deliberately unscheduled (2O roadmap `:201-205`), because they would
> make this schema a public API after which every change here is breaking. Recorded in
> `open-issues.md` OI-83.

**Shape models (§1b) live in a `shape-models/` subdirectory of the same set.** They are
resolved within the set that declares them, so a catalog naming a model its own directory
does not hold fails at load naming both the file and the model. That the built-in set is
the only set today is the amendment above, not a property of the reference.

The active set for a module is decided by `detect.coordinates` against the dependencies
[M02](M02-detector.md) resolved. `module status` lists which catalogs were active, which
were skipped, and why.

---

## 7. Open decisions

| Decision | Blocks |
|---|---|
| Argument addressing — position only, or names where `-parameters` is present | Catalog authoring for overloaded APIs |
| Whether `fluent` needs conditional steps, for builders where one call sets several fields | The OkHttp and WebClient catalogs |
| How a catalog expresses a topic name assembled from a constant and a literal | Kafka catalogs |
| The closed set for `format`, and whether a schema-registry subject is part of it | §2c, and Avro or Protobuf on Kafka |
| Whether `resolves` needs config-sourced conditions, for a Kafka `value.serializer` in properties | §2c format resolution for Kafka |
| A `meta_annotations` capability reading an UNSCANNED jar's own class files, so framework-internal composition (`@GetMapping` = `@RequestMapping`) stops being hand-copied catalog data too — the module-local half (a project's own composed annotations) shipped in Phase 2E and is no longer open | §2 `annotation_driven`'s hand-copied mapping table |
| Whether a scope rule (`@NullMarked`) may be declared on a package as well as a class, and how it interacts with `@NullUnmarked` | §2e |
| Whether the manifest reader pins framework versions, given the files are undocumented internals that may shift | §2's `filesystem` style |
| Whether a globally configured naming strategy is read from configuration, or only declared per catalog | §2f, and any module that sets one in `application.yml` |
| **How much expressiveness `address_from_config` needs before it stops being data.** Partly settled: the suffix table, its parallel `direction`/`payload_arg` lists, the two separators and the binder→protocol map all ship as data (§2's `config_join`). Still open — a binding INDEX beyond `-in-0`/`-out-0` for a multi-input function, and whether a composed `a\|b` entry should ever be decomposed rather than degraded | §2d, and the Spring Cloud Stream catalog |
| Precedence between a `known_types` entry's own `nullable` and an enclosing `not_null_by_default` scope — unspecified; as implemented the scope wins. Unreachable with shipped catalogs. | §2e, §2g |
