# D00 — Fact schema and identity

The contract between everything that reads code and everything that derives from it.
Written by [M03](M03-scanner.md). Read by [M04](M04-resolver.md).

This is the most consequential document in the project. A new language, a better scanner,
or a new artifact format is a new producer of these same facts, and touches nothing
downstream. If this schema is right, those additions are additive. If it is wrong, no
interface elsewhere saves us.

---

## 1. Identity

Every symbol is named with the **SCIP symbol grammar**. This is a string format, not a
tool — no indexer is involved. See [ARCHITECTURE.md](../ARCHITECTURE.md) DR-1.

```
<scheme> <package-manager> <package> <version> <descriptors>

sextant-jvm  maven  com.acme/orders  2.1.0  com/acme/OrderService#save().
sextant-jvm  maven  com.acme/orders  2.1.0  com/acme/OrderService#save(+1).
sextant-python  .  .  .  shop/orders/OrderService#save(sig_…).
sextant-python  pypi  shop-orders  1.4.0  shop/orders#create_order(sig_…).
```

The scheme is `sextant-jvm` for JVM code and `sextant-python` for Python code. Python has no
overloads, so every Python method has the one signature `(*)`. All Python methods therefore
share one disambiguator, and a call joins its callee by name.

**A Python module (file) is a namespace for its classes and a type for its own members**
(ruling R4, 2026-11-06). For the file `shop/orders.py`:

- a module-level function is `shop/orders#create_order(sig_…).`;
- the module body is `shop/orders#<clinit>(sig_…).`;
- a module-level name is the static field `shop/orders#app.`;
- a class is `shop/orders/OrderService#`, and its method `shop/orders/OrderService#save(sig_…).`;
- a nested class is `shop/orders/Outer$Inner#`, as on the JVM.

So `owner_of` (the text up to the first `#`) always gives the owning type. A package's
`__init__.py` is the module of its package path (`shop#` for `shop/__init__.py`). A published
module writes `sextant-python pypi <name> <version> …`, with its PEP 503 name; an unpublished
one writes `.` for the three fields.

**Descriptor grammar**, unchanged from SCIP:

| Suffix | Means |
|---|---|
| `/` | namespace or package |
| `#` | type |
| `.` | term — a field or a value |
| `().` | method |
| `(<disambiguator>).` | one overload among several |
| `local <n>` | a symbol confined to one document |

**Where a field has no meaning, write `.`** — an unpublished service has no package
manager, package or version. A Gradle project with no group is one: Gradle refuses to
publish it, so its symbols read

```
sextant-jvm  .  .  .  web/WidgetResourceKt#widget(sig_b841030b).
```

and its module id is its place in its build instead ([M02](M02-detector.md), "A module's
identity is the one its build tool gives it").

### Rules

**Content-derived.** The identifier is a function of the entity, never of the order in
which it was found. Two runs produce the same string; two modules seeing the same library
type produce the same string. This is what NFR-3 requires and what makes blast radius work
across a system.

**Overloads are disambiguated by descriptor hash**, never by an ordinal. An ordinal changes
when a sibling is added.

**Short forms are prefixed.** Every identifier shown to a person or written into a file a
person edits carries a type prefix — `sym_3f8b`, `ep_7c1a`. Bare hexadecimal is never
emitted, because it is coerced to a number by YAML and by spreadsheets.

---

## 2. The document record

Written once per class file. Every fact points at one.

| Field | Meaning |
|---|---|
| `document_id` | Interned |
| `relative_path` | Within the module |
| `module_id` | From [M02](M02-detector.md) |
| `language` | The language of this document |
| `sextant_version` | **The tool that produced these facts** |
| `fact_schema_version` | **The version of this document's schema** — a single monotonically increasing INTEGER, not semver (Step 0). Compared for equality and nothing else; it is never parsed or ordered, so the dotted form carried two extra numbers that meant nothing and let four producers of the stamp disagree unnoticed |
| `scanner_id` | **Which FACILITY produced these facts** — never the library it used. There is no `scanner_version` beside it: a facility Sextant ships moves with `sextant_version` above, and the third-party libraries that CAN move on their own (ASM, kotlin-metadata-jvm) are recorded once per workspace in `metadata.json`, not repeated on every document one scanner wrote |
| `class_release` | **Which COPY of an overlaid class this is** (JEP 238): `base` for the archive root — and for anything that is not a class in a multi-release jar — or the release its `META-INF/versions/N/` prefix declares. A TAG, never a selection: which copy actually loads depends on the release the DEPENDING module targets, so one scan of a jar serves modules targeting different ones and the choice is made downstream |
| `annotation_default` | **What an annotation type's element falls back to** when a use omits it (JVMS 4.7.22). A `LiteralValue` — the same grammar an annotation's arguments use, because a default can be an array, an enum reference or a nested annotation. Present only on such an element and only where it has a default; absent everywhere else, and an absent key must not read as "defaults to nothing" |
| `class_name` | **The class file's own name with any overlay prefix removed** — what the JVM knows the class by, and the key two copies of one class are recognised as copies on. `relative_path` cannot serve: it is the SOURCE path, and a nested class shares its outer's |
| `content_hash` | Of the source of truth this was read from |
| `origin_entry` | **The classpath entry this was read from** — the module's own output directory, or a library archive |
| `origin_tier` | That entry's tier (§4) — module output, a declared dependency, first-party, third-party, platform |
| `origin` | The **library** this document was extracted from, as its coordinate (`com.example:orders-soap-client`). Absent for the module's own output |
| `header_only` | **True on the ONE synthetic document per module that holds every `type_header` fact**, absent otherwise (2026-10-21). It is not a class file this module built — its `relative_path` is the label `<classpath>` (`<environment>` for a Python module, which has an environment, not a classpath) and its `content_hash` is of the classpath that was read (for Python, of the declared distributions, their versions, the Python version and the typeshed commit) — so every count meaning "class files read" leaves it out (`coverage.documents`), and `type_headers` counts what it holds instead. §2's "one class file is one document" is about the module's own output; a header read of two thousand referenced types is not two thousand documents opened |
| `type_headers_unlocated` | **On the header-only document: how many dependency types the header read reached — named by this module's classes, or discovered as a supertype from a header it did read — were found in NO archive on its classpath** (2026-10-21, spec `2026-10-21-maven-classpath-design.md` §3e) — the JDK's own types, which the walk stops at on purpose, and every type a classpath that is not the real one leaves out. 0 on every other document. Read by `coverage` beside `type_headers`, so a document says "header read for 9, in no archive 80" rather than "9"; the header document is written whenever a classpath was handed over, with zero headers as readily as with hundreds, so that the zero is said |
| `redaction_set_hash` | From [D04](D04-config-and-exclusion.md) |
| `partial` | True when the file was analysed incompletely, with a reason. **Real since Step 1** — the JVM extractor wrote the literal strings `false`/`null` with no code path able to set either, so every class document claimed a complete analysis whether or not it had one. Three producers: an ARCHIVE ENTRY that could not be read, a class this build cannot parse, and a class whose language-metadata a newer compiler wrote in a form it cannot decode (scanned, facts emitted, nullability missing) |
| `class_major` | **The class-file format version this document was read from** (JVMS 4.1's `major_version`, bytes 6-7). Read from the FILE, never from ASM's constant set — that set runs ahead of the reader shipped beside it, so it would answer for a class this build cannot parse, which is the one case this field exists to describe. `0` where the source is not a class file: the format starts at 45, so 0 cannot be mistaken for a real version |

**One class file is one document — a nested or anonymous class's own `.class` file
included.** `document_id` stays the sha256 of the **class-relative path**
(`com/acme/orders/OrderResult$Detail.class`), so `OrderResult` and its nested `Detail`
never collide on one id. `relative_path` instead points at the **outer source file** —
`OrderResult$Detail.class` produces a document whose `relative_path` is
`com/acme/orders/OrderResult.java`, because that is the file a human edited and the file
`content_hash` fingerprints. The two fields answer different questions on purpose: one
keeps ids unique per class file, the other keeps source mapping honest.

**Language, tool and version live here, never on a fact.** A fact that needed its own
language field would mean the schema was not language-neutral (NFR-7). Putting the versions
here rather than on every fact costs one row per source file instead of one field per fact,
and the source file is the unit of incremental reuse, which is exactly where the question
"can I keep this?" is asked.

`scanner_id` exists because multiple scanners per language is a supported operation. It is
what allows two scanners to be compared.

**Origin is recorded here because this is the moment it is a fact.** The scanner is
holding the jar it read the class from, and [M02](M02-detector.md) already tiered that
classpath entry. Every downstream question of the form "is this symbol first-party?" —
noise filtering in diagrams and answers, the `narrowed`/`partial` boundary — reads this
field. **Package names are never pattern-matched to decide it**: group patterns classify
artifacts in M02, and shaded or oddly-grouped jars would make any name-based inference
silently wrong.

**`origin` is written only where there is a library to name**, and it is then the
coordinate M02 resolved the archive from — never a path, so it survives being read on a
machine whose local repository lives somewhere else. A document from the module's own
output carries **no `origin` key at all** rather than one spelled null: a module with no
library extraction configured produces exactly the fact files it produced before opt-in
library extraction existed, which is what makes "did enabling this change my module's
facts?" answerable by comparing bytes. A Python library opted into (D04 §2a) is named by
its distribution's PEP 503 name (`fastapi`).

**`origin_tier` moves with it, to `dependency`.** A class this module did not build is
not `module_output`, and saying so would be a claim known to be false. `dependency` is
what the analysis actually observed — the class came out of a declared dependency's
archive — and deliberately not `first_party` or `third_party`, which answer a different
question (*whose* dependency) from the group patterns [D04](D04-config-and-exclusion.md)
§2 declares and nothing yet implements. A tier is a factual origin; it is never a trust
guess.

**A version is recorded only where the thing can move INDEPENDENTLY of Sextant** (Step 1).
`sextant-config-reader` and `sextant-detector` ship inside the wheel, so they carry no
version of their own — `sextant_version` beside them is it, and the `"0.1.0"` each used to
stamp was a hand-maintained copy of that number which had never once differed from it. The
JVM extractor is the exception that proves the rule: it runs ASM and kotlin-metadata-jvm in
a subprocess, those move on someone else's release cycle, and their RESOLVED coordinates are
what `metadata.json` records. The field that used to sit here read `"9.18"` — capability 9.18
wearing a library version's name, while the pinned ASM was 9.10.1 — which is exactly what a
version field means when it names something that cannot independently move.

**What a scanner can READ is likewise declared by the scanner, never by the caller**
([D02](D02-catalog-schema.md) §3). The JVM extractor answers `--capabilities` over the same
subprocess contract it answers a scan on, so a jar built by an older `./gradlew build`
reports fewer capabilities and the catalogs needing them are reported skipped — the visible
degradation [M04](M04-resolver.md) already defines — instead of running against fact kinds
that jar never emitted.

**`sextant_version` and `fact_schema_version` are here because a result can change when the
tool changes, even when the code does not.** A fixed bug in extraction produces different
facts from an identical class file. Every field in this table is part of the cache key; see
[D01](D01-graph-schema.md) §7 for what each one invalidates. The key also holds what a
document's facts read that no field here names — Sextant's code, which other files exist, the
libraries — kept by the workspace and never on the document (D01 §7 "Reuse", OI-325).

---

## 3. Trust fields

Three concepts, **two stored fields**. Never collapsed into one. See
[ARCHITECTURE.md](../ARCHITECTURE.md) DR-3.

| Field | Values | Stored |
|---|---|---|
| `resolution` | `resolved`, `narrowed`, `partial`, `unresolved` | Yes |
| `evidence` | `compiler`, `syntax`, `name_match`, `declared`, `human`, `llm` | Yes |
| `precedence` | 90 human, 50 code, 10 model | **No — derived** |

`unresolved` always carries a `reason`. `narrowed` and `partial` always carry
`candidates`.

**Precedence is a pure function of evidence** — `human` → 90, `llm` → 10, everything else →
50 — held as a fixed table in `domain/` and applied by [M01](M01-overlay.md) at
conflict-resolution time. It is policy, not observation: storing it per fact would make
illegal states representable (`evidence: human, precedence: 10`) and would freeze the rank
table into every published bundle, so that a policy change required re-extracting the
estate. This is §9's no-derived-values rule applied to this schema's own fields. Should two
same-evidence sources ever need different ranks, the fix is a richer evidence value — never
a hand-set number per row.

**`narrowed` versus `partial`** is decided by visibility, not by judgement: if nothing
outside the indexed set can extend or implement the type, the candidate set is complete.
The indexed set is defined by [M02](M02-detector.md).

---

## 4. Closed sets

Each is fixed and enumerated here (NFR-5). **Adding a value is a schema change that
invalidates every existing analysis and requires re-extraction.** Language-specific detail
goes in `ext`, never into a widened set.

**`resolution`** — `resolved`, `narrowed`, `partial`, `unresolved`

**`evidence`** — `compiler`, `syntax`, `name_match`, `declared`, `human`, `llm`

**`unresolved_reason`** — `not_readable`, `non_enumerable`, `escapes`, `no_writer`,
`external`, `cycle`: the shared value walk's set (`terms.REASONS`, D01 §1d). Ruled
2026-11-05: why a value is not resolved comes from this one list, and no reason word names
a framework, an engine or a mechanism. The eight words this set held before (no pass
produced any of them) map to it: `interface_dispatch`, `abstract_dispatch` →
`non_enumerable`; `reflection`, `scanner_gap` → `not_readable`; `di_container`,
`dynamic_proxy`, `config_placeholder`, `unindexed_dependency` → `external`.

**`method_resolution`** — has no list of its own (ruled 2026-11-05). A found body (JVMS
5.4.3.3, F3 §4.2) has no reason, and `declaring_class` names the type that declares it.
Any other answer has one word of the general list above and a `detail`: `external` when a
type the search needs is not in the scanned code (the owner, or an ancestor the detail
names), `not_readable` when every type it reached was read and none declares the method.
One word used to do these jobs at once, and a method declared on a superclass the
workspace HAS scanned was reported as not found, which was false rather than imprecise.

**`construct_kind`** — `class`, `interface`, `annotation`, `struct`, `trait`, `protocol`, `enum`,
`record`, `alias`, `method`, `function`, `constructor`, `accessor`, `field`, `module`

**`origin_tier`** — `module_output`, `dependency`, `first_party`, `third_party`,
`platform`. Where a document's class file was read from (§2). `dependency` is the tier
of a declared dependency's own archive, read because the module opted into it
([D04](D04-config-and-exclusion.md) §2a), and of the one synthetic `header_only` document
(§5 `type_header`); it says the class came out of a dependency and nothing about whose. `first_party`/`third_party` answer that second question from
declared group patterns, and until those are read no producer writes either — a tier is
an observation, never a trust judgement.

**`relationship_kind`** — `extends`, `implements`, `type_of`

**`root_kind`** — `inbound_endpoint`, `scheduled`, `entry_point`. What kind of thing a
trace starts from, and the set is `CONTEXT.md`'s own three: "an inbound endpoint, a
scheduled job, or a program entry point". Produced by `application/resolve/passes/roots.py` into
[D01](D01-graph-schema.md) §3's `roots` since 2Q's `I1` — before which this set had no
producer at all and was entry #7 of
`open-issues.md` OI-83.

*It read `http_inbound`, `soap_inbound`, `grpc_inbound`, `message_inbound`, `scheduled`,
`cli_entry` until `I1`, and four of those six were one member spelled once per protocol.*
**Protocol is a property of an endpoint, not a second kind of root** (`CONTEXT.md`): an
inbound `endpoints` row already carries it, so a per-protocol root kind is the same value
in two places with nothing keeping them equal — and it does not even cover the set, since
`message_inbound` names a `message` protocol family this schema **retired**, leaving a
broker listener's root kind naming nothing in `protocol` at all. `cli_entry` became
`entry_point` because a `main` is a program entry point whether or not anything about it
is a command-line interface, and `cli` claimed a surface no producer measured.

**`entry_point`'s producer is a catalog.** Which signature starts a program is a fact about a
LANGUAGE or a framework, and [ARCHITECTURE](../ARCHITECTURE.md) §10 keeps that knowledge out
of the language-blind half — so a catalog declares it: `root_kind: entry_point` on a `fluent`
catalog sends its rows to `roots` ([D02](D02-catalog-schema.md) §2's `fluent`;
`catalogs/click.yml`, design 2026-11-06-reading-decorators §5; `docs/open-issues.md` OI-22,
closed). The traversal that reads `roots` branches on no kind at all, so a root of this kind
traces exactly as the other two do.

**`terminal_kind`** — `outbound_call`, `returns`, `ends_silently`, `persistence`,
`throws`, `unresolved`, `async_handoff`, `cycle`

> **PRODUCED SINCE W30** (F7 §8.2), on `call_edges`. This note said "nothing produces a
> `terminal_kind`" for two phases and gave the right reason: the set CLASSIFIES what a call
> reaches, and `persistence` in particular "is `persistence` only to something that knows
> the callee is one". That framework knowledge is now catalog data
> ([D02](D02-catalog-schema.md) §2j) — an owner type, a supertype the owner implements, or
> the packages a scan annotation registers — so the classification is READ rather than
> guessed, which is what §5.3's second corollary asked for.
>
> **NULL and `unresolved` are different answers.** NULL means the edge is not a terminal at
> all: its callee's body was read and the walk expanded it. `unresolved` means this IS a
> terminal, it was examined, and no catalog claimed it — which on the measured corpora is
> 94-96% of them, almost all `StringBuilder`, `Object` and `List`.
>
> **Still not `TraceStop`.** That vocabulary (`domain/closed_sets.TraceStop`,
> [D01](D01-graph-schema.md) §3's Traces) answers why the WALK stopped and is decided
> entirely from what the walk did. One edge carries both and they say different things:
> `boundary` because this workspace read no body, `persistence` because a catalog knows
> what the callee is. **Three of the eight have a producer**: `persistence` and
> `unresolved` come from the one catalog that declares `terminals`, and `throws` is
> decided from a throw site's `invoke_kind` rather than by any catalog rule
> (`resolve/terminals.classify`, `G-52`) — a second, stated producer beside the catalog
> one. **The other five have none, for two different reasons** (`OI-75`): `outbound_call`
> and `async_handoff` are one catalog rule away and none is declared, while `cycle`,
> `returns` and `ends_silently` are unreachable by any rule — a cyclic edge has a non-NULL
> `callee` so the classification is NULL for it, and the other two describe how a BODY
> exits while every catalog route is a predicate on the callee's TYPE.

`persistence` carries `target_kind`: `database`, `cache`, `file`. A sub-field, so that
splitting it later is a rendering choice rather than a re-index. Measured on `mall-admin`:
199 `database` terminals and 41 `cache` ones, the second being `RedisTemplate` — which is
the distinction the sub-field exists to make, and the question "does this call hit a
database or a cache" could not be asked without it.

**`direction`** — `inbound`, `outbound`, `both`. Which way a wire identity is used:
served here, called from here, or both. **Twelve citations pointed at this entry before it
existed** — the set lived only in `domain/closed_sets.py`, and W27's review found every
"stays in D00 §4 for the linking tier" reference dangling.

**`both` has no producer, and that is stated rather than left to a reader** (§5.3, the
`entry_point` precedent below). W27 deleted `merge_endpoints.sql`, the only pass that ever
wrote it: that merge folded a declaration this module can fully see together with an
observation it fundamentally cannot, and a module serving an address it also calls is now
two rows plus a `self_exchange` question. `both` stays in the set because the LINKING tier
is where a schema match or a human can justify one — a claim about two modules, made where
both are visible, which is exactly what a single module's analysis cannot make.

**`protocol`** — `http`, `soap`, `grpc`, `kafka`, `jms`, `sqs`, `pubsub`, `graphql`,
`websocket`, `sse`, `amqp`, `pulsar`, `rsocket`, `temporal`, `eventbus`, `actor`,
`in_process` (an in-process dispatch with no wire, spec 2026-11-05 §3: the protocol of the
hops such a catalog gives, never of an endpoint row). `message` is
retired: it was reserved and never declared by any shipped catalog, so nothing migrates.
The broker family is the protocol because linking gates on protocol equality (DR-5), and
a Kafka topic can never be answered by an SQS queue.

**`graphql`, `websocket` and `sse` are HTTP-ADJACENT and are still their own protocols,
not flavours of `http`** (Phase 2H). [D01](D01-graph-schema.md) §3's wire identity is
protocol-scoped, and none of the three *is* an HTTP route: a GraphQL schema is N boundaries behind one
POST path, a WebSocket connection fans into N destinations, and an SSE stream is a route
whose return type turned it into something a request/response comparison cannot match
against. They were declared in one edit because the set is closed (NFR-5) and all three
are live today: `graphql` from the annotation and schema catalogs, `websocket` from the
WebSocket/STOMP catalogs, `sse` only ever by RECLASSIFICATION — no catalog derives an
`sse` row, `protocol_hint` moves one there ([D02](D02-catalog-schema.md) §2).

**`amqp` and `pulsar` were added in one edit** (Phase 2O Task 1, `domain/closed_sets.py`),
for the reason the three HTTP-adjacent members above were: the set is closed (NFR-5), so a
member a later task needs costs one line now and a schema change if it arrives alone. Each
is its own protocol on the same DR-5 argument — an AMQP exchange can never be answered by a
Pulsar topic, and neither is a JMS queue, which is why Spring Cloud Stream's `rabbit: jms`
stopgap migrated to `rabbit: amqp` in the same phase. Both are live: `amqp` from
`@RabbitListener` and `RabbitTemplate`, `pulsar` from `@PulsarListener`. *This list omitted
both from Task 1 until the 2O documentation sweep — a §5.1 violation, recorded rather than
quietly corrected, because the code shipped the members and the schema document did not say
so.*

**`rsocket` was added alone** (F2 §3.6), which the paragraph above says costs a schema
change: this is it, and the member, this list, [D06](D06-bundle-format.md)'s verbless table
and `docs/COVERAGE.md` moved in one edit. Its DR-5 argument is the same — an RSocket route
can never be answered by a STOMP destination — and until it existed, an RSocket controller
was published as `websocket`, a wrong-PROTOCOL fabrication `docs/COVERAGE.md` had stated in
place since `A-C1`. What kept it open was that **Spring does not distinguish the two on the
class at all**: measured
(`scripts/probes/w16_rsocket_versus_stomp.md`), `SimpAnnotationMethodMessageHandler.isHandler`
and the reactive handler's default bean predicate both test `@Controller`, so no fact about
the class could ever separate them. The fact that does is which handler auto-configuration
would register, which is a dependency fact.

**`control_flow_kind`** — `sequential`, `conditional`, `alternative`, `loop`, `handler`

**`format`** — `json`, `protobuf`, `avro`, `xml`, `string`, `bytes`. What is on a
channel's wire ([D01](D01-graph-schema.md) §3's `endpoints.format`), inferred and never
a property of a payload *type*. `json_schema` is **reserved**: the value is named here
so a catalog cannot quietly claim it, and a catalog that writes it is refused by name
rather than read as something adjacent — JSON Schema and XSD are out of scope, and the
refusal is what keeps "we do not do this yet" from arriving as a silent `json`.
`format_resolution` beside it takes no set of its own: it reuses `resolution` above.

**Two values have no version-1 fact producer, deliberately.** `syntax` is the day-one
on-ramp for a second language's tree-sitter tier; `llm` is required by
[M01](M01-overlay.md)'s claim machinery even though model overlays never become facts. Both
are retained by declared intent — this note exists so neither reads as dead and gets
removed.

---

## 5. Fact kinds

Fifteen. Every one exists because a stated requirement consumes it (NFR-6).

| Kind | Carries | Consumed by |
|---|---|---|
| `module` | Identifier, kind, languages, source sets, output directories, **classpath tiering**, `lookup` (`jvm` by default; `c3` where methods are found by Python's method resolution order), `entry_points` (the programs a Python build declares, program name to target as written, `{"sextant": "sextant.cli.app:cli"}`, from `[project.scripts]`, `[tool.poetry.scripts]` and `console_scripts`; `{}` where it declares none, `null` for a build system with no such table — design 2026-11-06-reading-decorators §7a; the target is not a symbol here), active catalogs, and **who answered for the dependency set** (`dependency_source`: `maven` where the build tool's own resolved compile classpath did, transitives included; `declared` where this analysis read the POM chain itself, with `dependency_source_reason` saying why the build tool did not — 2026-10-21) | Dispatch tiering, noise filtering, coverage |
| `symbol` | Identifier, construct kind, enclosing symbol, **typed signature** (§5a), visibility, **declaration modifiers** (§5a), range | Symbol graph, shapes, endpoints, class diagrams |
| — | **`visibility` is four-valued** (`G-73`): `public`, `protected`, `package` or `private` — the four access levels a declaration can have, closed by `Visibility` (NFR-5). For a NESTED type this is the class file's OWN word, which is the coarse one: a `private` or `protected` nested type states that modifier in `InnerClasses` (JVMS 4.7.6) only, and the class file itself writes a private nested type package-private and a protected one public. Recovering the source modifier is `OI-51`; until then a nested type's visibility is its outer word. | Member-exposure rules (D02's `mapping.members`), endpoint derivation |
| — | **`parents_unread` is set on a Python class whose written bases stop early** (`{reason, detail}`, absent otherwise): `reason` is one word of the general list (`terms.REASONS`) — `not_readable` for a base the file binds to a value, a call or two different things, `external` for a base name nothing in the file binds (a star import leaves one) — and `detail` is text for a person (`base 1 'Base' is a value, not a class name; parents from here on are not read`). No code branches on the detail. `superclass` and `interfaces` hold the bases before that one. | Method lookup (`c3`) |
| `relationship` | Subject, object, relationship kind | Hierarchy, dispatch, class diagrams |
| `occurrence` | Symbol, range, enclosing symbol, role | Type-reference edges, `uses` |
| `annotation` | Target symbol, annotation symbol, **argument values**, retention, and — for a type-use annotation on a field or a type — **`type_path`** locating it within the type reference | Every endpoint engine |
| `type_header` | **A DEPENDENCY type's place in the hierarchy, read from its class-file header in the resolved classpath** (2026-10-21, user decision A): symbol (the library's own coordinate and version), construct kind, superclass, interfaces, class-level annotations in the `annotation` fact's own `use` shape, and the `origin` jar. Emitted for every type the module's own classes refer to and did not compile, then transitively up each one's superclass and interfaces; a type in no jar on the classpath (the JDK's) gets none, so the catalog's declared roots stay the JDK boundary. **No member of the type is read** — no method, field, body or call site — so method lookup is untouched and the type stays "not scanned" to every consumer asking about its methods (on the JVM; a Python library class a module class extends has its method bodies read, below). **A kind of its own, deliberately**: were these `symbol`/`annotation` facts, the engines minting endpoint rows would see a library's `@RestController` or `CrudRepository` as this module's (measured risk). Only the type lattice reads them: `superclasses`, `implementations`, and `error_advice`'s class-annotation lookup. **Python (2026-11-06, ruled A, "like Java"):** the same fact and the same meaning, read from the installed environment and the pinned typeshed copy instead of a classpath (M03 "Libraries"): a header for every library type the module's facts name (a class, or a module, which is a type, ruling R4), and for every library class a `static` call names as a member of its module (`fastapi/applications#FastAPI` gives `fastapi/applications/FastAPI#`; a member that is no class gets none and is not counted unlocated, ruling R17), then up each one's bases; `superclass` is the first written base and `interfaces` the rest, in written order, as the scanner maps a module class's (`object` is not written, and is the boundary, as the JVM's root type is); no `annotations` (a decorator is a call); `origin` is the distribution's PEP 503 name, or `typeshed@<commit>/<stub package>@<version>` where the type file is typeshed's (`typeshed@13ffe24…/requests@~=2.33.0`; the standard library is the stub package `stdlib`, at the environment's Python version), and `version` the installed version (`.` for the standard library). A library class whose bases are not all read (§5a `parents_unread`) gets no header, since the fact has no key to say so: a lookup reaching it ends there. The `c3` lookup reads a header's parents to place it, and ends at it where its methods are not read. **A Python header's class body is read (fact schema 12, plan 2026-11-08 task 9c and its review C2):** by the scanner's own reader (`file_facts`) over the library module with every function body left out and only the module-level names the header classes use, so its names, their values, the calls that made them and the module-level names they use are ordinary `symbol` (field and `<clinit>`), `field_write` and `call_site` facts of the header document, read by every consumer as a module class's are. No class `symbol` is written. **The names a header class's functions set on the object (fact schema 33)** are field `symbol` facts too, `static` false, `enclosing` the function that sets them: `self.x = v`, `setattr(self, "x", v)`, `self.__dict__["x"] = v`. A name worked out when the program runs (`setattr(self, name, v)`) is the one field `__dict__`: such a class may have any name. No `field_write` is written for them. **A library class a module class has in its lookup order (one of the bases the module's classes write, or up their bases) has its functions' bodies read (fact schema 22, ruling 2026-11-23 option B):** each method, and each nested function and `lambda` in one, is an ordinary method `symbol` of the header document with its `call_site`, `method_return` and `field_write` facts, in the shapes a module method's body gets, so a consumer reads it as a module method (`super().dispatch(...)` is its `special` call). The methods of every other header class stay unread: no method `symbol`. The header itself carries `methods` (`{name, returns, parameters}`, each function and constructor the body defines, `parameters` its parameters with the receiver taken, each in the §5a `Parameter` form of a module method's `symbol.signature` (name, kind, `declares_default`, type; fact schema 29, U1: a keyword argument binds to the parameter it names when an overload is chosen); absent where the body was not read, which is how a reader tells "declares nothing" from "not read"; a library MODULE's header lists the module's functions that a call of the module's facts, or of a read library body, names (fact schema 33, approved by the user 2026-12-26), and not its other functions) and `keywords` (the class statement's keyword arguments, as a module class's `symbol` fact carries them, `symbol.keywords`). A class only a whole-module read answers, and every JVM header, carries neither. **A Python header also carries `type_parameters`, `supertype` and `generic_interfaces` (fact schema 29, U1), with the keys and meaning of a module class's `symbol` fact (§5a):** its type parameters in order (no bounds read) and its written parents with their type arguments, where it has any (`class dict(MutableMapping[_KT, _VT])`), so a reader fills `dict[str, Client]`'s `_VT`; absent where none. A class a read body calls gets a header, as one a module's call names does, and so does a class a header method's written return names (`Iterator`, from `list.__iter__ -> Iterator[_T]`; U1). No other method body is read. **The rows rule:** a row a derivation mints from a read library body (an endpoint whose caller, or else whose handler, is in that body) is the library's, not the module's, and `drop_borrowed_endpoints.sql` drops it, as it drops a sibling's (F4 §5.2) | `type_hierarchy`, `supertype_dispatch`, the throwable walk, `@ResponseStatus` on a handled exception's class |
| `call_site` | Caller, target (owner, name, descriptor), `invoke_kind`, `ordinal` — the v1 control-flow position — `receiver`/`result` value ids, `receiver_parameter` (the receiver as the enclosing method's parameter N where it is one, absent otherwise), `receiver_field` (the static field a `getstatic` receiver was read from, absent otherwise), `dominator`, `on_every_exit`, `post_dominator`, `reaches_return` and `loop_group` (the call's place in the method's control flow, rule 9), structured `arguments`, and on a Python site `guards` (the undecided tests it runs under within its body, fact schema 13) and `compared_with` (the texts a read's value is only compared with, fact schema 26) | Call edges, dispatch, traces, endpoints |
| — | The invoke-kind set includes **`throw`**: a throw site is a call-site-shaped observation whose target is the thrown exception type. It is what gives traces their `throws` terminal. | Trace terminals, blast radius |
| `field_write` | The writing method's symbol, the assigned field's symbol, EITHER the source parameter's ordinal OR the value it was written from — a constant, or the call whose result it is — and, on Python, the `guards` the write runs under and `replaceable` | The field resolution ladder (2F), the value walk's sixth edge |
| `constant` | Symbol, value | Topic and URL resolution. **`value` keeps the type the class file recorded** — a JSON string, number or boolean — because a consumer resolving an address needs the string and one reading a port needs the number, and flattening either to text would put a re-parse between the reader and the class file. **A non-finite double or float arrives as its Java spelling in a STRING** (`"NaN"`, `"Infinity"`, `"-Infinity"`): RFC 8259 has no literal for them, so writing one unquoted makes the fact file invalid for a conforming reader. The field's own descriptor distinguishes that from a String constant reading `NaN` |
| `string_literal` | Document, range, enclosing symbol, value | Endpoint literals, log-line search |
| `config_entry` | `key_raw`, `key_path`, `value`, source document, `doc_index` (§5c) | Configuration resolution |
| `dependency` | Coordinates, scope, tier | Classpath tiering, library identity |
| `deployment` | Service name, ports, kind, source | System linking |
| `declared_contract` | Protocol, wire identity, references to `declared_shape` facts, **whether the build consumes it** | Endpoint catalog, drift |
| `embedded_descriptor` | The schema holder's symbol, the schema format, and the payload **verbatim and unparsed** (§5d) | The descriptor interpreter, which is the only thing that reads it |
| `declared_shape` | Shape identity, owning contract, fields — wire name, **field number where the format has one**, wire type, required, default | Drift comparison, gRPC and message matching, DR-4's embedded-descriptor check |
| — | **Interpreter-emitted, never extractor-emitted** (§5d): the one place that understands a schema format turns `embedded_descriptor` payloads and schema files into these, so no scanner in any language links a schema runtime. | — |

### 5a. Typed signatures and type references

**Signatures are structured, never display strings.** A method symbol carries an ordered
parameter list — each entry holding the parameter's name where the class file provides it,
its **type reference**, and its annotations inline — plus a return type reference. A field
symbol carries its type reference the same way. This is where "the request body is the type
of the parameter annotated `@RequestBody`" becomes a field read rather than a positional
join, and where a parameter's annotations attach without the parameter needing a symbol of
its own. (The SCIP parameter descriptor exists for the rare case of naming one from
outside — a curation, say — and is deferred until something needs it.)

**A field symbol also carries the declaration modifiers that decide whether it reaches a
payload at all**, as `modifiers.static` and `modifiers.transient` — joined in W7 by
`modifiers.final` and `modifiers.volatile`, which say whether the value can change at all
and whether the language was asked to publish that change across threads — a value bound to the type
rather than to an instance, and a declaration the language marks as not serialized. Neither
is visibility and neither is nullability: a public constant is as public as any field and is
on no payload, so a shape pass filtering on what it already had would have to guess. Both
flags are always written on a field fact, because an absent one cannot be told apart from a
scanner that does not report the modifier. **A compiler-synthesized field is not a
declaration and produces no fact at all** — a modifier would say "somebody wrote this and it
stays off the wire", where the truth is that no source file contains it.

**A method symbol carries the same `modifiers` slot with a different set of keys** —
`modifiers.static` and `modifiers.synthetic`, and from W7 `abstract`, `varargs`, `final`,
`native` and `synchronized`. **A Python `async def` adds `async: true`** (fact schema 29, U9,
ruled by the user 2026-12-08; the role of Kotlin's `suspend`): its call gives a coroutine, and
the facts read that call as its written return, the value awaiting it gives, so `await` on it
reads nothing further (`awaited` below); absent on every other method and on the JVM. Two of
those answer questions nothing could ask before:
`abstract` tells an interface's `default` method from its declared ones, which emitted
IDENTICAL modifiers until it existed; and `varargs` is the only thing separating
`f(String...)` from `f(String[])`, which compile to one descriptor — so a call passing three
strings and one passing an array read as the same declaration. `native` is not `abstract`:
both mean "no body here", one says the code is elsewhere in this language and the other
outside it. **A TYPE symbol carries the slot too**, with `abstract` and `final`. The pairs
differ because the constructs do not share a vocabulary — because the two constructs do not share a
vocabulary. `transient` is deliberately absent: its class-file bit is `ACC_VARARGS` on a
method, so writing it would report every varargs method as not-serialized. The pair answers
one question, asked by any rule that enumerates a class's EXPOSED members (D02's
`mapping.members`): `static` is bound to the type rather than to an instance, and
`synthetic` is compiler machinery nobody wrote — a covariant-return bridge (`ACC_BRIDGE` is
folded in, since javac sets the two together), a lambda body, an accessor minted for a
nested class's private member. **Unlike a synthetic field, a synthetic METHOD does produce a
fact**, on purpose: the effective-annotations inheritance walk's bridge rule can only
recognise a bridge by seeing it, so the flag — not omission — is what lets a later pass tell
one from a method a human declared. Both keys are always written, for the field rule's
reason, and a reader supplies `false` for a scanner that reports neither. A Kotlin
`$default` bridge — the `static synthetic <fn>$default(receiver, <fn's slots…>, int mask,
Object marker)` kotlinc emits beside a function with default arguments — is emitted with
`modifiers.synthetic: true` AND `bridge_of: "<fn>"`, and its return and the function's own
slots carry the types the FUNCTION declared rather than Java's rule (`OI-81`). **A Kotlin
`DefaultImpls` holder carries the same key on each body** (`kotlin-defaultimpls`): an
interface with a default method body compiles to a nested `<Iface>$DefaultImpls` class —
`public final`, NOT synthetic, no fields, no constructor, every method `static` with the
interface at descriptor slot 0 — and that class's TYPE fact carries
`implements_default_of: "<Iface>#"` (spelled as `enclosing` spells a type, and for the
holder naming the same type `enclosing` does; the key is the statement), while each of its
methods carries `bridge_of: "<interface method's name>"`, which for the `$default` bridge
kotlinc puts inside the holder is the function's name, as it is anywhere else. The holder is
recognised from all three of its name, the `InnerClasses` entry naming the interface as its
outer class, and every method having that shape with at least one present — a hand-written
nested class of that name fails at its own constructor. A method's `bridge_of` states that
method's own shape and the type's `implements_default_of` states every method's, so a
consumer reads the first beside the second. The holder's own `@Metadata` is a
synthetic-class kind and declares no function, so a body's slots and return keep Java's
rule: the declared types are in the INTERFACE's metadata, and the scanner reads one class
at a time. `bridge_of` appears on no fact but those two shapes, and `implements_default_of`
on no fact but the holder's; `resolve/base/dispatch.py` reads the pair, making a holder body the
candidate for an interface method that declares no body of its own (COVERAGE §5.13). A Kotlin extension function's receiver (`fun String.shout()`) —
descriptor slot 0 of the static method a top-level extension compiles into in its file
facade, and of a member extension's instance method alike, and the first slot after the
owner in its `$default` bridge — is published as a parameter carrying `receiver: true`, with
the declared value parameters laid from the slot after it; absent means false, as
`bridge_of` is absent rather than null, and the receiver slot's own type keeps Java's rule
(`kotlin-extension-functions`).

**A Kotlin lambda class carries `lambda_body: "<body method's bare symbol>"` on its type
fact** (spec 2026-09-19 §3b): a class whose superclass is `kotlin/jvm/internal/Lambda`,
`kotlin/coroutines/jvm/internal/SuspendLambda`, `kotlin/jvm/internal/FunctionReferenceImpl` or
`kotlin/jvm/internal/AdaptedFunctionReference` names the method the author's statements
compiled into — `invokeSuspend(Object)` for a suspend lambda (its `invoke` only builds the
continuation), else the one non-synthetic `invoke` (the erased `invoke(Object)` is the
compiler's bridge). A function reference (`GET("/orders", ::listOrders)`) compiles to a
`FunctionReferenceImpl` subclass in both lambda modes, with no `invokeSuspend` even when the
referenced function suspends: its typed `invoke` is the body, and that body's own call to the
referenced function is the trace layer's to follow — the fact states the object the framework
invokes, never the method it delegates to. The value is spelled as a `lambda` argument's `symbol` is (§5a's bare
descriptor path, `owner#name(sig_…).`, no module coordinates), so it joins to
`call_sites.arguments[].symbol` and to the body's own symbol fact by descriptor suffix.
Measured on kotlinc 2.2.0 (`scripts/probes/cp23_kotlin_call_shapes.md`): plain lambdas
compile to `invokedynamic` by default and to classes under `-Xlambdas=class`; **suspend
lambdas compile to classes in both modes**. Absent on every other type. Like `bridge_of`, it
is the extractor stating its own compiler's mechanism on the declaration it scans; the
resolve layer joins on the key and names no language. **The type-fact KEY `lambda_body` and
the scanner CAPABILITY named `lambda_body` (9.17, `Capabilities.java`) are two things that
share a spelling:** the capability is the `implementation` a `dynamic` call site carries — an
`invokedynamic` lambda's body — while this key sits on a CLASS the compiler emitted in place
of an `invokedynamic`; a module scanned with the capability and no such classes has the
string in its manifest and the key on no fact. A non-capturing class-compiled lambda is a
singleton the call site reads as `GETSTATIC …$1.INSTANCE`, an `enum`-kind argument (§5)
naming the same class, and `resolve/base/effective_calls.py` projects that form the same way.

**A type-use annotation attaches to the type reference it annotates, not to a flat fact.**
A method has more than one type reference — the return type, and each parameter — so the
annotation alone does not say which one it belongs to the way a field's single reference
does; only the position it was read from does. A parameter's entry therefore carries a
`type_annotations` list alongside its declaration-level `annotations`, and the signature
carries a `return_type_annotations` list alongside `returns`, each entry holding the
annotation `use`, `retention`, and `type_path` — the same three things a flat `annotation`
fact carries for a type-use annotation on a field, minus the target it would otherwise need
to name. Collapsing "the return type is nullable" and "the parameter is nullable" into one
undifferentiated fact is the ambiguity this placement exists to remove.

**A type reference is a symbol reference plus optional type arguments, recursively.**
`List<OrderLine>` keeps `OrderLine`; `Mono<ResponseEntity<OrderResult>>` keeps the whole
chain, verbatim. **The scanner records what the descriptor says and never unwraps.**
Whose knowledge is it that `Mono<T>`'s wire payload is `T`? Reactor's — framework
knowledge, so unwrapping is catalog data ([D02](D02-catalog-schema.md)) applied by
[M04](M04-resolver.md) at shape-rooting time, never baked into facts. Occurrences keep a
deliberately small role set — `read`, `write`, `import`, `generated`, `type_use` — for
body-level uses only; signature-level type uses come from the structured signatures.

**A symbol fact's `line_start` and `line_end` are the extent of its CODE, and `0` means the
class file states no line.** They come from `LineNumberTable` (JVMS 4.7.12), which maps
bytecode offsets to source lines — so the first line a method can state is its first
STATEMENT, with its signature and any annotations above it. A construct with no code states
nothing: a class carries no such table, an abstract or native method has no `Code` attribute
to hold one, and a field has neither. Source lines are numbered from 1, so `0` can never
collide with a real answer. Deriving a class's line from the minimum over its members would
land on whichever member sorts first rather than on the declaration, and is not done — though
a compiler that maps a class's IMPLICIT constructor to its declaration line, as javac does,
makes the answer reachable through that constructor.

**A parameter's `name` is whatever the class file states, and absent when nothing does.** Two
attributes can state it and they are not equals: `MethodParameters` (JVMS 4.7.24) describes
PARAMETERS and wins, while `LocalVariableTable` (4.7.13) describes every local and happens to
cover them, so it fills only what the first left empty. A local's slot is not a parameter
index — a `long` or `double` takes two slots (JVMS 2.6.1) and an instance method's slot 0 is
the receiver — and a slot is reused once a variable leaves scope, so the entry taken is the
one whose scope begins at the method's first instruction, which only a parameter's does.

**A parameter's type reference comes from the `Signature` attribute wherever the
declaration has one**, exactly as a return type's and a field's already did. The erased
descriptor has lost every type argument and every type variable by the time it is read:
`accept(List<String> names, T item)` is written `(Ljava/util/List;Ljava/lang/Comparable;)V`,
where the elements are gone and `T` has become its own bound. The attribute is the only
place either survives, so a parameter reads from it and falls back to the descriptor for a
declaration that carries no attribute at all — which is precisely a declaration with nothing
generic to lose. A type reference's `symbol` may therefore be a bare **type variable** (`T`),
which is not a class and is recorded by the name the signature gives it, never resolved to
its bound; the return position has always been able to yield one.

**A type written as values alone keeps its values, as `literals`** (fact schema 35, approved
2026-12-28): `Literal["queue", 3]` is `{symbol: typing/Literal#, literals: ["queue", 3]}`. A
negative number and an enum member are no plain value: one among the entries leaves the key out,
as every other type does. A type argument keeps none (`Event[Literal["a"]]` is an `Event` of a
`Literal`): the values choose an overload by a parameter's own type. Python only: a JVM signature has no such type.

**The descriptor's own symbol is kept beside the signature's, as `erased_symbol`.** The two
differ only for a type VARIABLE: the signature names the variable, which is what a generic
substitution binds, while the descriptor names what it erases to. **A type variable's name is
scoped to the declaration that introduced it** — an interface may call it `E` where its
implementation calls it `T`, for one method — so it can never be compared BETWEEN two
declarations, and every consumer that keys or looks a type up by a parameter reads
`erased_symbol` instead. It is written on every parameter rather than only where the two
differ, because a JSON path wildcard drops elements whose key is absent and a shorter list
silently misaligns against the parameters it describes.

**`kind` says how a call fills a parameter** (user ruling A, 2026-11-06), where a language
has more than one way: `positional_only`, `positional` (by place or by name),
`var_positional` (the positional arguments left over, `*args`), `keyword_only`, or
`var_keyword` (the keyword arguments left over, `**kwargs`). The Python scanner writes it on
every parameter, in Python's own order of the list (`self` or `cls` taken by the receiver is
not one); the resolver binds a call's arguments by it (`argument_slots.parameter_slots`). Optional
and absent on every JVM parameter, which a call fills by place. Strictly additive, as
`keyword` was, so the fact schema version did not move.

**The two lists are matched by the class file's own parameter flags, never by counting.**
JVMS 4.7.9.1 permits a signature to omit parameters that are implicitly declared, and a
compiler may also omit ones it synthesised — so the two lists can be different lengths, and
**the difference in length does not say which entries are missing**. Measured: an inner
class's constructor carries the enclosing instance FIRST and an enum's constructor carries
its name and ordinal FIRST, but a local class that captures carries its captures LAST, all
against a signature naming only what was written in source. Any rule based on the counts
alone is right for two of those and wrong for the third — and wrong there in the worst way,
putting a collection's element type onto an `int` in a fact that is perfectly well formed.

`MethodParameters` (JVMS 4.7.24) is what distinguishes them: the signature's entries go to
the slots flagged neither `ACC_MANDATED` nor `ACC_SYNTHETIC`, in order. **The flags are
evidence, not a definition** — `ACC_MANDATED` means *implicitly declared*, which is not the
same as *omitted from the tables*: a record's COMPACT canonical constructor flags every slot
mandated and omits nothing, so where the flags account for no slot at all they are saying
nothing rather than saying the method has no parameters.
The signature's entries are laid onto the slots flagged as neither, in order. **Where that
attribute is absent, or where the flags do not account for the difference, every parameter
keeps its erased type** — less specific, never wrong. A local class declared inside a static
method is the real case: it has captures at the end and no `MethodParameters` at all.

**A class or method symbol fact carries the formal type parameters it declares, as
`type_parameters`** — each an ordered `{name, bounds}` entry, the bounds being type
references like any other. The name and the position are what a generic substitution binds a
variable by: without them the `T` a parameter or return type now names refers to nothing.
Bounds are recorded exactly as the signature states them, `java.lang.Object` included —
javac writes `T:Ljava/lang/Object;` for a parameter declared `<T>`, so there is no
distinction between `<T>` and `<T extends Object>` to preserve, and an empty bound list would
otherwise mean either "unbounded" or "the scanner did not read it". Multiple bounds stay
multiple, in declaration order. **Emitted only where the declaration has any** — the same
"nothing generic, nothing captured" rule the generic supertype follows below, since most
classes and nearly every method declare none.

**A class symbol fact also carries its generic supertype reference, when the superclass
signature is generic.** `new ParameterizedTypeReference<List<OrderView>>() {}` compiles to
an anonymous class whose signature names that parameterized supertype, and the fact records
it as a type reference (above), never as a string — the same recursive shape a field or a
parameter carries, run once more here. This is the PTR carrier: a catalog-declared
`type_carrier` ([D02](D02-catalog-schema.md) §2h) resolves `List<OrderView>` through this
field rather than through the anonymous class's own declared type, which names nothing. An
ordinary, non-generic superclass carries no such field — there is nothing generic to
capture, and the relationship is still stated once, at `relationship_kind: extends` (§4).
This also pre-feeds `inherits` edges ([D01](D01-graph-schema.md)).

**A nested type carries `nest_host`, and a nest host carries `nest_members`** (JVMS
4.7.28/4.7.29). `nest_host` is not `enclosing`: for `A$B$C` the immediate encloser is `A$B`
and the nest host is `A`, and both are real answers to different questions. The top-level one
matters because `$` is a legal identifier character, so splitting a binary name on it reports
a top-level class genuinely named `Foo$Bar` as nested inside a `Foo` that does not exist.

**A type carries `unread_attributes`** — the names of attributes this scanner SAW and did not
read, a vendor's or one from a newer class-file version. By name only: reading the bytes would
mean guessing at a layout nobody published. It exists so "seen and not read" can be
distinguished from "not present", which is the distinction §2.3's ledger is built on.

**Two reserved file classes produce no type symbol.** `module-info.class` and
`package-info.class` have a class file's shape and a `this_class` naming no type any source
declares, so emitting a symbol for either put a phantom into the graph. `module-info` is not
read at all — module identity comes from the build's own coordinates, and `requires`/`exports`
say less than the build file already does. `package-info` IS still read, because it is where a
compiler puts a package's ANNOTATIONS and a package-level nullability scope (D02 §2e) is
declared through exactly that target; only its invented symbol is dropped.

**A SEALED type carries `permits`** — the complete set of types the language allows to
extend it (JVMS 4.7.31), emitted only where the declaration is sealed. It is the one place
"every implementation of this" is a closed answer rather than whatever a scan happened to
reach, which is what every other implementation question here is.

**A method's signature carries `throws`** — the types it DECLARES it can fail with (JVMS
4.7.5), in declaration order, and inside the signature rather than beside it because it is
part of what a caller must handle in order to call it. Omitted where a method declares none.

**A class symbol fact also carries the erased symbols of every interface it implements, in
declaration order, as `interfaces` — emitted only when non-empty** (the `implemented_interfaces`
capability, [M03](M03-scanner.md)): a receiver registered by its declared type
(`Subscriber.newBuilder(subscription, new RawPubSubReceiver())`) names no method by itself, and
`interfaces` is what lets a catalog join that type back to the single method the interface
declares.

**Interface satisfaction is extractor-computed, not a JVM-only notion.** A structural-interface
language (Go) has no `implements` keyword to read off the class file — its extractor derives
the same `interfaces` facts from method-set satisfaction instead. The
`interface_implementation` engine's join stays unchanged either way: it reads `interfaces`,
never how the extractor arrived at it.

**Presence and nullability are two independent flags, and both are two-valued.** A field
either accepts null or it does not; a field either has to appear or it does not. Neither
carries an `unknown` value — doubt about what we managed to work out is what `resolution` and
`evidence` (§4) are for, and duplicating them inside the value would let one fact disagree
with itself.

| | Means | Decided by |
|---|---|---|
| `required` | The field must be **present** in the payload | The contract |
| `nullable` | If present, its value may be **null** | The type |

**All four combinations are real, which is why one flag cannot serve.** JSON distinguishes a
field that is absent from a field present with value `null` — the same distinction JavaScript
draws between `undefined` and `null` — and OpenAPI models them as separate keywords for that
reason: membership of the `required` array, versus `nullable: true` in 3.0 or
`type: ["string", "null"]` in 3.1, which dropped the keyword to align with JSON Schema. A
field may be required-and-nullable (must appear, may be null) or optional-and-not-null (may be
absent, but never null when present).

**Nullability sits on the type reference**, so it reaches parameters and class members through
the same route their types do (§5a) — `@Nullable List<String>` is not `List<@Nullable String>`,
and only a per-reference value distinguishes them.

**In most languages the type system already answers it.** Kotlin's `String?`, Rust's
`Option<T>`, Swift's `T?`, TypeScript's `T | null`, and a Go pointer versus a value all decide
it outright. **Java is the awkward one**: every reference type is nullable by language rule, so
the ecosystem uses annotations to say "actually not" — and the same concept is spelled
`org.jspecify.annotations.Nullable`, `org.springframework.lang.Nullable`,
`javax.annotation.Nullable`, `jakarta.annotation.Nullable`,
`org.jetbrains.annotations.Nullable` and `androidx.annotation.Nullable`. Which spelling counts
is framework knowledge, so it is catalog data ([D02](D02-catalog-schema.md) §2e), never a list
in the scanner.

**Where the language's type system decides, the fact records that answer at `resolution:
resolved`.** Java's type system settles nullability outright: every reference type permits
null and every primitive forbids it. An unannotated Java reference field is `nullable: true`
at `resolution: resolved`, exactly as a primitive is `nullable: false` at `resolution:
resolved` — a consumer must handle null whether or not anyone wrote `@Nullable`, so the fact
is certain, not a weaker claim awaiting confirmation. `resolution` is not a stand-in for "was
this declared": [CONTEXT.md](../../CONTEXT.md) defines it as how certain a fact's *target* is,
with candidate-set semantics (`narrowed` — several targets, set complete; `partial` — several
targets, set incomplete) that a boolean has no analogue for, and `unresolved` is reserved for
a language where no type exists to answer the question at all — it does not arise on the JVM.
Whether anyone *declared* intent is a real, separate question, answered by counting annotated
fields against unannotated ones — it does not need its own per-fact flag, and one would make
every unannotated Java field look uncertain and downgrade every link built on it.

**Kotlin's nullability is in its type system, not an annotation**, so it arrives through
`ext.kotlin.nullable` (§6) — but the adapter **projects it into the shared field** rather than
leaving it in the extension. Nullability crosses languages; anything DR-5 compares cannot live
behind an extension read boundary. The projection reaches a method's `returns` (`G-63`) and,
since `OI-82`, each of a function's and a constructor's `parameters` — at every level of the
type reference, so `List<String?>` and `List<String>?` carry different `nullable` values on
different levels where the descriptor and the `Signature` attribute spell them the same.
Where the declared type and the signature disagree on shape, the reference keeps Java's rule
at that level and below: less specific, never wrong.

**A parameter that declares a default value carries `declares_default: true`** (absent means
false, as `receiver` is), read off `@kotlin.Metadata`'s `declaresDefaultValue` flag and aligned
exactly as the nullability projection is — never on a partial alignment. It is a shared field,
not `ext.kotlin`, because a binding rule compares it across languages: Spring's binder treats a
defaulted Kotlin parameter as optional (`MethodParameter.isOptional` → `KotlinDelegate.isOptional`,
spring-core 6.1.6), and a .NET extractor sets the same key from a parameter's `HasDefault` (R1,
2026-09-19). The Python scanner writes it on every parameter with `= ...` written (plan
2026-11-08-python-fastapi-inbound N1, approved by the user 2026-11-08). The model writes the
key back only where it is true, so a JVM fact file it rewrites keeps its bytes.

**A Python parameter carries the values its default and its annotation evaluate to** (N1, N2,
OI-328; approved by the user 2026-11-08), in the call-argument grammar (§5 `call_site`), the
two values `inspect.signature` gives a framework:

- `default`: the default's value, set wherever `declares_default` is. `limit: int = 10` is
  `{kind: number, value: 10}`; `db = Depends(get_db)` is `{kind: unresolved, source: n}`.
- `annotation_value`: the annotation's value, written only where it is not a plain type. An
  `Annotated[...]` is the result of the call that makes it (below). A name bound to a
  module-level type alias is `{kind: field, symbol: <the alias's field>}`, in this file or in
  another file of the module (`d: DbSession` is `{kind: field, symbol: app/deps#DbSession.}`).
  Absent for every other annotation, whose value `type` already says.
- **Where a `source` points.** A `def` evaluates its defaults, then its annotations, in the
  body that runs it, and the scanner writes their calls there: the owner type's `<clinit>`
  for a module function or a method (a module body or a class body), the enclosing function
  for a nested `def`. A `source` in either field names a call `result` of that body.
- **An attribute stored on another object is the call of its setter** (fact schema 34; no new key):
  `x.a = v` is `x.a=(v)`, the name a property's setter has, as `x.setA(v)` is on the JVM; its
  receiver names the object. `setattr(x, "a", v)` and `object.__setattr__(x, "a", v)` store as
  `x.a = v` does, and are the call they write too.
  A store on `self`, on a class or on a module is the `field_write` alone.
- **A subscript of a type form, evaluated as a value, is the static call
  `<form>#__class_getitem__`** (ruling R37), with one argument per index element in written
  order, each read as a type expression is; its result is the form.
  `Annotated[str, Query(max_length=3)]` is `typing/Annotated#__class_getitem__` with the
  arguments `{kind: class, symbol: builtins/str#}` and the `Query` call's result;
  `response_model=list[Item]` is `builtins/list#__class_getitem__(Item)`. The form is named
  where the subscripted name is one class of this file, a builtin class, a typing form or a
  library class; where it is none of these, or several, no call is written and the value is
  `unresolved`.
- **A module-level type alias** is `X = Annotated[T, …]`, `X: TypeAlias = …` or `type X = …`.
  A parameter annotated `X` has the type `T`. Another file's alias is read through that file's
  header (M03), and an alias of another file's alias ends at the type the last one is, never
  at the path of an alias, which names no class. A cross-file alias's `annotation_value` names
  its field whether or not the type it is can be named. **A `type X = v` statement is read as
  `X = v` is** (ruling R6): the same calls in `<clinit>`, a static field `X`, and a
  `field_write` of the result to it. Python evaluates `v` when it is first asked for (FastAPI
  reads it through `__value__`); that changes when it runs, not what it is.
- **`...` is the builtin constant it is**: `{kind: field, symbol: builtins#Ellipsis.}`
  (`Query(...)`, which means required), never `unresolved`.

**A Python class-body field carries its annotation's value the same way** (fact schema 11, plan
2026-11-08 task 9 review M1): `signature.annotation_value`, beside `signature.returns`, written
only where the annotation is not a plain type, by the rule above (`plain_name: Annotated[str,
Field(alias="P")]` is the `__class_getitem__` call's result). A class body evaluates a field's
value, then its annotation (PEP 526), so the calls are the class body's (`<clinit>`), after
the value's. Absent on every JVM signature and on every other Python symbol. **A `TypedDict` key
the typing specification lets be left out carries `modifiers.not_required: true`**: one written
`NotRequired[...]`, or any key of a class written `total=False` not written `Required[...]`
(either may be `Annotated`'s first argument). Absent everywhere else. **A class-body field only
an arm that never runs declares** (`if TYPE_CHECKING:`, `if False:`) carries
`modifiers.never_runs: true` (fact schema 12, task 9c re-review N2): still a symbol, no payload
field.

Absent on every JVM parameter: a Kotlin default's expression lives in the `$default` bridge's
body. Both fields are written back only where set. They moved the fact schema version to 8.

**Literal values have a typed model**: string, number, boolean, enum reference, **class
reference — captured as a symbol reference, not a string** — and arrays of these. This is
what lets a catalog's `response_arg: 2` on `postForObject(url, req, OrderResponse.class)`
resolve to a real shape root.

**An annotation is a literal value too** (capability 9.16). An annotation-valued argument
carries **its own `annotation` and its own `args`, recursively** — the same
`{annotation, args}` shape the enclosing use has, rather than a second vocabulary beside
it — so `@InboundChannelAdapter(poller = @Poller(fixedDelay = "1000"))` keeps the poller,
and `@RabbitListener(bindings = @QueueBinding(value = @Queue("orders")))` keeps the queue
name two levels down. It composes with arrays in both directions: an array of annotations
is how a `@Repeatable` annotation arrives at all, because **two or more of one repeatable
annotation on the same declaration are folded by the compiler into a single container
annotation holding an array of them** (JLS 9.7.5). `@Scheduled` twice on a method is one
`@Schedules({…, …})`, so before 9.16 a method with one schedule was readable and a method
with two carried no trigger at all.

The recursion is **bounded**, and says so where it stops. The language bounds it already —
javac rejects a cyclic annotation element type, so a chain cannot revisit a type — but a
class file need not have come from javac, and an unbounded descent is a stack overflow
mid-scan rather than a fact. The JVM mapping (capability 9.16) allows **five levels of
nesting below the outermost annotation**, comfortably past the deepest shape in the estate
(`@RabbitListener` → `@QueueBinding` → `@Queue` → `@Argument`, depth 3). Past it the value
is `{annotation: <fqn>, unresolved: "depth_limit"}`: the type was read off the descriptor
and is real, the arguments were never read and get **no `args` key** — an empty `args`
would be indistinguishable from an annotation genuinely written with none, which is the
silent truncation §8 forbids. Strictly additive: an engine that does not consult a nested
use sees exactly the keys it saw before, since a nested value previously produced no key
at all.

**A Python type reference is the type the code writes** (spec 2026-11-06 §3a, rule 1). Its
name is bound through the file's own imports, by path: the other file is not read.
`Optional[X]` and `X | None` are `X` with `nullable: true`. A union is the arguments of
`typing/Union#`. `type[X]` (and `Type[X]`) is `builtins/type#` with the argument `X`: the class object,
not an instance; a parameter's `erased_symbol` for it is `X`. `Annotated[X, …]` is `X`, and a
module-level type alias is the type it is written to be (above). A type variable is its bare name,
as on the JVM, and a PEP 695 type parameter (`def f[S]`, `class C[T]`) is also written in
the declaration's `type_parameters`. An annotation the file writes and does not bind keeps
its written text, bare (`Mystery`): it names no type (`names_a_type`) and is never
`typing/Any#`, in `type` and in `erased_symbol` alike. A type variable's `erased_symbol` is
`typing/Any#`, as a JVM one erases to its bound. A module-level alias of a name the file binds
to a module, a class or a function (`DecodeError = jwt.DecodeError`) is bound as that name is,
so it names the same type. An unannotated parameter is `typing/Any#`, the typing specification's rule. A name that two branches bind differently
(`try: import ujson as json` / `except ImportError: import json`) is a closed list: as a
type it is the union of both, and as a value it is a `merge` argument with one candidate
each. **A Python class's parents** are its written bases in order, the first as `superclass` and
the rest as `interfaces`, up to the first base the file cannot name as a class (a value such as
`Base = declarative_base()`, or a call); nothing after that base is written, so no later base
takes its place. The document is then `partial`, and `partial_reason` names the class and the
base, so "parents not read" is never mistaken for "no parents". **A written parent with type
arguments keeps them in the JVM's own fields** (OI-324 part 2, 2026-11-07): the first
parent's `RepositoryBase[Product]` is the class's `supertype`, and each later parent that has
type arguments is one entry of `generic_interfaces`, in written order; a parent without
arguments has no entry, the "nothing generic, nothing captured" rule. A class that declares
its type parameters by `Generic[...]` or `Protocol[...]`, or by the type variables of its
written bases (the typing specification's order), writes them in `type_parameters` by name,
as a PEP 695 class does; the `bounds` of a variable the same file makes are what its
`TypeVar("T", bound=Item)` writes (fact schema 36, 2026-12-30). A list of constraints is no
bound, and a variable imported from another file has none read: its `bounds` are empty. **A method's declared return type is
`signature.returns`, and a class-level annotation's (`client: HttpClient`, PEP 526) is its
field's `signature.returns`** — both written since Task 4, as a JVM method's return type is
in its descriptor and signature. No field was added for them (approved in principle,
2026-11-07; the smallest form is the one that already exists), so the fact schema version did
not move. `PY_SIGNATURE` (`(*)`) stays the descriptor of every Python method: it names the
method, it never carried a type. **A decorated name's field (`f = dec(f)`, design
2026-11-06-reading-decorators §3e) carries in `signature.returns` the type its decorators'
written signatures give what it holds** (fact schema 29, U4): `@functools.lru_cache(maxsize=1)
def get() -> Recorder` holds a `functools/_lru_cache_wrapper[Recorder]`, so another file's call
of `get` reads that class's `__call__` from its header; absent where they give none (an untyped
decorator, `-> Callable[..., Any]`). **A method's return written `Self` is kept as written** (user ruling,
2026-11-07): `signature.returns` is the bare name `Self`, a type variable as the JVM's are
written, never the class that declares the method. It means the class the call was made
through — for `Order.from_session(s)`, `Order`; for a call on the method's own receiver, that
class or any subclass — and a reader fills it per call. A qualifier written bare (`x: Final =
3`, `ClassVar`, `Required`, `NotRequired`, `ReadOnly`) gives no type: the field keeps its
written text, which names none. **A type named through another file of the module is named
by where it is defined** (round 1): a re-export (`from .order import Order` in a package
`__init__`), a module-level alias and a `NewType` of a class are followed through the
module files' headers to the class, or to a library's defining symbol where the chain leaves
the module, as a library re-export is (M03 "Libraries"); a name another file binds to a
module-level type alias is the type the alias is, and a name it binds to any other value
names no type here. The class itself carries `parents_unread` (§5 table): method lookup treats such a class as "parents not read" — its lookup ends with `external` — and never as "no parents". **Evidence:** every type a Python document states is written in source, so it is
`declared`, the word §5d gives a source origin. The document says so: `language` is the
source language and `class_major` is 0. No reference carries an evidence field of its own.

### 5b. The wire-type vocabulary

Shapes from code and shapes from contracts must be comparable field by field, so both
project into one small vocabulary — **the set of things serialisation actually
distinguishes**: `string`, `integer`, `number`, `boolean`, `bytes`, `array`, `map`,
`object` (a reference to another shape), `enum` — each with an optional format qualifier
(`int64`, `date-time`, …). Code shapes project into it from typed signatures (§5a);
declared shapes arrive in it already, because it is what schema formats natively say. A
Java `long` and an OpenAPI `integer/int64` meet in the middle as `integer/int64`. This
vocabulary is a closed set, and it is the comparison level of DR-5's structural matching
and FR-11's drift report — never Java types against spec types directly.

**A Python type reference carries the wire type the language fixes, and nothing else**
(plan 2 task 3), in the JVM's words: `str` is `string`, `int` `integer`, `float` `number`,
`bool` `boolean`; `list`, `set`, `frozenset`, `tuple`, `deque`, and `Sequence`,
`MutableSequence`, `Collection`, `Iterable`, `MutableSet` (`typing` and `collections.abc`
alike) are `array`; `dict`, `defaultdict`, `OrderedDict`, `Counter`, `Mapping` and
`MutableMapping` are `map`; a type parameter of the enclosing class or function (PEP 695,
`Generic[T]`, a function's `TypeVar`, and `Self` in a class) is `object`, as the JVM's `T`
is, so a generic model's `T` field stays open; every other class is `object`. `bytes`, `bytearray` and the classes of `datetime`, `uuid` and `decimal` have no wire
type: a serializer chooses the scalar each becomes, so a catalog's `known_types` says it, as
it does for a JVM `Instant`. `None` has none: written for a field it is a `null` on the wire,
for a return no payload, and the vocabulary has one word for neither. A special form (`Any`, a union, `Literal`) and a
written text that names no type have none either. `wire_format` is not set: the language
fixes no width. The projection reaches every level of a reference (`Optional[list[str]]` is a
nullable `array` whose argument is a `string`) and every reference a Python fact carries.

**An enumeration reaches the wire as `enum`, never as a record.** A type reference cannot say
which of the two it points at, so the answer comes from the referenced type's own
`construct_kind` (§4) — generic fact data, which is why the language-blind half may read it.
Expanded structurally the constants backing it become fields of a payload nobody sends; left
as the `object` its reference calls it, it marks its owner open and is reported as a gap in a
catalog that is missing nothing.

**A code shape's `required` is derived from presence rules, not from nullability.**
`declared_shape` fields carry it because schema formats state it outright — OpenAPI's
`required` array, protobuf field presence, an Avro union carrying a default. A shape rooted
from code works it out from the presence machinery its language offers: a `wrapper` declared
`optional` such as `java.util.Optional`, a TypeScript `?`, a Pydantic or Kotlin default
argument, `serde`'s `skip_serializing_if`, Go's `omitempty`, Jackson's
`@JsonProperty(required = true)`.

**Do not read a nullability annotation as a presence rule.** They answer different questions,
and Bean Validation's `@NotNull` is the trap: it constrains the *value* at validation time and
says nothing about whether the field may be omitted from the payload.

**DR-5 compares both flags, and must report a comparison that leaned on a partial one.** A
request contract missing a field the callee requires is a real defect; a contract whose
`required` we only inferred from a language default is not evidence that it is safe. That is
the general `resolution` rule, not a special case for nullability.

### 5c. Configuration entries

**One `config_entry` fact per key, one per configuration file.** The neutral pieces of a
config file, and nothing more:

- `key_raw` — exactly as written;
- `key_path` — normalized dot-joined segments; a YAML list normalizes to indexed segments
  (`foo[0]`, Spring's own canonical form and a neutral one);
- `value` — verbatim, always a string, never coerced — a value is a claim to resolve, not
  a typed answer;
- the source document and `doc_index` — the source file's YAML document index, which a
  multi-document file's `on-profile` activation needs to tell its documents apart.

**Entries are emitted in declaration order within their document, and that order is the
fact's implicit sequence.** No field carries it explicitly — a fact file is written in
declaration order (§7), so the load order the workspace already keeps (`rowid`)
reconstructs it losslessly, the same rowid-carried ordering `symbols` already relies on
for its own `seq`. This is what lets the layering pass see a file's keys in the order the
file wrote them, the same NFR-1 role `call_site.ordinal` states for instructions.

**The document's `language` column carries the FORMAT** (`yaml`, `properties`) for a
config file, never a language name. This is the same discipline that keeps `language`
itself off individual facts (§2): a field meaning one thing for a config format and
another for a programming language would be exactly the schema defect NFR-7 forbids, so
format reuses the one column rather than earning a field of its own.

**A reader is neutral: it never layers, never resolves, and never interprets a profile.**
Which files matter, in what order, and what a placeholder means, is the resolution side's
question, answered from catalog data ([D02](D02-catalog-schema.md)) — ingestion only
reads what is on disk into these fields.

### 5d. Embedded descriptors, and the one interpreter that reads them

```json
{"kind": "embedded_descriptor", "symbol": "com/example/orders/proto/OrderProtos#",
 "schema_format": "protobuf", "payload": "Cgtvcm…", "origin": "compiled"}
```

**The fact says one thing: "this artifact embeds this schema payload, verbatim."** The
emitter never parses it, which is what keeps schema-format knowledge out of every
scanner: a Go scanner emits it from a generated `rawDesc` literal, a Python scanner from
`serialized_pb`, a TypeScript scanner from protobufjs static output, and none of them
links a schema runtime to do it.

- **`symbol`** names the **holder** — the generated class a compiled payload was found
  in, the record's own name for one read off a schema file — in the bare type-descriptor
  grammar (§1). It is what a gap names when a payload cannot be interpreted, and one
  holder emits one fact: a protobuf file's messages all share their file's descriptor, so
  a fact per message would be one payload copied once per type.
- **`schema_format`** is `protobuf`, `avro`, `graphql` or `wsdl`. It names the schema
  LANGUAGE that described the payload, which is not the same question as what is on the
  wire: protobuf and Avro define an encoding, GraphQL defines a type system and leaves the
  encoding to the transport. [D02](D02-catalog-schema.md) §2c's rung 4 turns on exactly
  that distinction. `wsdl` covers both `.wsdl` and `.xsd` files, because they are one type
  universe and not two formats: a WSDL declares its payload types by embedding XSD in its
  `<types>` element, and an `.xsd` beside it is the same schema split across a file
  boundary by an `xsd:import`.
- **`payload`** is base64 for a binary format and the text itself for a textual one — a
  protobuf `FileDescriptorProto`'s bytes are base64; an Avro schema is JSON that was
  always JSON and travels verbatim, because re-encoding readable text costs a reader
  something and buys nothing.
- **`origin`** is `compiled` (the default, and what an extractor always emits) or
  `source` (a schema file in the repository). Where both declare the same shape, the
  compiled one wins: the artifact that runs is the authority (DR-4).

**`declared_shape` is the interpreter's output, never a scanner's.** One component reads
these payloads, and it is the only code in the system that understands a schema format —
so a format's rules are stated once, and a new language's extractor gains schema support
by emitting `embedded_descriptor` and nothing else.

Each such fact carries, beside its `fields`:

- **`symbol`** — the name the shape is *joined* by: the generated class a compiled
  payload travels as, so a payload type reference in any other fact meets it; the
  schema's own full name for a source-origin shape, which compiles to no class.
- **`schema_name`** — the schema's own full name (`sextant.orders.OrderRequest`),
  written for **both** origins, because `symbol` cannot be the identity across them.
  It is the one field on which a compiled and a source shape can meet, and therefore
  what DR-4's compiled-beats-source precedence compares.
- **`schema_format`** and **`origin`** — as on the `embedded_descriptor` this came
  from.
- **`evidence`** — `compiler` for a compiled origin, `declared` for a source one. The
  shape's whole field list carries the one tier; a schema does not state some of its
  fields more confidently than others.
- **`role`** — `query`, `mutation` or `subscription` where the schema names this type as
  the entry point every operation of that kind is addressed against; `operation` where
  the schema names the type as *being* an operation rather than a root operations hang
  off; and NULL for the ordinary payload types, which is nearly all of them. It is a fact
  and not a derivation because a schema may *rename* its roots, so which type holds the
  role cannot be recovered from the type's own name by anything downstream — and only the
  interpreter may read a schema format at all.
- **`operation`** — optional, populated only where `role` is `operation`: `{input_ref,
  output_ref, client_streaming, server_streaming}`. A gRPC descriptor `service` method
  fills every field, `input_ref`/`output_ref` naming the SAME descriptor's message shapes
  by their own `schema_name` (an intra-descriptor join, never a guess across universes);
  a WSDL operation (2I) leaves it NULL today, its output side unrecorded until a later
  task fills it. **Amendment (2O Task 4, `fact_schema_version` 1.0.0 → 1.1.0):** this
  field is new. The estate cost is re-analysis of every already-scanned workspace to gain
  it — accepted pre-gate, because every fact file already on disk still validates
  unchanged, with the field simply absent (D01 §7's cache-key rule already treats a
  `fact_schema_version` change as one reason a cached result may no longer be reused).

  **Correction (Step 0).** That bump was applied to ONE of the stamp's four producers —
  `domain/version.py`, which stamps `metadata.json` — and this field is written by
  `ingress/read/*`, which was left at `1.0.0`. So every `.proto`, WSDL, Avro and GraphQL
  document written since carries `operation` while stamping the version that predates it,
  and nothing detected the disagreement because the staleness gate reads `metadata.json`
  and never the documents. Step 0 removes the cause rather than the symptom: the stamp
  becomes an integer, the Java copy is deleted (the extractor is HANDED the value as a
  required option), and the two Python restatements import the one constant that owns it.

Per field: the schema's own `name` and the encoded `wire_name` (a protobuf `json_name`,
**read from the descriptor, never computed** — protoc puts the computed default and an
explicit override in the same place), `field_number` where the format numbers its fields
and NULL where it does not, the [§5b](#5b-the-wire-type-vocabulary) wire type and format,
`required`, `nullable`, the declared `default`, and the `item`/`shape_ref` references
that reach other shapes.

**The file is the failure boundary, and a failed file's CONTENT never publishes.** A
schema file the interpreter cannot read — text that does not parse, a name two
declarations claim, a construct the branch has no word for — publishes *none* of its
declarations rather than the ones read before the trouble, is named in the run's
`descriptors_not_interpreted` list, and never stops a sibling from being interpreted.
What differs between formats is only what a sibling is left holding, and it follows from
how that format's projection reaches another file rather than from a policy choice: **a
pointer to a shape this run did not publish stays an open reference** — a GraphQL field's
`shape_ref` into a file that parsed but could not be projected reads downstream as a
reference nothing answered — while a projection that **copies** what it names cannot
leave a pointer at all, so the failed file's declarations leave the type universe and a
sibling naming one becomes a dangling reference and its own gap. An XSD element typed by
a named `complexType` carries that type's *fields*, which is exactly the copying case: an
open reference there would have meant republishing a failed file's content under another
file's name. A file whose text never parsed declared nothing the module can see in any
format, so its names are not in the universe to be pointed at either.

### Why `module` is a fact and not a passing argument

[M02](M02-detector.md) works out the module inventory and the classpath tiering, and
[M03](M03-scanner.md) uses them. It would be easy to leave that in memory between the two.

It cannot be. **Three later components need it and never see [M02](M02-detector.md).**
[M04](M04-resolver.md) needs the indexed-set boundary to decide `narrowed` against
`partial`. [M07](M07-renderer.md) needs origin tiers to filter noise.
[M08](M08-exporter.md) must carry it in a bundle so [M06](M06-stitcher.md) can use it on
another machine. A stage resumed with `--from-stage` never runs the detector at all.

So the detector's conclusions are facts like any other, and travel like any other.

**What is CONSTRUCTED today, since Phase 2O Task 6** (before it, this record was defined
and written nowhere): the module's identity, kind, languages, source roots, output
directories, and **`dependency_coordinates`** — the `groupId:artifactId` coordinates the
module's build declares, which is what a catalog whose framework rule is conditional on a
library reads ([D02](D02-catalog-schema.md) §1's `detect.coordinates`). **Classpath
TIERING is still not written**: `classpath`'s own `ClasspathEntry` names a resolved
archive per entry, which the Gradle report carries and a parsed POM does not, and filling
it from Maven would mean inventing a path. The coordinate half is its own field for that
reason, rather than a half-filled entry list.

The two build systems also differ in REACH, and the difference is carried rather than
smoothed over: Gradle reports the resolved compile classpath, transitives included; Maven
reports the POM's direct declarations only. A coordinate absent from this list means "not
declared here", never "not on the classpath" — and an ABSENT module fact (an older
workspace) is a third answer again, which is why a gate reading it distinguishes empty
from missing.

The module fact's own `document` record is SYNTHESIZED rather than read from a file: the
stage that writes it may not touch the filesystem, so its `content_hash` is the hash of
the module identity it records and its `origin_entry` is the module's own coordinates
(never a machine path — §2's portability rule, which a filesystem root would break for two
checkouts of one module).

### `call_site` is the load-bearing one

The full shape, verbatim:

```json
{"kind": "call_site", "document_id": "…", "caller": "<method symbol>",
 "target": {"owner": "org/springframework/web/client/RestTemplate#",
            "name": "postForObject", "descriptor": "(…)…"},
 "invoke_kind": "virtual",
 "ordinal": 14,
 "receiver": 3, "result": 7,
 "arguments": [
   {"kind": "string", "value": "/billing/invoices"},
   {"kind": "unresolved", "source": 7},
   {"kind": "class", "symbol": "com/acme/orders/contracts/OrderView#"}]}
```

**`target.owner` may be absent for one case:** a `virtual` call that has a `receiver`. A
Python call on a value does not know the value's type when the scanner reads it. The scanner
leaves the owner out, and the resolver binds it later from the receiver's value id. Every
other `invoke_kind`, and a `virtual` call with no receiver, must name an owner.

**A Python call on a value the code fixes names its owner** (ruling R17, 2026-11-08). A value
is fixed by a construction (`app = FastAPI()`, `s = Session()`, a class of a library or of
the module, M03) or by a written `type[X]`. A name that holds a class object `X` (every write
to it is a call written to give `type[X]`) is called as the `virtual <init>` of `X`, with the
name's static field as `receiver_field`: `X` or a subclass is constructed, as `cls()` is
(R37). The call of a class through its module (`fastapi/applications#FastAPI`) stays the
`static` call the file writes, and the resolver reads it as the construction. The class gets a
`type_header` for that reading.

**`target.descriptor`** makes the target unambiguous. `owner.name` alone collides; two
methods named `execute` are not the same method.

**An `invokedynamic` has no receiver, so its `target.owner` names the bootstrap method's
owner** — `LambdaMetafactory`, `StringConcatFactory` — because that is the thing that says
what the site means, where the instruction's own name and descriptor describe only the call
site's signature. A `dynamic` site is recorded like any other: skipping it would leave every
`source` pointing at it dangling, and a string concatenation is a real producer.

**`implementation` is the optional symbol of the function this site's DISPATCH will run,
written only where the target does not already name it** (capability 9.17). It is the
canonical cross-language answer to "the call site names a mechanism, not the code" — a JVM
`invokedynamic`, and whatever another language's extractor finds in the same position. The
JVM mapping: an indy bootstrapped by `LambdaMetafactory` (`metafactory` or
`altMetafactory` — the gate is the OWNER) carries the implementation handle in
`bootstrapMethodArguments[1]`, and that handle's owner, name and descriptor become the
lambda body's symbol. It is a **bare** descriptor path, exactly like the `lambda` argument
kind and for the same §1 stability reason: a method reference is very often into a library,
and stamping the caller's coordinates onto `java/lang/String` would mint a different symbol
for `String::trim` in every module. **An in-module body therefore joins to its own method
fact by stripping that fact's module prefix**, which is the join every consumer of these
symbols already performs.

In Python, `Base.m(self)` in a class below `Base` carries it: `Base#m`. Its target is the one
`super().m()` names, and `super()` is a mechanism (the next class of the object's own order),
while a class named in the call runs its own method on every object.

Absent on every other call site, and that is a claim rather than a shrug: a
`StringConcatFactory` site's bootstrap arguments are a format recipe, not a method, so
there is no implementation to name and writing one would assert a call to code that does
not exist. Strictly additive — an engine that does not read `implementation` sees exactly
the facts it saw before 9.17.

**Why it is a field and not a better `target`.** Overwriting `target` with the handle would
make one column mean two things — a real method at a lambda site, a bootstrap class and a
call-site signature at a concat site — so a consumer joining `target` to method symbols
would silently match the first and silently miss the second. The bootstrap owner is also
load-bearing in its own right (it is what says the site is a lambda at all), and the SAM
name and descriptor on the instruction are the only record of the interface being
implemented. Both are kept; the body is added beside them.

**`invoke_kind`** is one of `virtual`, `static`, `interface`, `special`, `dynamic` — the
five JVM dispatch forms — plus `throw`, which the row above already names: a throw site is
a call-site-shaped observation whose target is the thrown exception type. It carries no
`name` and no `descriptor`, because there is no method: a throw dispatches to no body, and
an empty name would match nothing while looking like one.

**It gives traces their `throws` terminal by a path this paragraph used to misname.**
Until `G-52` was built it said the throw site is "what gives traces their `throws`
terminal" as if the catalog path did it, and measuring `resolve/passes/terminals.py` showed that
path never could: `rules.of(target)` keys on `owner_of(target)` — the callee's TYPE —
through direct owner, then supertype, then scanned package, and never reads `invoke_kind`.
A catalog rule naming an exception type would have classified the CONSTRUCTOR call, not
the exit. So `classify()` reads the site's `invoke_kind` first and returns `throws` for a
throw site directly, before any rule: how a method exits is a property of the instruction,
not of any library. The catalog path is unchanged and still produces no `throws`. The
false sentence was written when neither half existed and nobody could notice.

**`ordinal`** is the invoke's index within its method, assigned in instruction order and
therefore deterministic (NFR-1). It is **the v1 of the control-flow position** this schema
has always reserved a field for — enough for the call-graph phase to start from these
facts. `dominator`, `on_every_exit`, `post_dominator`, `reaches_return` and `loop_group` below are its **first enrichment** (fact schema 6,
spec 2026-11-02-per-path-truth rule 9): `a; b;` and `if (x) a; else b;` had the same facts
until then. They are still not the richer context a sequence diagram needs to show a `loop`
or an `alt` without lying about it (§8 of `GUIDELINES.md`): they say whether a call runs on
every path, never WHICH branch it is on. That structure — region, branch, depth — remains a
**later enrichment of this same field** (the spec's option B), and
[D01](D01-graph-schema.md) §7's schema versioning prices that re-extraction openly rather
than pretending it is free.

**`dominator`** is the `ordinal` of the nearest call site in the same method that ran — and
completed — before this one on EVERY path from the method's entry to it; absent where none
did. Following `dominator` from a call lists every call that always runs before it. Read off
the method's control-flow graph, exception-handler edges included, as the dataflow pass
already walks it (ASM's `Analyzer`). A handler is entered from the point BEFORE an
instruction in its range, because a call that throws has not completed: in
`try { a(); } catch (E e) { b(); }`, `a` is not `b`'s dominator.

**`on_every_exit`** is true where this call ran on every path from the entry to a normal
return (`*RETURN`), and false otherwise — including in a method with no normal return at all
(it always throws): an exception that leaves the method is not a normal return, and the value
it carried is never used.

**`post_dominator`** (ruled by the user 2026-11-03, "A: add post_dominator", while schema 6
was unshipped) is the `ordinal` of the nearest call site in the same method that runs — and
completes — after this one on EVERY path from it to a normal return; absent where none does.
Following it lists every call that always runs after this one before the method returns.
Exception-handler edges count as they do for `dominator`: in `try { a(); b(); } catch (E e)
{ … }`, the handler can skip `b`, so `b` does not post-dominate `a`. **A path that ends in a
throw reaches no normal return, so it constrains nothing, and a call from which every path
ends in a throw has no `post_dominator`.** That reading never proves too much: where `u` is a
call's `post_dominator`, a normal return is reachable from the call and every such path passes
`u`, so a run with the call reaches `u`. Absent therefore means either "no call follows on
every path" or "no normal return is reachable"; `reaches_return` tells them apart.

**`reaches_return`** (ruled by the user 2026-11-03, option A, while schema 6 was unshipped) is
true where EVERY path from the call's completion ends at a normal return, with exception edges
counted as above, and false where any path ends in a throw or loops forever. A reached `ATHROW`
counts as a path that may leave the method even where a handler covers it: which exceptions a
handler catches is a matter of types the pass does not compare, so the answer errs towards
false. A setter with no `post_dominator` and `reaches_return` true is one after which a run
returns: `if (tls) o.setSsl(true); return o;`.

**`loop_group`** (ruled by the user 2026-11-03, option A for review 3's M1, while schema 6 was
unshipped) names the loop a call is in: the non-trivial strongly connected component of the
method's INSTRUCTION graph — every normal and exception-handler edge, one node per
instruction — that holds the call, identified by the lowest `ordinal` of any site in it; absent
where the call is in no cycle. Two calls with the same `loop_group` can each run again after
the other; two calls without a shared group cannot reach back. That is exact for nested loops,
since an inner loop's instructions lie in the outer loop's component. Computed by Tarjan's
algorithm, one linear pass per method. `for (…) { use(o); o.setPort(443); }` puts the setter
and the use in one group, so the setter can run before a later use.

All five are written on every site the pass reaches, a throw site included (it shares the
ordinal sequence; a throw completes nothing, so it is no site's `dominator` or
`post_dominator`, has no `post_dominator` itself, and does not reach a return; it may be in a
loop like any site).
`on_every_exit` and `reaches_return` are written false as well as true, so **an absent one
means the position was not computed** — a reader treats it as undecided, never as "runs on
every path" or "reaches a return". Where the pass could not walk a body it emits no site at
all, so no field; an unreachable invoke keeps its ordinal and emits no site either — it would
have no `dominator`, no `post_dominator`, no `loop_group`, and `on_every_exit` and
`reaches_return` false — and so is no site's `dominator` or `post_dominator` and names no loop.

**`receiver` / `result`** are per-method value ids from a dataflow pass over the method's
bytecode — `receiver` is null for a static call, `result` is null for a void one. They are
**deliberately meaningless across methods**: chain reconstruction is a within-method join,
and a chain that crosses a method boundary stops honestly rather than being stitched by
proximity.

**`receiver_parameter`** is the other half of a null `receiver`: the index of the
enclosing method's parameter the receiver arrived as, where it is one — the same D00 §5
numbering the `parameter` argument kind uses, so `this` is not a parameter and
`lambda$routes$2(Spec)` has its `Spec` at 0. It is written only where there is an index
to write and is absent everywhere else, which is exactly where `receiver` is null today
for a parameter, a field and an unreadable receiver alike (combinator spec §10a). A walk
into a lambda body can then tell "this call is on the lambda's own parameter" from "this
receiver could not be read". Strictly additive: an engine that does not read it sees the
site it always saw.

**`receiver_field`** names the field a receiver was read from, where the receiver is a
`getstatic`, or a `getfield` on `this` (the `aload_0` of an instance method): `owner#name.`, the symbol a call ARGUMENT read the same way already carries
(the `field` and `enum` kinds below). `receiver` keeps the read's own value id, so every
within-method join is unchanged; but no other fact names that id, so a walk from the
receiver reached nothing before this key. Kotlin's file-level `val client = …` followed by
`client.config { … }` is the shape it exists for (2026-10-26): the `config` call's receiver
is now the binding `client`, which the walk follows to its writer as it follows the same
field read as an argument. Since 2026-10-31 a receiver read by `getfield` on `this` is named
too: a client a constructor stored in `this.client` and another method calls on — Hono's
`PrometheusBasedAsyncCacheLoader`, and the ordinary service shape — is the binding the walk
follows to the constructor's write (object-identity ruling 1 reads a field per object, and
`this` is the one object whose field writes are facts). A `getfield` on any other object
(`box.link`, or slot 0 of a static method, which is its first parameter) gets no key: naming
it would join that object's field to whoever wrote `this`'s. Absent everywhere else, and
strictly additive in the same way (`scripts/probes/fact_additivity/run.py`). **`receiver_field_kind`**
is `instance` on such a site, written only there: the symbol `owner#name.` reads the same for a
static field and a field of `this`, and a reader writing the call as source (`chain_text`) must
not write `Owner.name.call()` for `this.name`. Absent, a named receiver field is a static one.

**`arguments`** carries one entry per argument slot, resolved by walking the frame back to
each slot's source instruction. Without it, every endpoint path is unresolved — this is why
annotation arguments and call literals are first-class fields rather than something
recovered later. Kinds:

| Kind | Source instruction | Notes |
|---|---|---|
| `string` | LDC (incl. javac-folded constants) | the URL/topic carrier |
| `number` / `boolean` | constant instructions | a `number` is any number written, whole or decimal: which of a language's number types holds it is not recorded (fact schema 30, ruled 2026-12-22). The Python scanner reads a finite decimal; the JVM extractor does not read a `float` or a `double` constant, which stays `unresolved` |
| `enum` | GETSTATIC of a **named constant of its own type** | symbol reference — `HttpMethod.POST`. Structural, not `ACC_ENUM`: an enum-like — a closed set of static final constants typed as their own owner — reads as `enum` here too, deliberately, because libraries move between the two spellings without changing what a constant means. A Kotlin `object`'s `INSTANCE` and constants such as `BigDecimal.ZERO` match the same shape; the referenced type's own `construct_kind` settles true enum-ness (§5b), so the distinction is a join away rather than a guess made where the answer is not available |
| `class` | LDC of a class constant | symbol reference — the shape root |
| `lambda` | invokedynamic via `LambdaMetafactory` | symbol reference to the lambda's synthetic body method — method references resolve the same way. Also carries `captures`, the number of captured values that lead the body's parameters (below) |
| `instance` | NEW/constructor result | the concrete type's symbol — feeds PTR (§5a) and the one-hop body follow ([D02](D02-catalog-schema.md) §2h). Always carries `source`: the constructed value's id, which is also the `receiver` of that object's own `<init>` call site, so the follow is a join on one number rather than a search for a nearby constructor. A Kotlin lambda compiled as a class arrives this way; its class's type fact carries **`lambda_body`** (above, beside `bridge_of`), and `resolve/base/effective_calls.py` reads the pair as a `lambda` argument (R2, 2026-09-19); its non-capturing twin arrives as `enum` (`GETSTATIC …$1.INSTANCE`) and is read the same way |
| `field` | GETFIELD/GETSTATIC that is not the enum-constant shape | symbol reference — the field's own bare descriptor |
| `parameter` | a load of the caller's own parameter | `value` is the parameter's **index**, never the local slot holding it |
| `array` | an array construction reaching the slot (JVM: `ANEWARRAY`/`NEWARRAY` plus its `xASTORE`s) | `elements` carries one entry per element, each an argument of this same grammar. **One slot, not N** — a varargs call passes one array |
| `map` | a dict literal whose every key is a written text, written to a module-level name (Python; no JVM form: a Java map is made by calls) | `elements` carries one entry per key, in order, each an argument of this same grammar with its key in `keyword`; the last of two equal keys is kept. A new entry stored in it later in the module body (`S["k"] = v`) is a write of the name whose first element is the name itself, `{kind: field, symbol: S, keyword: "**"}`. A dict with any other key or a `**` is `unresolved`, so `elements` is never a partial map |
| `null` | ACONST_NULL | |
| `concat` | invokedynamic via `StringConcatFactory` | **an address the code ASSEMBLES rather than states.** `"/api/" + version + "/orders"` is not built in the bytecode: javac emits one instruction plus a RECIPE holding the literal parts with a marker per runtime value. `value` is the template — `/api/{}/orders` — and the hole is deliberately UNNAMED: a path variable's name was never part of the address (a server routes `/api/owners/42` to `/api/owners/{ownerId}` by POSITION and may rename the variable freely), so `{}` is what both sides share and naming it would invent one the class file often does not carry. What FILLS the hole is the concat site's own call-site fact, reached by `source` → `result` |
| `merge` | a value with SEVERAL producing instructions — a local reassigned on one branch | **one of these, chosen by nobody** (capability 9.19, spec `2026-10-21-merged-values-design.md`). `candidates` carries each producer in this same grammar, in instruction order, identical ones folded. The walk resolves a merge whose candidates share a ROOT — one is `x`, every other is a call whose receiver or argument is `x` — to `x`'s answers marked inexact (published at `partial`); any other merge stays `unresolved`, the Phase 2G ruling unchanged |
| `unresolved` | anything else | a first-class honest answer, never an omission. **A boxed constant** — javac's `<Wrapper>.valueOf(<prim>)` around a literal (JLS 5.1.7) — arrives as an `unresolved` with `source` naming that call, as a boxed varargs arrives as an `array` of them; `resolve/base/effective_calls.py` reads the eight boxing calls' constant argument in its place, so engines see the constant the source wrote (CP-55 row 22) |

**`<init>` is the canonical constructor call-site name every extractor normalizes to** —
Python's `__init__` maps in, and a language without constructors (Go has none) simply
never emits it. Readers already tolerate absence: it is a name compared, not a field
whose presence is assumed.

**`lambda` is the canonical cross-language kind for "this argument is that function"** —
every extractor normalizes its own mechanism into it: a JVM `invokedynamic`, a Go closure
or function value, a Python nested function or reference, a JS arrow or function
expression. `symbol` names the function's own method/function symbol — the bare
descriptor, exactly as the JVM extractor emits.

A `lambda` entry also carries **`captures`**: how many of the body's LEADING parameters
are captured values rather than the interface's own (combinator spec §10b). The JVM
mapping: the `invokedynamic`'s own argument count, **minus one when the implementation
handle is an instance kind** (`H_INVOKEVIRTUAL`, `H_INVOKESPECIAL`, `H_INVOKEINTERFACE`),
because that first captured value becomes the body's `this` and not a parameter; the
metafactory lays the body's parameters out captured values first, so the interface's
parameter `k` is the body's parameter `captures + k`. `-1` means the interface's first
parameter IS the body's receiver — an unbound instance reference used as the function.
Wherever this grammar recurs — an array's `elements`, a `method_return`'s `value` — a
`lambda` entry carries it the same way; every other kind never does. Strictly additive:
an engine that does not read `captures` sees the entry it always saw.

**`field` is the canonical cross-language kind for "this argument reads a declared
field"** — an argument that reads a declared field, carrying that field's symbol. The
JVM mapping: a GETFIELD/GETSTATIC that is not the enum-constant shape (the `enum` row
above) becomes `{kind: field, symbol: <the field's bare descriptor>}` instead of
`unresolved`; a Python attribute read or a Go struct-field read normalizes into the same
kind. Strictly additive: an engine that does not consult `field` treats it exactly as it
always treated `unresolved`.

**`parameter` is the canonical cross-language kind for "the argument is the caller's
parameter N, any language"** — the value was handed to this method, so it is knowable
only where the method was called, and `value` carries the index every language numbers
its parameters by. The JVM mapping: a load of a parameter's own starting slot becomes
`{kind: parameter, value: N}` instead of `unresolved`, joinable to the same index
`field_write.from_parameter` uses and to that position in the method's own signature
(§5a). It carries no `source` — a parameter is produced by no call in this method — and
it is deliberately **not** the local slot: a `long` parameter occupies two slots, so
index and slot diverge, and a slot is a JVM detail no other language shares. Strictly
additive: an engine that does not consult `parameter` must treat it exactly as it always
treated `unresolved` — the value is still unread, only its origin is now stated.

**`array` is the canonical cross-language kind for "this argument is an array built
here"** — a varargs call in any language that has one, and an explicitly written array
literal, which are the same call. `elements` carries the element arguments, each of them
an entry of this same grammar, so an element reads exactly as it would have read as a
single argument in the same position: a literal is `string`, a `@Value` field is `field`,
an unreadable expression is `unresolved` **with its `source`**. The shape is deliberately
**self-describing rather than unpacked**: one argument that happens to be an array, never
N arguments — unpacking would renumber every slot after it and make arity unreadable, the
same reason `unresolved` is an answer rather than an absence.

The JVM mapping (capability 9.15): an argument slot whose producing instruction is an
`ANEWARRAY`/`NEWARRAY` reads its `xASTORE`s and becomes `{kind: array, elements: […]}`.
It fires **only where the whole construction is readable** — a constant length, every
index a distinct constant, every index written, no store outside the window between the
construction and this invoke, and the array reaching no other invoke that might mutate it.
An array built in a loop, populated on a branch, left partly unwritten, or handed to
another method first is `unresolved` with no element list at all; an array arriving from
elsewhere keeps the `parameter`/`field`/`unresolved` answer its own producer gives it.
A **zero-length** varargs call is `{kind: array, elements: []}` — the empty list is the
fact, and it is the one place in this grammar where an empty value says something an
absent key would not, because "called with no values" is a different statement from "the
array could not be read". A **varargs call and an explicitly written array are reported
identically**, deliberately: javac erases the sugar at the call site and the callee's
`ACC_VARARGS` flag lives on a class the pass has not read, so they are the same call and
`elements` states what the callee receives either way. Strictly additive: an engine that
does not consult `array` treats it exactly as it always treated `unresolved`, which is
what every varargs slot read as before 9.15.

**An element marked `keyword: "*"` is every element of its own value, unpacked in its
place** (fact schema 19, plan 2026-11-22-python-django-core-inbound Task 3). The Python
scanner writes it for a list sum: `a + b` with no text in it, where one operand is known to
be a list (written as one, or a module-level name of the file every write of which is one
or that this body last wrote as one),
is the `array` it makes — a written list's elements in place, every other operand its own
entry (a `field`, an `unresolved` with its `source`, …) marked `*`. `x += [...]` is the same
sum, and a list display's `*x` element is written the same way (`[*core, path("a/", v)]`;
a tuple's is not). `urlpatterns = core + [path("a/", v)]` is
`{kind: array, elements: [{kind: field, symbol: …#core., keyword: "*"}, {kind: unresolved,
source: 3}]}`. Any other sum stays `unresolved`. An engine that does not read the mark reads
the entry as the one value it holds.

**`merge` is the canonical cross-language kind for "this argument came from one of several
places"** (capability 9.19) — a value a branch reassigned, a conditional expression, any
join of control flow where two producers meet. `candidates` carries each producer in this
same grammar, so a reader sees exactly what the extractor saw and nothing it inferred. The
JVM mapping: a frame slot whose `SourceValue` holds more than one instruction, each rendered
as it would be alone; two branches producing the same literal fold to one candidate and the
survivor is written as itself. **The extractor chooses nothing and evaluates nothing**: the
ruling that a branch-merged value is `unresolved` (Phase 2G, value-resolution ruling 1) is
kept at the walk, which resolves only a merge whose candidates share a root — `x` beside a
call on `x` — and then only INEXACTLY, because the call's effect on the value was never read.
Strictly additive: an engine that does not consult `merge` treats it exactly as it always
treated `unresolved`.

**`candidates[].guards`** (fact schema 29, spec `2026-12-03-python-written-types` §4a D1): on a
candidate of a `merge` that a Python test chose between, the tests the candidate is the value
under, outermost first, in the format of `call_site.guards`. `a or b` is `a` under `a` true and
`b` under `a` false; `a and b` is `a` under `a` false and `b` under `a` true; `x if c else y` is
`x` under `c` true and `y` under `c` false; a name set in both arms of an `if` is each arm's value
under that arm's test; chains nest, the later operands under the earlier ones' tests. Absent on
a merge no test chose between (a `try`/`except` or loop join) and on every JVM argument. A
`field_write` or `method_return` of such a value is one fact per arm, its `guards` the write's own
tests then the arm's. One value under both arms of one test (`x if c else x`) folds to one candidate under the tests the two share; one value under any other tests stays a candidate under each. A candidate can itself be a `merge` with `guards` (`x if c else y if d else z`; `a or b or c` is flat): a reader recurses, each candidate's tests then its own candidates'. A write of a module or class-body name splits per arm too. A constructor that writes a field in both arms of one test writes it on every object. Fact schema 29
holds this key and the other keys of the written-types plan; the version history in
`domain/version.py` names them.

**A read `x.m`** (spec `2026-12-03-python-written-types` §4a D2, OI-594): where the class of `x` is
known and a module class has `m` as a member (a `def` or a class-body write), the entry is the
`field` `C#m.` of the receiver's static class C (the JVM qualifying type; a declared PEP 526
field keeps the class that declares it), and the reader finds `m` in C's lookup order and every
override below C. A member that is a `@property` or `cached_property` is read by running its getter,
so its read is no `field`. Where the class of `x` is not known, the entry is `unresolved` with the
read's call site as its `source`, and that site names the attribute. Python only.

**`keyword` is the parameter NAME a Python keyword argument gives** (`prefix="/items"`),
on an entry of `arguments` only, written exactly as the call writes it, whatever the scanner
knows of the callee (ruling R27, 2026-11-06, which amends R2): argument positions are the
order the call is written in, and the resolver binds every call's arguments to parameters by
one calling rule (`argument_slots.parameter_slots`, over each parameter's `kind`). `**` marks keyword
arguments unpacked from a mapping (`f(**options)`), whose names are not written, and `*` a
positional argument unpacked from a sequence (`f(*items)`), whose entry is `unresolved` (a
`field` where the sequence is one, a module-level name or an attribute, fact schema 19: which
value is unpacked) and
stands in its place among the positional entries: after it, no later positional argument's
parameter is known (user ruling A, 2026-11-06). Entries with no `keyword`, and `*` entries,
are positional, in order, before the keyword entries; a parameter the call leaves out has no
entry. Absent on every JVM argument. Strictly additive, so the fact schema version did not move.

**Python (spec 2026-11-06 §3a).** The Python scanner writes these facts with the meanings
above:

- `invoke_kind` is `static` for a function, `virtual` for a call on an object, and
  `special` for `<init>` and for `super().m()`, whose owner is the class's first written
  parent. A call on `self` names the class with no `receiver`, as a JVM call on `this`
  does. A call on a parameter or a local whose written type names one class names that
  class; any other call on a value names its receiver and no owner.
- A constructor call has no `result`; its value is `instance` with the constructor's
  `receiver` as `source`, as `new` is on the JVM.
- **A `virtual` `<init>` is Python-only** (user approval, 2026-11-07). It means "construct
  whichever class this value holds". `cls()` inside a `@classmethod`, and `c()` where `c` is
  written `type[X]`, are written as `virtual` `<init>` on `X`. The class is chosen at run
  time, from the class the method was called through, as any `virtual` call is. Dispatch
  gives `X`'s constructor and each known subclass's own constructor, one answer each
  (`narrowed`). Where a lookup order leaves the scanned code, `external` is added. A
  `special` `<init>` still names exactly one class. The JVM never writes a `virtual`
  `<init>`.
- `X.__init__(…)` names `<init>`, the method the definition is. A `@classmethod`, like a
  `@staticmethod`, is `modifiers.static` — bound to the class rather than an instance (§5a) —
  and its `cls` is not a parameter.
- An f-string, and `+` with a string literal, is `concat`. The concatenation is a `dynamic`
  site `builtins/str#format`, with no receiver and no `implementation`, whose arguments are
  the values that fill the holes. With no value in it, it is the `string` itself.
  `"...".format(...)` on a string literal is the same `concat`: each replacement field is a
  `{}` filled by its argument, by position (`{}`), number (`{0}`) or name (`{a}`), and `{{`
  `}}` are braces. A field with a conversion, a format spec, an attribute or an index,
  automatic and numbered fields mixed, an unpacked argument, or a field with no argument
  leave the call as it is, its value `unresolved`.
- A written list or tuple is an `array` whose `symbol` is its class (`builtins/list#`,
  `builtins/tuple#`); a list sum's `array` is `builtins/list#`. `list(x)` (the builtin, one
  plain argument) is `[*x]`. At module level, `x.append(v)` and `x.extend(vs)` on a name this
  body last wrote as a list are writes of `x`, `[*x, v]` and `[*x, *vs]` (a written list's
  elements in place), with no call site; the call's value is `null`. A name this body last
  wrote as a list is a list for a sum. Inside a function they stay calls.
- `a if c else b` and `a or b` are `merge`; `await x` is the value of `x`; `with x as y` is
  the call `x.__enter__()` (`__aenter__` for `async with`), and `y` is its result.
- A subscript of a type form, evaluated as a value, is the `static` call
  `<form>#__class_getitem__`, one argument per index element (§5a), and `...` is the field
  `builtins#Ellipsis.`.
- A nested function is a method of the same owner, named after the function that holds it
  (`outer$inner`), as kotlinc names a local function. A `lambda` is
  `lambda$<method>$<n>`, as javac names a lambda body (`static` for a module or class body,
  `new` for `__init__`), numbered per method. Both are `lambda` arguments. Where the body
  reads names of an enclosing function, it captures them (`captures`, approved 2026-11-23,
  spec 2026-11-23-python-django-redesign §2 item 14): a `dynamic` call
  `types/FunctionType#<init>` takes their values, in the order the body first reads them,
  where the function is made; the `lambda` entry carries `captures: N` and that call's
  `source`. A Python function is called by its written signature, so its written
  parameters keep their places and the captured values FOLLOW them: the body reads its
  captured name `k` as parameter `written + k` (the JVM's captured values lead). A function
  nested deeper captures through each function between: the middle one captures the name
  too. A name the enclosing function writes again after the `def` line has no one value
  where the function is made, and its captured value is `unresolved`, as is a name a nested
  function rebinds with `nonlocal`. A nested function that captures nothing and a nested
  class are named directly (`captures` 0, no capture call), and the method's `self` is not
  captured: inside them it is the receiver, as `this` is in a JVM lambda body. A `lambda`
  writes no type for its parameters, so its `signature.parameters` holds the types of the
  place that takes it (M03 "The parameters of a lambda"), absent where the place states none.
- A callable's type is `typing/Callable#` with the parameters it lists first and what a call
  gives last (`Callable[[A, B], R]` is `[A, B, R]`); a `Callable[..., R]` lists none and is
  `[R]`. A part whose type names no class is `Any`, so the others keep their places.
- A name defined twice (on two branches) is one method symbol: `ordinal`, value ids and
  `method_return.ordinal` continue from one body to the next, so no two sites of the method
  share an ordinal or a value id.
- `receiver_field` and a `field` argument name a field only where every name before it is a
  module or a class (`os.path`, `Config.client`). An attribute of a variable
  (`app.state.client`) names no symbol: a call on it names only its receiver. **Two
  exceptions where the scanner can type the variable, never guess it** (fact schema 14 and 15,
  plan 3 R16, R23):
  - **A variable of a library module** (fact schema 14). `os.environ.get(…)` and `os.environ[…]`
    are calls on a name the module's own header writes the type of (`environ: _Environ[str]`):
    the call carries the owner `os/_Environ#`, where it carried none. The rule is general for
    every `lib.var.method(…)`; the library's text is the source, as a project module's is for
    plan 2's R17. A header that writes no type for the name gives no owner.
  - **An attribute read on a value of a known class** (fact schema 15). `s.url` with
    `s: Service`, or `settings.url` where `settings = Settings()` is the module variable's
    ONE initializing construction (in another file of the module too), is
    `{kind: field, symbol: <the field the class declares>}`, where it was `unresolved`
    (polar: 484 such reads). A module variable written by two constructions, by a function
    call, or reassigned is untyped and its reads stay `unresolved`; so does one set from a call
    with a declared return type (`settings = get_settings()` under `@lru_cache`, OI-444).
  - **An attribute read on a value of a known LIBRARY class** (fact schema 18). `request.args`
    with `request: Request` in the library's own file is a call site named for the attribute,
    on the class that DEFINES it, with no arguments, giving the type that file writes, as a
    getter call is on the JVM.
  - **An attribute read on a parameter whose class is not known** (fact schema 21, approved
    2026-11-23, spec 2026-11-23-python-django-redesign §2 item 13). `request.method` with
    `request` a parameter is the same call site, named for the attribute, on that parameter
    (`receiver_parameter`), with no owner and no arguments; the resolver names the owner where
    it can, as for a method call on such a value. Where the parameter's written class neither
    declares the attribute in its body (the field read above) nor its file types it (the
    library read above), the same ownerless call is written, and the resolver binds it to
    that class (`p.limit` with `p: Paging` binds to `Paging#limit`). The value read stays `unresolved`. A read
    on `self`, on a local or on a module name writes no such call; a dotted read of a guard's
    test, typed again for `guards.fields`, writes none either.
- A module-level name that branches bind to several imports (`try: import ujson as json` /
  `except ImportError: import json`) is a static field with one `field_write` per import, so
  a call on it names the field as `receiver_field`. As an argument it is a `merge`.
- A module-level import of one variable another file of the module defines (`from app.other
  import urlpatterns`) is a static field written once from a read of that variable. A
  module-level `from m import *` of a file of the module is the same write for each variable
  it takes (2026-11-25, ruling R3; an existing fact in one more place, fact schema 25): one
  `field_write` per name the module's read stars take and no statement of its own binds, its
  value the `field` where the name is defined, through a star of the source too (the last
  star that takes a name gives it). A star inside an `if` or a `try`, a star of a library,
  and a name bound to a function, a class or a module write none. So the names a module HOLDS
  are its field writes, which `resolve/passes/settings_modules.py` reads.
- A name that two paths set to different values is a `merge` of them where they join, as a
  JVM frame slot two branches wrote; `unresolved` where a path does not set it. Only paths
  that reach the join count (a branch ending in `break`, `continue`, `return` or `raise`
  does not). A loop ends with the values from before it, from the end of its body and from
  each `continue`; after its `else`, those or the values at a `break`. Where an exception
  may enter a handler or a `finally`, or a `with` may swallow it, a name the block set holds
  its value from before the block (where it had one) or any value the block gave it.
- Rule 9's five fields are read off each body's own graph (a module or class body, a
  function, a `lambda`), built from the syntax tree: a call is a node before it runs and one
  after it completed, as above. Every expression may raise, so inside a `try` every
  statement and call has an edge to the handlers, except the point after a call that is all
  of its statement (`a()`, `x = a()`, `return a()`), as the JVM's handler is entered only
  where `a` did not complete. A `with` block's manager may swallow what the block raised, so
  the code after the block can follow any point of it. A `finally` is copied for each way
  out of its `try`, as javac copies it; a call in it is one site, which runs on every exit
  where one of its copies does and reaches a return only where every copy does. `raise`, an
  exception a `with` or `finally` raises again, and a failing `assert` lead nowhere, as an
  `ATHROW` does; `python -O` may drop an `assert`. A comprehension is a loop. A generator
  expression runs when it is consumed, possibly after the body returned, so its calls have
  no `post_dominator` and do not reach a return. `yield` and `await` are not exits. A call
  after a `return` is written (the JVM writes no unreachable site) with no `dominator`,
  `post_dominator` or `loop_group`, and `on_every_exit` and `reaches_return` false.
- **`guards`** (fact schema 13, OI-368, approved by the user 2026-11-09): the tests a call runs
  under within its own body that the scanner does not decide, outermost first, each
  `{test, holds, reads}`. `test` is the test as the code writes it (`ast.unparse`); `holds` is
  the arm the call is in — `true` in an `if` arm or a conditional expression's first value,
  `false` in the `else` arm, the second value, and every statement after an arm that always
  returns where the other arm does not, to the end of that block. An arm that always raises
  guards nothing — neither the arm beside it nor what follows: its test decides only whether
  the program goes on (`if bad: raise ValueError(...)`), and code that does not run is not
  described (ruled 2026-11-07); "always raises" reads `with`, `try` and `finally` as
  `reachability.falls_through` does. The entry-point test `__name__ == "__main__"` (either way round, or
  `!=`) guards nothing either: it chooses how the module starts, not what exists (ruled
  2026-11-09); `reads`
  are the names and dotted names the test reads (`settings.ENV`, `os.path.exists`), each once,
  in the order it reads them. A test the language decides (a constant, `typing.TYPE_CHECKING`,
  with `not` either way) writes nothing on the arm that runs; on the arm that never runs it
  writes `{test, holds, value: {kind: boolean, value: <what the test is>}, when: "true"}`
  (OI-562, fact schema 24), which the resolver decides false, so what that arm holds gives
  nothing. A library's version test read for a known Python writes nothing (its dead arm is
  not read at all). A nested function or `lambda` starts with none:
  its calls run when it is called, and whoever calls it is the resolver's to follow. Absent
  where a call runs under no test, and on every JVM site. A fact set of an older vintage has no
  guards and is refused and re-extracted. **`fields`** (fact schema 16, plan 3 R27): an optional
  map from each read of the test the scanner can type to the field symbol a call argument would
  name for it, in the same spelling (`settings.support_routes` to `app/settings/Settings#support_routes.`).
  A read the scanner cannot type is absent from the map, never guessed. Absent where no read is
  typed and on every JVM site; a fact set of the older vintage is refused and re-extracted.
  **`value` and `when`** (fact schema 24, ruling R2 of 2026-11-25): where the test is ONE
  value, a name or a dotted name (`x`), its negation (`not x`), or its comparison with `None`
  by `is` (`x is None`, `x is not None`), `value` is that value as an argument at that place
  would name it (this grammar: a `parameter`, a `field`, a literal, a call's result by
  `source`), read where the test is, and `when` is what of it makes the test true: `true`
  (the value is true), `false`, `null` (it is `None`), `not_null`. The resolver decides such
  a test where the value is one written literal on the path (D01 `endpoint_existence`).
  Both absent on every other form of test (`and`, `or`, a call), where the scanner names no
  value, and on the JVM (OI-553), but for a comparison and an `isinstance` test (below).
- **`compared_to`** (fact schema 28, approved by the user 2026-12-01; its written texts since 33,
  2026-12-26): on a Python read of an attribute (the call sites of fact schema 18 and 21) whose
  value is used only as the left side of one `==`, `!=`, `in` or `not in`, what it is compared
  with, in the argument grammar: a `string` (`request.method == "POST"`), an `array` of strings
  (`request.method in ("GET", "HEAD")`), or the value a name or a dotted name gives
  (`request.method in methods`), as an argument at that place would name it (a parameter, a
  captured value, a field). Absent on a read used any other way (stored, returned, passed, a call
  made on it), on a comparison with anything else (a call) or with a value the scanner does not
  name, on a chained comparison, on every other site and on the JVM. It is not tied to the
  operator: a reader learns that the value goes nowhere but into a comparison with it.
- **A guard whose test compares such a read** (fact schema 33, approved by the user 2026-12-26):
  where the test is that ONE comparison, or its negation by `not`, `value` is the read's own result
  (`source`), and `when` is `one_of` where the test is true for a value that is one of
  `compared_to` (`==`, `in`), else `not_one_of` (`!=`, `not in`; a `not` in front turns it round).
  With `holds`, a reader learns the texts a call runs under: `one_of` that holds and `not_one_of`
  that does not allow them, the other two cases remove them. A test that holds such a comparison as
  one part of several (`request.method == "POST" and request.body`) carries `value`, the first such
  read the scanner meets (another part may compare another read), with NO `when`: the test reads it
  in a way not decided, and a reader must not take the call for one that runs for every value.
- **`guards[].classes`** (fact schema 33, approved by the user 2026-12-26; the role of a Java
  `instanceof`): where a test is ONE `isinstance` of a local name, a parameter or an attribute
  of the receiver, or its negation, the type symbols of the classes it names (`isinstance(x, C)`,
  `(A, B)`, `A | B`). The guard then carries `value`, what the test reads, as an argument at that
  place would name it, and `when`: `one_of` where the test is true for an object of one of the
  classes, else `not_one_of` (a `not` in front turns it round). With `holds`, a reader learns
  which classes a value can be of under the test, also where only the resolver knows its class:
  one of `classes` or of a class below one, or none of those. Absent on every other test (a part of an `and` or an `or`, an exact-type
  test, a class the scanner does not name), and on the JVM.
- **`awaited`** (fact schema 29, U8, ruled by the user 2026-12-08): `true` on a Python call whose
  result the code reads through `await` (`await c.get(u)`, `(await f()).x()`): the value is
  what awaiting the result gives, read from written signatures (the third argument of the
  `Generator` the class's `__await__` writes; `Awaitable[X]`'s and `Coroutine[..., X]`'s `X`),
  never the awaitable itself. A value the scanner types itself is typed so. A value awaited
  through a name or an attribute (`t = f()`, then `await t`; `await self.done`) is written as
  the protocol call Python makes, `__await__` on that value, marked `awaited`: its result is
  the value read through `await`, and the name itself keeps its value (`t.cancel()`; ruled
  2026-12-08). Absent on every other call, and on the JVM. An `async def`'s call is read as its written return, the awaited
  value: a call of a function `modifiers.async` marks (U9), or of a library `async def`, is
  not read through `__await__` again, and a class with no `__await__` is the awaited value as
  it is.
- **`read`** (fact schema 32, approved by the user 2026-12-23): `true` on a Python site that is an
  attribute read (`hub.reg`), absent on a call (`hub.reg()`) and on the JVM. The value is what
  the attribute holds, never what calling it gives, as `getfield` is not `invokevirtual`. The
  site names the attribute, takes no arguments, and is written on every value the facts name (a
  parameter, a call's result, an attribute, an object made here), each read of a chain on the
  result of the one before; a property read on the method's own object (`self.prop`) is a site of
  its getter. A read of a field a class of the module declares stays a `field` entry (R23) and
  its `source` is the read's result: the entry gives the field's type, and the read site gives
  what that object holds (`config.url`, as `config.getUrl()` on the JVM).
- **`receiver_value`** (fact schema 32, approved by the user 2026-12-26): on a Python call whose
  object is one of several values (`x = f() if c else g()`, then `x.go()`; `(a or b).go()`; a
  name written in the arms of an `if` or a `try`), the `merge` those values are, as an argument
  at that place names it, each candidate under the tests that chose it. `receiver` still carries
  a value id, which no call produces there. Also where an `isinstance` test leaves the object
  several classes (`if isinstance(x, (A, B)):`, on a local or on an attribute of the receiver): one
  `instance` of each class, with no `source`, as the test names the class and not the call that made
  the object. It ends at a write of the name and where the branches join; a test that leaves one
  class gives the call that owner. Absent on every other call, and on the JVM.
- **`narrowed_exact`** (fact schema 29, U7, ruled by the user 2026-12-07): beside `receiver_value`,
  the classes an exact-type test (`type(x) is C`, `type(x) == C`) ruled out of the receiver past the
  test (after `return`, `raise`, `continue` or `break`, or in the `else`). `receiver_value` is
  then written even where one class is left, and the call names no owner. An object of a subclass of
  C fails such a test, so a reader puts C back where the facts hold a subclass of C. In the
  test's own body the receiver is exactly C (the owner). Absent elsewhere and on the JVM.

**`method_return` is a fact of its own, one per return instruction** (capability 9.18) —
what a method hands back:

```json
{"kind": "method_return", "document_id": "…", "method": "<method symbol>",
 "ordinal": 0, "value": {"kind": "unresolved", "source": 13}}
```

It is the last link in a round trip whose every other hop was already extracted. An
argument carries the `source` id of the call that produced it, so
`OmsOrderService#list` → `CommonPage#restPage` → `CommonResult#success` is a chain of
facts today; nothing said that `success`'s result is the value the METHOD returns.
`method` is the returning method's own symbol, spelled exactly as `call_site.caller` is —
**module-prefixed**, because it names a declaration this module made, where the bare
spelling is reserved for references that must be identical across modules.

**`value` is an entry of §5's argument grammar**, not a bare value id, and the two answers
that shape keeps apart are the reason:

| What the bytecode does | `value` |
|---|---|
| returns nothing (a `void` return pops nothing) | `null` — an ANSWER, not a failure |
| returns something this pass cannot name | `{"kind": "unresolved"}` |
| returns another call's result | `{"kind": "unresolved", "source": N}` — the join |
| returns a literal, a field, a parameter, a lambda, a constructed value | that kind, exactly as it would read in an argument slot in the same position |

A bare id would have collapsed the first two into one absence. The declared return type is
read alongside the value for the same reason a call site reads its argument types: a
boolean and an int both arrive as `ICONST_*`, and only the descriptor tells them apart.

**Several returns are several facts, and are not collapsed.** A method with two `return`
statements has two possible answers and no single one, distinguished by `ordinal` — the
return's index among this method's returns, in instruction order. Picking one would be a
fact about code that may never run, the same refusal §5 makes for a value merged on a
branch. The JVM mapping covers all six return opcodes; `ATHROW` is deliberately **not** one
of them — it leaves the method without handing a value back, and putting an exception where
a caller reads a returned value would be a wrong answer rather than a missing one.

**Its consumer does not exist yet.** The reader is 2Q's cross-method propagation, which
joins a `method_return` to the caller's own `result` id; the fact ships ahead of it because
that is what it will consume. Recorded plainly here rather than implied: `docs/open-issues.md`
carries it as `OI-15`.

**Python:** every `return` is a `method_return`, and so is the implicit `return None`
where the end of the body is reachable, as `{"kind": "null"}` — a Python function hands
`None` back, so it is a value, not a void return. A generator hands back a generator object,
so it has one `unresolved` return. **Each `yield` is a `method_return` of its own with
`"yielded": true`** (plan 2026-11-08-python-fastapi-inbound N10): `value` is what it hands out
(a bare `yield` hands out `None`), and the yields are numbered in written order before the
generator object's own return, so `(method, ordinal)` stays one fact. A yield is no return: a
call of the method still hands back the generator object, and the `method_returns` view leaves
yields out; the one reader asking what a generator yields reads them apart (`method_yields`),
as FastAPI hands a yield dependency's first yield to the parameter it fills. `yield from` hands
on another iterator's values and is no value here. `yielded` is false on every other return: the JVM
extractor writes none, which reads as false. An `@overload` stub, and an abstract or `Protocol` method
whose body is only `...`, `pass` or a docstring, has no `method_return`: it has no body.
**`guards`** (fact schema 24, ruling R5 of 2026-11-25, OI-532): the tests the return runs under
within its own body that the scanner does not decide, outermost first, in the format and by
every rule of `call_site.guards` above; so the `return` after an arm that always returns is
under that arm's test, the other way (`if f: return a(f)` then `return a`: the second is
`{test: "f", holds: false}`). The value walk does not take a return whose test is decided
false on the path. Absent where a return runs under no test, and on every JVM return. A fact
set of an older vintage has no such key and is refused and re-extracted.

**`field_write` is a fact of its own, ANY method, direct traces only** — a method assigns a
parameter, a constant, or a call's result directly to field F. The JVM mapping: a `PUTFIELD`
whose receiver is `this`, or a `PUTSTATIC` (which has no receiver), whose value is a bare
load of a parameter the method never stores to, an `LDC` constant, an invoke's result with nothing but a `CHECKCAST` in
between, or a value built with `new X(…)` — and that producer (with a `PUTFIELD`'s `ALOAD 0`) in the write's OWN basic block —
producing `{kind: field_write, field: <symbol>, written_by: <method symbol>}` plus
**exactly one** of `from_parameter: N` or `value: <argument-grammar entry>`. A call's result
is the entry a call argument fed by a call already is — `{"kind": "unresolved", "source": N}`,
where `N` is that call site's own `result` in the WRITER's frame — so a reader resolves it in
the writing method exactly as it would that argument. **A value built with `new`** is the
entry a `new` argument already is — `{"kind": "instance", "symbol": <type>, "source": N}`,
where `N` is the `NEW`'s own index in the full instruction list (the id the constructor call
site's `receiver` carries in the writer's frame, so the constructor's arguments are the
payload). The `<init>` right below the write returns nothing, so the `NEW` is found through
the frame: the one source of the stored value, the `DUP` minting none, in the write's own
basic block. A computed assignment — concatenation,
a default expression, a value parked in a local first, a lambda
(which names a body, not a value) — emits nothing, and the resolution that would have
followed it degrades honestly rather than guessing a source. **A parameter's own slot counts
as such a local once the method stores to it**: a load of slot N is `from_parameter` only
where no `xSTORE` or `IINC` anywhere in the method writes slot N. `if
(!host.startsWith("https://")) host = "https://fallback…"; HOST = host;` holds the caller's
argument on one path and the fallback on the other, and `u = u.trim(); this.u = u;` holds the
call's result on every path; before this rule both were reported as the parameter, and the
caller's argument was published as the field's value (measured on javac 21: `GET
given.example.com /s resolved`, and a base `…/api` joined as `/apiorders` where the field
holds `…/api/`). The scan is syntactic — one pass over the instructions, no flow analysis —
and errs toward reporting less: a store on a path that never reaches the write refuses it
too.

**Python:** `self.x = v` in a method writes the class's field, `C.x = v` and `module.x = v`
write that type's field, and a `global` name written in a function writes the module's
field. A write to an attribute of any other object is not reported, as on the JVM. `v` is
written as it reads in an argument slot; a parameter is `from_parameter`.
**`guards`** (fact schema 23, ruling R1 of 2026-11-25, OI-508, OI-509): the tests the write
runs under within its own body that the scanner does not decide, outermost first, each
`{test, holds, reads, fields}` — the format and every rule of `call_site.guards` above (an arm
that always raises, the entry-point test and a test the language decides write nothing; a
nested function starts with none). Written on every Python `field_write`: a module name, a
`global` name, `self.x`, `C.x`, a decorated function's name. A class body's writes carry none
(its statements are read with no test). Absent where a write runs under no test, and on every
JVM write (OI-552). With it, a list another name holds that is added to a module name under a
test (`if T: A += other.B`) is written as the read `*other.B`, where it was one unread member,
and a write under a test holds only what it adds (`[*A, ...]`), never the elements `A` held
before it. A fact set of an older vintage has no such key and is refused and re-extracted.
**`replaceable`** (fact schema 25, ruling R10 of 2026-11-25): `true` on a write of a module
name that a star import of that module can replace, so the value written is not the one value
the name holds (`DOCS = False`, then `try: from .local_config import *`). For a name the
module's own statements bind: a `from m import *` of the module whose source is read and
binds the name, whose source is not read (a library, a file that is absent), or that sits in
an `if` or a `try`. A name the module body assigns after its last top-level star import is
the module's own, and no star the header reads gives it the mark (`from .base import *`,
then `DEBUG = False`; ruled 2026-11-26). The other order, a write and then a star that binds
the name, keeps the mark, and the star's value is not read as the name's (OI-565). For a name star imports alone give (the write per variable a star takes, above):
a star of the module that is not read, or the name being replaceable in the module the last
star takes it from. A module whose body runs a text as its own code (`exec(code)`, with or without a second argument such as `globals()`, outside a function or a class) is read as a module with a star that is not read: every name it writes carries the mark (the approved note of R3). Every write of such a name carries it, from any file. A read from another
file of a marked name that a star alone gives names that module's own field
(`app/config#DOCS.`), not the field where the name is defined, so the read goes through the
marked write. Absent where no star can replace the name, on a class's or an object's field,
and on every JVM write. One reader: the step that decides a test (D01 `endpoint_existence`);
every other read of the value is as it was. A fact set of an older vintage has no such key and
no write for a star import; it is refused and re-extracted.

Three things it deliberately does not report, each because reporting them would be a claim
nobody can check:

* a write a LATER write to the same field in the same basic block overwrites, which no read
  can observe (`private String f = "default"` beside `this.f = parameter` in one constructor).
  A later write behind a BRANCH leaves the earlier live, so that one is reported;
* a write whose receiver is another object — `other.f = …` loads that object rather than
  `this`, so the receiver check excludes it (Python writes the call the store makes, §5a). A
  `PUTSTATIC` has no receiver to check, and is
  reported since 2026-10-26;
* a constant whose kind the §5 argument grammar has no entry for (a `float`, a method handle);
* a value two branches join AT the write (CP-33 row 9). `static String URL = PROD ?
  "https://prod…" : "https://staging…"` compiles to `getstatic; ifeq; ldc; goto; ldc;
  putstatic`, the write a jump target, so the instruction right below it is the last
  branch's value alone; kotlinc 2.2's `?:` and `if` expressions, and a ternary of two calls,
  present the same join. Reported, a `RestTemplate` reading that field published `GET
  staging.example.com /orders resolved`, and a Ktor client built from `val envBase =
  getenv("PRICING_URL") ?: "https://default…/"` published the default as its base. The rule
  is the producer's basic block, not a list of shapes: a branch BELOW the producer
  (`this.url = make(c ? "x" : "y")`) leaves the write reported, because the call is in the
  write's block and the field holds its one result. A read of a field whose only write
  merges answers `no_writer`, which is true.

**History, because the fact's reach changed four times:** constructors only until
2026-10-18, when the `<init>` filter came off and the writes found on real code roughly
tripled (`spring-petclinic-rest` 86 → 237, `apollo-portal` 553 → 1,638, spec
`2026-10-18-the-sixth-edge-design.md` §0); then `value` on 2026-10-18 (`OI-138` cause 2),
which is how a field holding a literal host became readable at all; then on 2026-10-26 a
call's result and `PUTSTATIC` (CP-33 rows 6 and 7), after the Ktor client work found the
walk could not reach a client held in a Kotlin top-level `val` or a class property — every
read of one answered `no_writer`. That widening added no key and changed no existing fact:
re-scanned before and after, not one fact went away, and the counts went `apollo-portal`
1,640 → 1,789, `jhipster-sample-app` 101 → 152, `mall-admin` 1,618 → 1,631,
`spring-petclinic-rest` 244 → 253, `spring-petclinic-genai-service` 38 → 44,
`spring-petclinic-api-gateway` 37 → 37, and the CP-54 probe module 41 → 84. Of the 228 new
facts on the five field pins that gained any, 123 are `PUTSTATIC` from a call (mostly a
static logger — `LoggerFactory.getLogger`), 7 more are an enum's compiler-made `$VALUES`, 93
are `PUTFIELD` from a call (among them `spring-petclinic-genai-service`'s `webClient`,
`restClient` and `chatClient`, each built from a builder), and 5 are `PUTSTATIC` from a
constant or a parameter. On the probe, 2 of the 43 are `ProbeKt#client` and
`ProbeKt#derivedClient`, and the other 41 are a coroutine's continuation fields (`L$0`,
`L$1`, …) written with `SpillingKt.nullOutSpilledVariable(x)` — a library function whose
body is `aconst_null; areturn`, so each stores NULL into a spill slot that is dead from then
on. They stay reported: telling them apart would mean modelling a library method's body, or
naming that one helper, and both are ruled out ("one rule, not one parser per method"). The
answer they give stays honest — such a read resolves to the helper's result, which is
`external`, never to a value. The
walk's cost barely moved (`scripts/measure_value_walk.py`'s reader, every position a shipped
catalog asks about): `apollo-portal` 28,801 → 28,817 positions visited and 7,949 → 7,952
paths over 259 positions, `no_writer` 16 → 13, with no other pin's figures changing beyond one
visit; over EVERY slot of the probe, 3,362 → 3,395 visits and `no_writer` 69 → 36, the 33
reads now answering `external`. 23 of them read `ProbeKt#client` or `derivedClient` and reach
the factory, a jar nobody scanned. The other 10 read a continuation's `L$0` — among them the
`HttpClient` argument of `ws$default`, `wss$default` and `webSocketSession$default` in
`MainKt$main$1/2/3` — and reach only the null-out write: the slot's real value is written in
the continuation's `create()` as `other.L$0 = p`, a write into ANOTHER object, which stays
excluded. Those reads stay unresolved, which is true. No published row moved
and all six field pins still pass. Every key is OPTIONAL, so a fact written before any of
these reads exactly as it did and no schema version moved. **Re-measured 2026-10-27, after
the same-block rule above:** not one fact moved on any of the six field pins (`apollo-portal`
1,789, `jhipster-sample-app` 152, `mall-admin` 1,631, `spring-petclinic-rest` 253,
`spring-petclinic-genai-service` 44, `spring-petclinic-api-gateway` 37, diffed fact by
fact), nor on the CP-54 probe module, which has grown to 170 writes since the 84 above. Over
every compiled module under `examples/` (78 class roots) the count went 9,840 → 9,838, and
both dropped writes are joins of the kind the rule exists for: `ruoyi-vue-pro`'s
`ApiDecryptRequestWrapper#body` (one decryptor's result or another's) and
`apollo-build-sql-converter`'s `SqlStatement$Builder#textLines` (a three-way ternary). **Then the stored-slot rule** (a parameter load is refused where the method stores
to that slot): one more write went, `spring-petclinic-api-gateway` 37 → 36, the census 9,838
→ 9,837 and nothing else anywhere. It is `PetDetails#visits`, a record's compact constructor
doing `if (visits == null) visits = new ArrayList<>();` before the implicit `this.visits =
visits` — a null-default, reported until then as parameter 4. No pinned row moved.

**The fourth widening (2026-10-30, object-identity ruling 1):** a field written from `new
X(…)` reports its `instance` entry. Until then the walk met such a field with no writer and
answered `no_writer` about an object built one line above the read. `value` was already an
optional key, so no key was added and no schema version moved.

**Capability 9.19 — the widening this fact needed — IS BUILT as of 2026-10-26**, in three
steps: the walk's sixth edge reads `written_by` and crosses into the writing method (PR #47),
`value` carries a constant write (`OI-138` cause 2), and `value` carries a call's result,
`PUTSTATIC` included (CP-33 rows 6 and 7). What follows describes the state before that and
is kept because the measurement in it is still the baseline every later figure is compared
against.

**Originally specified as capability 9.19 and deferred** (spec
`docs/superpowers/specs/2026-09-22-value-resolution-design.md` §4; ruled 2026-10-17,
`OI-136`). The backward value walk ships with five of its six edge kinds, and `no_writer`
is the honest answer where a binding is written outside an initialiser — 16 of the 756
positions shipped catalogs ask about, which is the yield that decided the deferral.

**What the probe measured, so the capability is not re-scoped from scratch**
(`scripts/probes/cp33_binding_writes.md`, javac 21.0.12.1 — and these are statements about
one compiler version, as every bytecode shape here is):

| shape | reaches the fact? |
|---|---|
| a non-constructor method assigning a bare parameter (a setter) | **yes** — the triple presents verbatim, so the capability is lifting the `<init>` guard plus a per-method `firstSlot` (a static method's parameters start at slot 0) |
| `@PostConstruct` assigning a literal, and a static initialiser | **no** — both assign CONSTANTS, and `{field, from_parameter}` has no parameter to name. A static initialiser also has no receiver load and emits `putstatic`. **Both reached since**: the constant by `value` (2026-10-18), `putstatic` on 2026-10-26 |
| a computed assignment, and a field assigned another CALL'S RESULT | **no, and correctly so** — something that is not an `xLOAD` intervenes, so *"direct traces only"* holds outside `<init>` with no extra work. **The call's result is reached since 2026-10-26**, read off the frame because the call's own arguments sit between the receiver load and the write; a computed assignment still is not |

The last row is the one with a consequence elsewhere: it is the `ActorRef ref =
system.actorOf(...)` shape, which is why this capability would not close
`akka-pekko-actors` as the spec first claimed (corrected there, and in COVERAGE §5.12).

Every entry additionally carries an optional **`source`** value id when the argument is
itself another call's result — the join that makes OkHttp's `build()` → `newCall(request)`
split reconstructable, and the `HttpEntity` one-hop follow possible. One grammar, three
consumers: the argument's own kind, the chain join, and the wrapper follow all read the
same entry.

**Producing all of this from bytecode is real work** — see [M03](M03-scanner.md), which
owns the problem and its scope.

---

## 6. The extension namespace

Any fact may carry `ext.<lang>`:

```
ext.jvm    { descriptor, retention, access_flags }
ext.kotlin { nullable, is_data_class, default_arguments }
```

**Read boundary:** only the adapter owning a language may read that language's namespace.
Enforced by an architecture test, not by convention.

This is the pressure valve that keeps the closed sets closed.

---

## 7. Storage

Facts are written as JSONL, one file per **source file**, mirroring the source path under
the workspace. Inner and anonymous classes produce separate class files but always change
together, so the source file is the unit of change.

A class file with no source attribution cannot be partitioned this way. It goes to a
reserved partition and is counted, never dropped silently.

Module-level facts — the `module` kind, and any other fact that corresponds to no source
file — go to a reserved `_module.jsonl` partition, cache-keyed by the build inputs that
produced them rather than by a source file's content hash.

---

## 8. Validation

The schema is expressed as validated definitions and enforced **when a fact is written**,
not when it is read (NFR-10). This document is generated from those definitions.

A fact that fails validation is an error that stops the run. It is never written, and never
skipped with a warning.

---

## 9. What this schema must not contain

- **No language names outside `ext`.** A field meaning one thing for Java and another for
  Go is a schema defect.
- **No tool names on facts.** They live on the document.
- **No derived values.** If it can be computed from other facts, it is [D01](D01-graph-schema.md)'s
  concern, not this one.
- **No prose.** Summaries and purposes are overlays.
- **No unredacted secret values.** Redaction runs before a fact is written; see
  [D04](D04-config-and-exclusion.md).

---

## 10. Open decisions

| Decision | Blocks |
|---|---|
| The exact field list and types of each kind — §5a settles signatures, type references, occurrence roles and the literal value model; the remainder is detail | Freezing the schema |
| Whether `control_flow.region` is a flat integer or a nested path | M03 and sequence diagram fidelity |
