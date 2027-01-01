# Open issues — tracked in Plane

**Plane is the source of truth for open issues.** Ruled 2026-10-24 (user): *"move all
recorded issues to plane, and use it as source of truth for all open issues, and close them
accordingly as we progress."* The project is **Sextant** (`SEXTANT`) in the `portolan`
workspace. Every issue open on that date is a Plane work item, with its body, its
severity as priority (Critical → urgent, Major → high, Minor → low) and the label
`needs-triage`. That is 166 OIs, the six capability gaps GAP-1 to GAP-6, `P-2` from
[`performance.md`](performance.md), and the 15 open items on
[`java-kotlin-delivery-list.md`](java-kotlin-delivery-list.md) that have no OI entry.
Their bodies no longer live here. `needs-triage` means the item was carried over without
being verified again, so some may already be fixed.

**Logging a new issue.** Create a Plane work item and add its row to the id map below; never
write its body here. Keep the id scheme in the title (`OI-324 — …`, the next number), because
code comments and documents cite issues by id.

**Closing one.** Move the item to Done in Plane and name the PR that closed it. If the delivery list
names the item, its `closed` block still takes the test and the CI run, as
`tests/architecture/test_feature_delivery.py` requires.

**What this file still holds:** the id map below, so an id cited in code resolves to its
Plane item; the stop-rule count; and the closed entries, as history.

**Not an issue: a fact or table whose reader is planned in the roadmap.** Ruled
2026-09-06 (user): *"as long as reader is planned in the roadmap, it's not an
issue, simply because the planning is not aligned yet."* A producer that ships
before its consumer is a sequencing artefact, not a defect — PROVIDED the consumer
is a named item in `docs/superpowers/plans/`. A producer whose consumer is named
nowhere is the `detect.coordinates` defect and stays an issue.

## Id map

| Id | Plane | Title |
|---|---|---|
| OI-1 | [SEXTANT-31](https://app.plane.so/portolan/browse/SEXTANT-31/) | every Spring Integration channel question was filed under `amqp` |
| OI-2 | [SEXTANT-5](https://app.plane.so/portolan/browse/SEXTANT-5/) | a DISABLED scheduled job was reported as live work |
| OI-3 | [SEXTANT-123](https://app.plane.so/portolan/browse/SEXTANT-123/) | the multi-path WebSocket rule is documentation, not measurement |
| OI-4 | [SEXTANT-141](https://app.plane.so/portolan/browse/SEXTANT-141/) | one identity, two string spellings, and nothing enforces which you hold |
| OI-5 | [SEXTANT-2](https://app.plane.so/portolan/browse/SEXTANT-2/) | MicroProfile GraphQL published a wrong address for an un-named operation |
| OI-6 | [SEXTANT-142](https://app.plane.so/portolan/browse/SEXTANT-142/) | 6 Class A Minors remain open |
| OI-7 | [SEXTANT-149](https://app.plane.so/portolan/browse/SEXTANT-149/) | the Maven set carries test-scoped dependencies and the Gradle set does not |
| OI-8 | [SEXTANT-150](https://app.plane.so/portolan/browse/SEXTANT-150/) | library archive resolution still reads one pom |
| OI-9 | [SEXTANT-151](https://app.plane.so/portolan/browse/SEXTANT-151/) | what a Maven analysis records now depends on the local repository |
| OI-10 | [SEXTANT-154](https://app.plane.so/portolan/browse/SEXTANT-154/) | shipped catalogs that state no measured version at all |
| OI-11 | [SEXTANT-155](https://app.plane.so/portolan/browse/SEXTANT-155/) | nothing compares a catalog's measured version against the module's |
| OI-12 | [SEXTANT-157](https://app.plane.so/portolan/browse/SEXTANT-157/) | F2 unified three divergent shape tables, and no test exercises the widening |
| OI-13 | [SEXTANT-23](https://app.plane.so/portolan/browse/SEXTANT-23/) | the plan cites `A-C2` for a defect the sweep files under `A-C3` |
| OI-14 | [SEXTANT-18](https://app.plane.so/portolan/browse/SEXTANT-18/) | capability 9.17 produced a fact nothing read |
| OI-15 | [SEXTANT-20](https://app.plane.so/portolan/browse/SEXTANT-20/) | capability 9.18 produced a fact kind nothing read |
| OI-16 | [SEXTANT-158](https://app.plane.so/portolan/browse/SEXTANT-158/) | two dispatch rules will exist, and only one is designed |
| OI-17 | [SEXTANT-160](https://app.plane.so/portolan/browse/SEXTANT-160/) | an in-module override of a library-declared method is not linked |
| OI-18 | [SEXTANT-161](https://app.plane.so/portolan/browse/SEXTANT-161/) | the several-implementations rule still has no real-code exercise |
| OI-19 | [SEXTANT-163](https://app.plane.so/portolan/browse/SEXTANT-163/) | `sig_` is computed in two languages and only an uncatchable test guards the drift |
| OI-20 | [SEXTANT-19](https://app.plane.so/portolan/browse/SEXTANT-19/) | `return_flows` had no reader until G4 |
| OI-22 | [SEXTANT-164](https://app.plane.so/portolan/browse/SEXTANT-164/) | `root_kind`'s third member has no producer — **closed 2026-11-06** (plan 1 task 9b: `catalogs/click.yml` declares `root_kind: entry_point`, and Sextant's six commands are its rows) |
| OI-23 | [SEXTANT-13](https://app.plane.so/portolan/browse/SEXTANT-13/) | a functional route is an endpoint with no handler, so it has no root |
| OI-24 | [SEXTANT-11](https://app.plane.so/portolan/browse/SEXTANT-11/) | D01 §7's conservative re-derivation rule was not enforced anywhere |
| OI-25 | [SEXTANT-10](https://app.plane.so/portolan/browse/SEXTANT-10/) | the traversal had no reader outside its own tests |
| OI-28 | [SEXTANT-8](https://app.plane.so/portolan/browse/SEXTANT-8/) | a root's copied wire address could be taken before the row finished being written |
| OI-29 | [SEXTANT-27](https://app.plane.so/portolan/browse/SEXTANT-27/) | `analyze` over a workspace whose graph schema moved crashes instead of rebuilding |
| OI-30 | [SEXTANT-6](https://app.plane.so/portolan/browse/SEXTANT-6/) | the default document drew the steps of a minority of a large module's traces |
| OI-31 | [SEXTANT-28](https://app.plane.so/portolan/browse/SEXTANT-28/) | `architecture.html` inlines 3.5 MB of mermaid and renders every diagram on load |
| OI-32 | [SEXTANT-29](https://app.plane.so/portolan/browse/SEXTANT-29/) | `spring-petclinic-rest`'s pinned routes are stale and the pin has been failing since 2O |
| OI-33 | [SEXTANT-30](https://app.plane.so/portolan/browse/SEXTANT-30/) | `enrich`'s brief now carries the complete document, and nothing has measured that |
| OI-34 | [SEXTANT-38](https://app.plane.so/portolan/browse/SEXTANT-38/) | a DISABLED cron beside a live rate is a declaration the container refuses, and we publish its other row |
| OI-35 | [SEXTANT-3](https://app.plane.so/portolan/browse/SEXTANT-3/) | four of MicroProfile GraphQL's five operation-name sources were not read |
| OI-36 | [SEXTANT-4](https://app.plane.so/portolan/browse/SEXTANT-4/) | a method carrying TWO listener annotations derived nothing, in all three frameworks |
| OI-37 | [SEXTANT-39](https://app.plane.so/portolan/browse/SEXTANT-39/) | an INHERITED `@RabbitListener` registers a listener we do not see |
| OI-38 | [SEXTANT-147](https://app.plane.so/portolan/browse/SEXTANT-147/) | a second `@PulsarListener` written into the container derived nothing |
| OI-39 | [SEXTANT-148](https://app.plane.so/portolan/browse/SEXTANT-148/) | `@PulsarReader` is a whole inbound surface the Pulsar catalog named nowhere |
| OI-40 | [SEXTANT-145](https://app.plane.so/portolan/browse/SEXTANT-145/) | `@SqsListener` grew a class-level, polymorphic form and the catalog said it had none |
| OI-41 | [SEXTANT-40](https://app.plane.so/portolan/browse/SEXTANT-40/) | the probe-provenance rule accepted a version spelling it could not then verify |
| OI-42 | [SEXTANT-122](https://app.plane.so/portolan/browse/SEXTANT-122/) | a class file above the ceiling is refused, and the refusal kills the whole scan |
| OI-43 | [SEXTANT-32](https://app.plane.so/portolan/browse/SEXTANT-32/) | FR-19 describes a redaction mechanism the project deliberately does not build |
| OI-44 | [SEXTANT-41](https://app.plane.so/portolan/browse/SEXTANT-41/) | a catalog still hardcodes a framework default that the jar now states (W4a) |
| OI-45 | [SEXTANT-44](https://app.plane.so/portolan/browse/SEXTANT-44/) | nesting is still derived by splitting a class name on `$` (W4b) |
| OI-46 | [SEXTANT-45](https://app.plane.so/portolan/browse/SEXTANT-45/) | `type_parameters` is read, declared, and read by nothing (W5) |
| OI-49 | [SEXTANT-56](https://app.plane.so/portolan/browse/SEXTANT-56/) | twelve W7 fields are read and nothing reads them back |
| OI-50 | [SEXTANT-57](https://app.plane.so/portolan/browse/SEXTANT-57/) | a scope can only be turned on, never off |
| OI-51 | [SEXTANT-58](https://app.plane.so/portolan/browse/SEXTANT-58/) | a nested type's own access modifier is read from nowhere |
| OI-52 | [SEXTANT-64](https://app.plane.so/portolan/browse/SEXTANT-64/) | the ledger's `jvms` section numbers and 18 of its access flags resolve against nothing |
| OI-53 | [SEXTANT-71](https://app.plane.so/portolan/browse/SEXTANT-71/) | 45 catalog conversion sites name no file and no key when they refuse |
| OI-54 | [SEXTANT-77](https://app.plane.so/portolan/browse/SEXTANT-77/) | `identity_marker` and `supertype_marker` were named as type-name sites and are not |
| OI-55 | [SEXTANT-78](https://app.plane.so/portolan/browse/SEXTANT-78/) | `media_values.owner` is widened and no shipped catalog declares it |
| OI-56 | [SEXTANT-85](https://app.plane.so/portolan/browse/SEXTANT-85/) | `scheduled_work` pairs `annotation` and `container` as independent lists |
| OI-57 | [SEXTANT-91](https://app.plane.so/portolan/browse/SEXTANT-91/) | three boundaries were justified by "this key is single-valued", and W9 widened them all |
| OI-58 | [SEXTANT-92](https://app.plane.so/portolan/browse/SEXTANT-92/) | `resolved_config.parquet` differed between two runs, once, and I could not reproduce it |
| OI-59 | [SEXTANT-98](https://app.plane.so/portolan/browse/SEXTANT-98/) | a measurement bounded to one version, read as if it were general |
| OI-60 | [SEXTANT-105](https://app.plane.so/portolan/browse/SEXTANT-105/) | the Stream candidate set counts methods where the framework counts beans |
| OI-61 | [SEXTANT-106](https://app.plane.so/portolan/browse/SEXTANT-106/) | `detect.satisfied_by` is unmeasured beyond the one annotation that uses it |
| OI-62 | [SEXTANT-112](https://app.plane.so/portolan/browse/SEXTANT-112/) | the `handler_protocol` question is filed per class, and a class may serve both wires |
| OI-63 | [SEXTANT-113](https://app.plane.so/portolan/browse/SEXTANT-113/) | `displayName` is declared by every catalog and read by nothing |
| OI-65 | [SEXTANT-119](https://app.plane.so/portolan/browse/SEXTANT-119/) | nothing detects a release that moves `Subscriber.startAsync` out of the template |
| OI-66 | [SEXTANT-124](https://app.plane.so/portolan/browse/SEXTANT-124/) | `config_join` has no container vocabulary, so a repeated channel annotation drops |
| OI-67 | [SEXTANT-125](https://app.plane.so/portolan/browse/SEXTANT-125/) | a DGS fetcher declared on a superclass method registers, and we do not see it |
| OI-68 | [SEXTANT-131](https://app.plane.so/portolan/browse/SEXTANT-131/) | analysing a reactor module costs 14× what it did · **MOVED to `docs/performance.md` P-1 (2026-09-12)** |
| OI-69 | [SEXTANT-134](https://app.plane.so/portolan/browse/SEXTANT-134/) | Gradle modules cross no module edge · **SCHEDULED as W55 (Wave 12)** |
| OI-70 | [SEXTANT-140](https://app.plane.so/portolan/browse/SEXTANT-140/) | the workspace migrates ADDED columns and nothing else |
| OI-71 | [SEXTANT-143](https://app.plane.so/portolan/browse/SEXTANT-143/) | a module's own `redact:` additions do not widen metadata masking |
| OI-72 | [SEXTANT-146](https://app.plane.so/portolan/browse/SEXTANT-146/) | `payload_ctor_arg: last` reads a Kafka record's HEADERS as its payload |
| OI-75 | [SEXTANT-152](https://app.plane.so/portolan/browse/SEXTANT-152/) | five of `TerminalKind`'s eight members, and one of `TargetKind`'s three, have no producer |
| OI-76 | [SEXTANT-153](https://app.plane.so/portolan/browse/SEXTANT-153/) | `Direction.both` has no producer |
| OI-78 | [SEXTANT-156](https://app.plane.so/portolan/browse/SEXTANT-156/) | `requires:` means two different things across the estate |
| OI-79 | [SEXTANT-165](https://app.plane.so/portolan/browse/SEXTANT-165/) | a figure DERIVED is published as a figure MEASURED, and nothing checks the difference · **§13.8 VIOLATION COUNT: 8** |
| OI-83 | [SEXTANT-162](https://app.plane.so/portolan/browse/SEXTANT-162/) | documented mechanisms that do not exist, folded from `open-issues.md` OI-83 |
| OI-84 | [SEXTANT-159](https://app.plane.so/portolan/browse/SEXTANT-159/) | the principles sweep of 2026-09-05, folded |
| OI-85 | [SEXTANT-42](https://app.plane.so/portolan/browse/SEXTANT-42/) | three inputs the `DefaultImpls` holder rule would misread, none of which a real module presents |
| OI-86 | [SEXTANT-43](https://app.plane.so/portolan/browse/SEXTANT-43/) | `sole_unannotated` still governs Feign and Micronaut messaging, and loses a Kotlin body the same way JAX-RS used to |
| OI-87 | [SEXTANT-50](https://app.plane.so/portolan/browse/SEXTANT-50/) | `@RestStreamElementType`'s value is not carried as the per-event SSE format |
| OI-88 | [SEXTANT-52](https://app.plane.so/portolan/browse/SEXTANT-52/) | Quarkus REST's return-type-keyed default `produces` is not read |
| OI-89 | [SEXTANT-53](https://app.plane.so/portolan/browse/SEXTANT-53/) | `annotation_arg.equals` compares Python's `str()` of a non-string fact value, which is not Java's string form |
| OI-90 | [SEXTANT-54](https://app.plane.so/portolan/browse/SEXTANT-54/) | `POST /kt/orders` derives TWO inbound rows in `orders-service`, one per engine |
| OI-91 | [SEXTANT-55](https://app.plane.so/portolan/browse/SEXTANT-55/) | Quarkus REST's own inheritance rule diverges from JAX-RS §3.6, and the engine emulates the specification, not Quarkus |
| OI-92 | [SEXTANT-59](https://app.plane.so/portolan/browse/SEXTANT-59/) | annotation readers fold the RAW `annotations` table, so an inherited marker and a repeated container both read false (merged with `OI-93`) |
| OI-93 | [SEXTANT-60](https://app.plane.so/portolan/browse/SEXTANT-60/) | a REPEATED `@KafkaListener(batch = "true")` never satisfies `wrappers[].when` · **MERGED INTO `OI-92` (2026-10-18)** |
| OI-94 | [SEXTANT-61](https://app.plane.so/portolan/browse/SEXTANT-61/) | a batch listener's reply row roots its payload with the unconditional wrappers, so `@SendTo` on a `List<X>`-returning batch listener publishes `X` as the response and `array<X>` on the reply |
| OI-95 | [SEXTANT-62](https://app.plane.so/portolan/browse/SEXTANT-62/) | a `jakarta.*` API coordinate at a Jakarta EE 8 version is `javax`-packaged, and the family's coordinate lists cannot say so |
| OI-96 | [SEXTANT-63](https://app.plane.so/portolan/browse/SEXTANT-63/) | `apply_protocol_hints` can reclassify an OUTBOUND row after `fluent` wrote its metadata |
| OI-97 | [SEXTANT-72](https://app.plane.so/portolan/browse/SEXTANT-72/) | two `combinator` catalogs exhausting the helper depth in one resolve file two `routing_depth` rows under one identity |
| OI-98 | [SEXTANT-73](https://app.plane.so/portolan/browse/SEXTANT-73/) | the whole-map skip in `request_params` is by EXACT erased type, where Spring's is `isAssignableFrom` |
| OI-99 | [SEXTANT-74](https://app.plane.so/portolan/browse/SEXTANT-74/) | a helper reached as a member call ON the routing origin is not followed |
| OI-100 | [SEXTANT-75](https://app.plane.so/portolan/browse/SEXTANT-75/) | the Spring router's `Supplier<RouterFunction>` bodies do not follow helpers |
| OI-101 | [SEXTANT-76](https://app.plane.so/portolan/browse/SEXTANT-76/) | Ktor 2.x handler bodies name the interface receivers, which are not `via` owners |
| OI-102 | [SEXTANT-86](https://app.plane.so/portolan/browse/SEXTANT-86/) | a Javalin FLAT row's `Handler` lambda reads are invisible |
| OI-103 | [SEXTANT-87](https://app.plane.so/portolan/browse/SEXTANT-87/) | `AdaptedFunctionReference` is recognised by name and unmeasured |
| OI-104 | [SEXTANT-88](https://app.plane.so/portolan/browse/SEXTANT-88/) | a WRITTEN Micronaut name also accepts the parameter's hyphenated name, and the row states the written one alone |
| OI-105 | [SEXTANT-89](https://app.plane.so/portolan/browse/SEXTANT-89/) | `optional` for a Kotlin default parameter assumes `kotlin-reflect` at runtime |
| OI-106 | [SEXTANT-90](https://app.plane.so/portolan/browse/SEXTANT-90/) | the field ladder has no bean rung: a `Publisher`, `WebClient` or `KafkaTemplate` built in one `@Bean` method and injected into another is still unresolved |
| OI-107 | [SEXTANT-93](https://app.plane.so/portolan/browse/SEXTANT-93/) | `sends_to` edges have no reader |
| OI-109 | [SEXTANT-94](https://app.plane.so/portolan/browse/SEXTANT-94/) | a spec configurer adding queues is a miss |
| OI-110 | [SEXTANT-95](https://app.plane.so/portolan/browse/SEXTANT-95/) | a container built two beans away is unresolved |
| OI-111 | [SEXTANT-96](https://app.plane.so/portolan/browse/SEXTANT-96/) | Gateway `filters` rewrite the upstream path and are not read |
| OI-112 | [SEXTANT-97](https://app.plane.so/portolan/browse/SEXTANT-97/) | `IntegrationFlow.from(<adapter bean>)` is not declared |
| OI-113 | [SEXTANT-107](https://app.plane.so/portolan/browse/SEXTANT-107/) | `resolved_config` carries no declaration order |
| OI-114 | [SEXTANT-108](https://app.plane.so/portolan/browse/SEXTANT-108/) | `${key:default}` in a channel name never applies the default |
| OI-115 | [SEXTANT-109](https://app.plane.so/portolan/browse/SEXTANT-109/) | `_fold`'s captures are LAST-WINS, so a second `channel` and a second `handle` each overwrite the first (merged with `OI-121`) |
| OI-116 | [SEXTANT-110](https://app.plane.so/portolan/browse/SEXTANT-110/) | `read_by`/`sends_to` edges are written once per vararg destination |
| OI-117 | [SEXTANT-111](https://app.plane.so/portolan/browse/SEXTANT-111/) | the container hop re-walks the bean's chain per reference |
| OI-118 | [SEXTANT-114](https://app.plane.so/portolan/browse/SEXTANT-114/) | `_REQUIREMENT_KINDS` is spelled in two engines |
| OI-119 | [SEXTANT-115](https://app.plane.so/portolan/browse/SEXTANT-115/) | the descriptor gate reads `matches.methods` only, so a `fluent` catalog's `roots:`/`steps:`/`beans:` descriptors are outside it entirely (merged with `OI-129`) |
| OI-120 | [SEXTANT-116](https://app.plane.so/portolan/browse/SEXTANT-116/) | `setTopicExpression(e)` followed by `setTopic("t")` reads unresolved |
| OI-121 | [SEXTANT-117](https://app.plane.so/portolan/browse/SEXTANT-117/) | `handler` is a last-wins slot · **MERGED INTO `OI-115` (2026-10-18)** |
| OI-122 | [SEXTANT-118](https://app.plane.so/portolan/browse/SEXTANT-118/) | the linking tier's metadata refinement rule is stated twice and built nowhere |
| OI-123 | [SEXTANT-126](https://app.plane.so/portolan/browse/SEXTANT-126/) | Cadence is excluded by fqn, and nobody has measured whether it is one protocol or two |
| OI-124 | [SEXTANT-127](https://app.plane.so/portolan/browse/SEXTANT-127/) | the programmatic Temporal worker derives nothing, and the mechanism that would fix it does not exist |
| OI-125 | [SEXTANT-128](https://app.plane.so/portolan/browse/SEXTANT-128/) | `request(...)` derives no reply shape, because the reply type is the call's RETURN type |
| OI-126 | [SEXTANT-129](https://app.plane.so/portolan/browse/SEXTANT-129/) | a `MessageConsumer` or `MessageProducer` handed to another method before its terminal derives nothing |
| OI-127 | [SEXTANT-130](https://app.plane.so/portolan/browse/SEXTANT-130/) | `registerWorkflowImplementationFactory` and the SDK's own start-up validations are reproduced by nothing |
| OI-128 | [SEXTANT-135](https://app.plane.so/portolan/browse/SEXTANT-135/) | CP-10 files a descriptor two versions both declare under the FIRST version alone |
| OI-129 | [SEXTANT-136](https://app.plane.so/portolan/browse/SEXTANT-136/) | the descriptor gate reads `matches.methods` only · **MERGED INTO `OI-119` (2026-10-18)** |
| OI-130 | [SEXTANT-137](https://app.plane.so/portolan/browse/SEXTANT-137/) | `@KafkaListener(value = "a", groupId = "b")` writes two contradicting consumer groups where Micronaut resolves one |
| OI-131 | [SEXTANT-138](https://app.plane.so/portolan/browse/SEXTANT-138/) | `uniqueGroupId = true` makes the recorded consumer group a PREFIX of the one joined |
| OI-132 | [SEXTANT-139](https://app.plane.so/portolan/browse/SEXTANT-139/) | `request_requirements` wrote its `endpoint_metadata` values UNREDACTED into the export |
| OI-133 | [SEXTANT-144](https://app.plane.so/portolan/browse/SEXTANT-144/) | a VOID ordinary method is read as a construction, so an identity entry naming one would answer what the receiver is |
| OI-134 | [SEXTANT-121](https://app.plane.so/portolan/browse/SEXTANT-121/) | one identity is written on up to 26 rows, and 10 of the 18 cannot move without a measurement |
| OI-135 | [SEXTANT-120](https://app.plane.so/portolan/browse/SEXTANT-120/) | an invented hop key loads silently, and neither cheap way of closing that works |
| OI-136 | [SEXTANT-133](https://app.plane.so/portolan/browse/SEXTANT-133/) | the sixth edge is deferred: 16 of 756 asked positions, and the endpoints publish either way · **THE EDGE LANDED 2026-10-18; capability 9.19's remaining shapes stay open** |
| OI-138 | [SEXTANT-132](https://app.plane.so/portolan/browse/SEXTANT-132/) | outbound addresses are 1 of 6 on a real multi-service Spring Boot system |
| OI-141 | [SEXTANT-104](https://app.plane.so/portolan/browse/SEXTANT-104/) | a binding's literal value is not a fact, and it is worth one row today |
| OI-146 | [SEXTANT-103](https://app.plane.so/portolan/browse/SEXTANT-103/) | a destination a catalog cannot address drops the row and says nothing |
| OI-147 | [SEXTANT-102](https://app.plane.so/portolan/browse/SEXTANT-102/) | RocketMQ is catalogued nowhere, and it is absent from COVERAGE as well |
| OI-149 | [SEXTANT-101](https://app.plane.so/portolan/browse/SEXTANT-101/) | a nested aggregator's modules are invisible, so 323 endpoints' response contracts are open |
| OI-152 | [SEXTANT-1](https://app.plane.so/portolan/browse/SEXTANT-1/) | a host assembled through a map, three providers and a health check is not traceable, and is now NAMED |
| OI-153 | [SEXTANT-7](https://app.plane.so/portolan/browse/SEXTANT-7/) | a hole in an assembled address is NAMED after the value that fills it |
| OI-155 | [SEXTANT-188](https://app.plane.so/portolan/browse/SEXTANT-188/) | `preserves` is the only identity key with no closed-set validation |
| OI-156 | [SEXTANT-99](https://app.plane.so/portolan/browse/SEXTANT-99/) | `authority_of` reads operand 0 as the authority without checking it is the one `<host>` names |
| OI-157 | [SEXTANT-100](https://app.plane.so/portolan/browse/SEXTANT-100/) | a destination that differs per BRANCH publishes one row or none, never one row per branch |
| OI-158 | [SEXTANT-9](https://app.plane.so/portolan/browse/SEXTANT-9/) | two calls differing ONLY in their query string now dedup to one row |
| OI-159 | [SEXTANT-69](https://app.plane.so/portolan/browse/SEXTANT-69/) | framework and build-tool knowledge in the common stitch tier, three instances |
| OI-160 | [SEXTANT-70](https://app.plane.so/portolan/browse/SEXTANT-70/) | `system_analyze` is 95 lines of pipeline inside the API facade |
| OI-161 | [SEXTANT-79](https://app.plane.so/portolan/browse/SEXTANT-79/) | `stitch` reads another engine's private block and a sibling's internal constant |
| OI-162 | [SEXTANT-80](https://app.plane.so/portolan/browse/SEXTANT-80/) | a composed gateway link's `from_*` matches no endpoint row |
| OI-163 | [SEXTANT-81](https://app.plane.so/portolan/browse/SEXTANT-81/) | `StripPrefix` declared as a default filter is not read, so the route is refused |
| OI-164 | [SEXTANT-82](https://app.plane.so/portolan/browse/SEXTANT-82/) | a `Path` predicate with several comma-separated patterns is read as one |
| OI-165 | [SEXTANT-83](https://app.plane.so/portolan/browse/SEXTANT-83/) | a participant's name is interpolated into the federated view's SQL |
| OI-166 | [SEXTANT-84](https://app.plane.so/portolan/browse/SEXTANT-84/) | loading 101 catalogs is more than half of a system run |
| OI-168 | [SEXTANT-12](https://app.plane.so/portolan/browse/SEXTANT-12/) | a module resolving NO configuration key still gets a `default` verdict per condition |
| OI-170 | [SEXTANT-14](https://app.plane.so/portolan/browse/SEXTANT-14/) | a call declared on a generic framework type lists every repository that extends it |
| OI-171 | [SEXTANT-15](https://app.plane.so/portolan/browse/SEXTANT-15/) | relaxed spellings of the profile keys are not read |
| OI-172 | [SEXTANT-16](https://app.plane.so/portolan/browse/SEXTANT-16/) | the `@ConditionalOnBean(annotation = …)` criterion ignores the type hierarchy |
| OI-173 | [SEXTANT-17](https://app.plane.so/portolan/browse/SEXTANT-17/) | symbol parsing in SQL: the `candidate_presence` view cuts a symbol on `#` |
| OI-174 | [SEXTANT-21](https://app.plane.so/portolan/browse/SEXTANT-21/) | a body a conditional bean declares and an unconditional subclass bean inherits reads only the declaring bean's conditions |
| OI-175 | [SEXTANT-22](https://app.plane.so/portolan/browse/SEXTANT-22/) | a bare `user:pass@host` configuration value under a key naming no secret is not masked |
| OI-176 | [SEXTANT-24](https://app.plane.so/portolan/browse/SEXTANT-24/) | a raw `/` inside a URL's password splits the authority early |
| OI-177 | [SEXTANT-25](https://app.plane.so/portolan/browse/SEXTANT-25/) | a malformed `redact:` value pattern in one module fails `system analyze` without naming the module |
| OI-178 | [SEXTANT-26](https://app.plane.so/portolan/browse/SEXTANT-26/) | the URL userinfo strip can eat the next value in compact raw text |
| OI-179 | [SEXTANT-33](https://app.plane.so/portolan/browse/SEXTANT-33/) | `resolved_peers`' SQL substitution cannot read a `:default` |
| OI-180 | [SEXTANT-34](https://app.plane.so/portolan/browse/SEXTANT-34/) | `config_join._channel_name` is a second placeholder walk beside `substitute` |
| OI-181 | [SEXTANT-35](https://app.plane.so/portolan/browse/SEXTANT-35/) | a relaxed-key collision reads a different spelling in `resolved_schedules` (and, since OI-322, `resolved_peers`) than in `resolve_config` |
| OI-182 | [SEXTANT-36](https://app.plane.so/portolan/browse/SEXTANT-36/) | only the first declared config model is read for a scheduled expression, and `resolved_config` has no model column |
| OI-183 | [SEXTANT-37](https://app.plane.so/portolan/browse/SEXTANT-37/) | the boundary vocabulary's `schedule` identity collides under `@Schedules` |
| OI-184 | [SEXTANT-46](https://app.plane.so/portolan/browse/SEXTANT-46/) | `substitute` does not model two `PlaceholderParser` behaviours CP-48 read: the whole-inside lookup and the escape character |
| OI-185 | [SEXTANT-47](https://app.plane.so/portolan/browse/SEXTANT-47/) | a `${…}` naming the activation key resolves inside `resolve_config` but reads `missing_key` in `resolved_schedules` |
| OI-186 | [SEXTANT-48](https://app.plane.so/portolan/browse/SEXTANT-48/) | a gRPC client's configured address is not read as its peer, for net.devh and Quarkus |
| OI-188 | [SEXTANT-49](https://app.plane.so/portolan/browse/SEXTANT-49/) | an `@GrpcClient` on a METHOD (net.devh setter injection) joins no stub type and derives nothing |
| OI-189 | [SEXTANT-51](https://app.plane.so/portolan/browse/SEXTANT-51/) | an empty `connector=` on a SmallRye channel is a question where Quarkus likely sees an orphan |
| OI-190 | [SEXTANT-65](https://app.plane.so/portolan/browse/SEXTANT-65/) | under the POM-reading fallback, a test-scoped in-memory connector counts toward the sole one |
| OI-192 | [SEXTANT-66](https://app.plane.so/portolan/browse/SEXTANT-66/) | Quarkus's Mutiny gRPC forms reach no service identity: the client is unresolved, the service unjoined · **CLOSED 2026-10-26** (PR #70, CI run 40253274692) |
| OI-194 | [SEXTANT-67](https://app.plane.so/portolan/browse/SEXTANT-67/) | an UNTABLED SmallRye connector beside a tabled one leaves the tabled one looking sole |
| OI-195 | [SEXTANT-68](https://app.plane.so/portolan/browse/SEXTANT-68/) | a Quarkus `%profile.`-prefixed key is read as a literal key, not as that profile's value |
| OI-196 | [SEXTANT-189](https://app.plane.so/portolan/browse/SEXTANT-189/) | a call through an injected client interface stays narrowed to every implementor, not the bean the framework injects |
| OI-197 | [SEXTANT-190](https://app.plane.so/portolan/browse/SEXTANT-190/) | curation (FR-15, FR-16; M01, D03) is designed and not built, including correcting a self-call pairing |
| OI-198 | [SEXTANT-191](https://app.plane.so/portolan/browse/SEXTANT-191/) | HTTP, SOAP and messaging self-calls are still a self_exchange question, not ruling C's hop |
| OI-199 | [SEXTANT-192](https://app.plane.so/portolan/browse/SEXTANT-192/) | a delegated identity is read only where the marker call sits on the outer class |
| OI-200 | [SEXTANT-193](https://app.plane.so/portolan/browse/SEXTANT-193/) | a MutinyBean implementor with no delegate field is skipped without a question |
| OI-201 | [SEXTANT-194](https://app.plane.so/portolan/browse/SEXTANT-194/) | a gRPC identity that is contended, not unreadable, still files the "SERVICE_NAME unreadable" question |
| OI-202 | [SEXTANT-195](https://app.plane.so/portolan/browse/SEXTANT-195/) | a gRPC service reaching the generated ImplBase through an intermediate class is not named as its RPC's handler |
| OI-203 | [SEXTANT-196](https://app.plane.so/portolan/browse/SEXTANT-196/) | a grpc-kotlin coroutine stub's self-call is fenced but gets no hop, so its trace ends at a library boundary |
| OI-204 | [SEXTANT-197](https://app.plane.so/portolan/browse/SEXTANT-197/) | an unknown key inside a catalog's delegating_bean block is not refused |
| OI-205 | [SEXTANT-198](https://app.plane.so/portolan/browse/SEXTANT-198/) | C#/.NET has no scanner (language order 7) |
| OI-206 | [SEXTANT-199](https://app.plane.so/portolan/browse/SEXTANT-199/) | Ktor: HTTP client, WebSockets and SSE are not read (Java/Kotlin framework order 1) |
| OI-207 | [SEXTANT-200](https://app.plane.so/portolan/browse/SEXTANT-200/) | Vert.x: one Web row and the WebClient are not read (Java/Kotlin framework order 3) |
| OI-208 | [SEXTANT-201](https://app.plane.so/portolan/browse/SEXTANT-201/) | Python has no scanner: FastAPI, Flask, Django (language order 2) |
| OI-209 | [SEXTANT-202](https://app.plane.so/portolan/browse/SEXTANT-202/) | JavaScript/TypeScript has no scanner: Node.js, Express, NestJS (language order 3) |
| OI-210 | [SEXTANT-203](https://app.plane.so/portolan/browse/SEXTANT-203/) | Go has no scanner (language order 4) |
| OI-211 | [SEXTANT-204](https://app.plane.so/portolan/browse/SEXTANT-204/) | Rust has no scanner (language order 5) |
| OI-212 | [SEXTANT-205](https://app.plane.so/portolan/browse/SEXTANT-205/) | Swift has no scanner (language order 6) |
| OI-213 | [SEXTANT-206](https://app.plane.so/portolan/browse/SEXTANT-206/) | the route-requirements store has no protocol column, so an HTTP and an SSE row with one handler at one path would share requirements |
| OI-214 | [SEXTANT-207](https://app.plane.so/portolan/browse/SEXTANT-207/) | a field-annotation lookup ignored which method wrote the field, so a static setter could borrow a constructor parameter's annotation (fixed on `cov/ktor-client-ws-sse`) |
| OI-215 | [SEXTANT-208](https://app.plane.so/portolan/browse/SEXTANT-208/) | Ktor client base: the last `url(…)` setter by position under a branch publishes one branch's base |
| OI-216 | [SEXTANT-209](https://app.plane.so/portolan/browse/SEXTANT-209/) | Ktor client base: four ladder shapes are read wrongly or declined (a caller-supplied block overriding a declared base — FIXED on `cov/ktor-client-ws-sse`; still open: `config += shared`, a non-parent rung nested in another rung's block, a `headers.append` decline losing a resolved base) |
| OI-217 | [SEXTANT-210](https://app.plane.so/portolan/browse/SEXTANT-210/) | the catalog hash omits `type-models/` and `server-models/`, so an edit there does not change it |
| OI-218 | [SEXTANT-211](https://app.plane.so/portolan/browse/SEXTANT-211/) | Ktor manual SSE (a `get` route writing `ContentType.Text.EventStream`) is an `http` row, not an `sse` row |
| OI-219 | [SEXTANT-212](https://app.plane.so/portolan/browse/SEXTANT-212/) | Kotlin 2.4 metadata is unreadable (`kotlin-metadata-jvm` 2.2.0): every class kotlinc 2.4 compiles is `partial`, loses nullability, suspend returns, parameter defaults and extension-receiver marks, and an extension's `$default` call is mis-projected (fixed on `fix/kotlin-2.4-metadata`) |
| OI-220 | [SEXTANT-213](https://app.plane.so/portolan/browse/SEXTANT-213/) | Ktor type-safe Resources routing (`get<T>`, `handle<T>`) derives nothing |
| OI-221 | [SEXTANT-214](https://app.plane.so/portolan/browse/SEXTANT-214/) | Ktor follow-ups from the final review: four client and verb gaps (logged, not fixed) |
| OI-222 | [SEXTANT-215](https://app.plane.so/portolan/browse/SEXTANT-215/) | dolphinscheduler: a Quartz trigger gains a false cron from an unrelated field writer — **closed 2026-10-29** (value walk: a read on an object from outside borrows no other object's writes) |
| OI-223 | [SEXTANT-216](https://app.plane.so/portolan/browse/SEXTANT-216/) | a nested type in a written chain reads Outer$Inner, not Outer.Inner |
| OI-224 | [SEXTANT-217](https://app.plane.so/portolan/browse/SEXTANT-217/) | two literal branches with different candidates on one path pair every way |
| OI-225 | [SEXTANT-218](https://app.plane.so/portolan/browse/SEXTANT-218/) | inexact answers are not refused by fluent._assembled_text and path_prefix, and with_authority can upgrade them |
| OI-226 | [SEXTANT-219](https://app.plane.so/portolan/browse/SEXTANT-219/) | values._through_receiver now answers not_readable where it passed non_enumerable through |
| OI-227 | [SEXTANT-220](https://app.plane.so/portolan/browse/SEXTANT-220/) | the shadow recorder files narrowed literals as would_resolve |
| OI-228 | [SEXTANT-221](https://app.plane.so/portolan/browse/SEXTANT-221/) | the value walk's memo is keyed without calling frames |
| OI-229 | [SEXTANT-222](https://app.plane.so/portolan/browse/SEXTANT-222/) | Quartz: a trigger chain must reach build() in its own method; a configured cron is read only as the root's direct argument |
| OI-230 | [SEXTANT-223](https://app.plane.so/portolan/browse/SEXTANT-223/) | the execute-join reads content past a getter view; safe only while built values are immutable |
| OI-231 | [SEXTANT-224](https://app.plane.so/portolan/browse/SEXTANT-224/) | constant field writes are not tied to the constructor that made them |
| OI-232 | [SEXTANT-225](https://app.plane.so/portolan/browse/SEXTANT-225/) | Quartz: one job key on two job chains publishes both jobs for one trigger |
| OI-233 | [SEXTANT-226](https://app.plane.so/portolan/browse/SEXTANT-226/) | Quartz: a branch between literals in one method reads as "not tied down" (class, cron) or "not in the code" (name) |
| OI-234 | [SEXTANT-227](https://app.plane.so/portolan/browse/SEXTANT-227/) | value walk: a chained constructor's default is dropped on an object from outside |
| OI-235 | [SEXTANT-228](https://app.plane.so/portolan/browse/SEXTANT-228/) | Quartz: a trigger name read at runtime on one path is ignored when another path states one |
| OI-236 | [SEXTANT-229](https://app.plane.so/portolan/browse/SEXTANT-229/) | A writer's parameter is read in the reader's frames |
| OI-237 | [SEXTANT-230](https://app.plane.so/portolan/browse/SEXTANT-230/) | The dead-write filter drops only uncalled private methods |
| OI-238 | [SEXTANT-231](https://app.plane.so/portolan/browse/SEXTANT-231/) | The walk memo key omits frames |
| OI-239 | [SEXTANT-232](https://app.plane.so/portolan/browse/SEXTANT-232/) | The fluent dedup key keeps the first object's shapes and metadata |
| OI-240 | [SEXTANT-233](https://app.plane.so/portolan/browse/SEXTANT-233/) | The backward prefix walk misses a base URL set as a statement on a held builder |
| OI-241 | [SEXTANT-234](https://app.plane.so/portolan/browse/SEXTANT-234/) | The installed prefix is chosen from the handler's declaring type |
| OI-242 | [SEXTANT-235](https://app.plane.so/portolan/browse/SEXTANT-235/) | config_join picks binding candidates by method name across every class |
| OI-243 | [SEXTANT-236](https://app.plane.so/portolan/browse/SEXTANT-236/) | Row presence is decided per class, not per bean |
| OI-244 | [SEXTANT-237](https://app.plane.so/portolan/browse/SEXTANT-237/) | A direct other.f read carries no receiver |
| OI-245 | [SEXTANT-238](https://app.plane.so/portolan/browse/SEXTANT-238/) | Two setter calls on one object both answer: setTopic("a"); setTopic("b") |
| OI-246 | [SEXTANT-239](https://app.plane.so/portolan/browse/SEXTANT-239/) | Two direct reads of one field can pair two different writes |
| OI-247 | [SEXTANT-240](https://app.plane.so/portolan/browse/SEXTANT-240/) | A constructor the object's constructor never runs still writes every object |
| OI-248 | [SEXTANT-241](https://app.plane.so/portolan/browse/SEXTANT-241/) | this.setX(…) inside the class is inexact for every object, and a getter called on this is not placed |
| OI-249 | [SEXTANT-242](https://app.plane.so/portolan/browse/SEXTANT-242/) | The object-read cycle cut has no calling context |
| OI-250 | [SEXTANT-243](https://app.plane.so/portolan/browse/SEXTANT-243/) | A read with one unplaced receiver end is not placed at all: ruoyi's getAdminApi().getPrefix() still answers /app-api — **closed 2026-10-30** by `c29fc0e8` (value walk: each receiver path is answered by itself) |
| OI-251 | [SEXTANT-244](https://app.plane.so/portolan/browse/SEXTANT-244/) | candidate_presence decides a call's presence per class, not per object: a call through an inherited method stands for every subclass; needs a receiver-class column on call_edges (related to OI-243) |
| OI-252 | [SEXTANT-245](https://app.plane.so/portolan/browse/SEXTANT-245/) | grpc-java ImplBase path assumes registration: a class extending the generated ImplBase is a handler whether or not anything registers it |
| OI-253 | [SEXTANT-246](https://app.plane.so/portolan/browse/SEXTANT-246/) | read a sibling Maven module's bytecode: Mesh's route wrapper, Hono's service-base pass-through |
| OI-254 | [SEXTANT-247](https://app.plane.so/portolan/browse/SEXTANT-247/) | vertx-eventbus-chain.yml still says the chain walk is per method body |
| OI-255 | [SEXTANT-248](https://app.plane.so/portolan/browse/SEXTANT-248/) | A WebClient host Vert.x ignores is still published: a null host or a negative port gives inventory:-1 |
| OI-256 | [SEXTANT-249](https://app.plane.so/portolan/browse/SEXTANT-249/) | Properties.getProperty(key) is not read as a configuration key: no configuration-read table exists |
| OI-257 | [SEXTANT-250](https://app.plane.so/portolan/browse/SEXTANT-250/) | An options object handed to module code as an argument (configure(options)) is not treated as possibly configuring it |
| OI-258 | [SEXTANT-251](https://app.plane.so/portolan/browse/SEXTANT-251/) | A Mutiny Vert.x handler that is an object of a module class implementing Consumer is not read: handler_methods is one list per catalog |
| OI-259 | [SEXTANT-252](https://app.plane.so/portolan/browse/SEXTANT-252/) | Request reads in an RxJava 3 or Mutiny Vert.x handler's body give no requirement rows |
| OI-260 | [SEXTANT-253](https://app.plane.so/portolan/browse/SEXTANT-253/) | A Vert.x route path built by String.format has no path: all 17 rows of Hono's device-registry-base |
| OI-261 | [SEXTANT-256](https://app.plane.so/portolan/browse/SEXTANT-256/) | A Vert.x handler outside io.vertx.ext.web.handler (ValidationHandler, ProxyHandler) is read as not readable here, so the row names no handler (fixed on `cov/vertx`; `ProxyHandler` answers and stays a stated boundary) |
| OI-262 | [SEXTANT-254](https://app.plane.so/portolan/browse/SEXTANT-254/) | A value stored through a library call that returns its argument (this.client = Objects.requireNonNull(c)) ends the producer walk: the WebClient's base is lost |
| OI-263 | [SEXTANT-257](https://app.plane.so/portolan/browse/SEXTANT-257/) | Vert.x routes with one verb and path on two different routers are narrowed against each other (fixed on `cov/vertx`) |
| OI-264 | [SEXTANT-255](https://app.plane.so/portolan/browse/SEXTANT-255/) | A module whose routes come from an OpenAPI file through RouterBuilder gets no word in its document saying so |
| OI-265 | [SEXTANT-258](https://app.plane.so/portolan/browse/SEXTANT-258/) | A route path held in a local that a lambda captures is not read (fixed on `cov/vertx`) |
| OI-266 | [SEXTANT-259](https://app.plane.so/portolan/browse/SEXTANT-259/) | An instance lambda's captured values are bound one position off: the capture site's first argument is the receiver, not body parameter 0 (fixed on `cov/vertx`) |
| OI-267 | [SEXTANT-263](https://app.plane.so/portolan/browse/SEXTANT-263/) | A url assembled by concatenation with a method parameter is published from one caller's literal, even when another caller's value is unread |
| OI-268 | [SEXTANT-260](https://app.plane.so/portolan/browse/SEXTANT-260/) | A Vert.x route whose router the walk reaches no end for falls back to serving at the root |
| OI-269 | [SEXTANT-261](https://app.plane.so/portolan/browse/SEXTANT-261/) | A verbless Vert.x route and a verb route on the same path are never ordered against each other |
| OI-270 | [SEXTANT-262](https://app.plane.so/portolan/browse/SEXTANT-262/) | The pass-through reader does not read a handle method inherited from an interface default (or Kotlin DefaultImpls) |
| OI-271 | [SEXTANT-264](https://app.plane.so/portolan/browse/SEXTANT-264/) | A question's method/path markers come from the first registration filed at its identity |
| OI-272 | [SEXTANT-266](https://app.plane.so/portolan/browse/SEXTANT-266/) | The per-path truth fix, then PR #88 (Vert.x) merged (Java/Kotlin complete, SEXTANT-265) |
| OI-273 | [SEXTANT-267](https://app.plane.so/portolan/browse/SEXTANT-267/) | A Gradle project with no group is refused (no module id); the Kotlin examples cannot be analysed |
| OI-274 | [SEXTANT-268](https://app.plane.so/portolan/browse/SEXTANT-268/) | Android modules are not detected: no java plugin, so no classes are read (outbound only) |
| OI-275 | [SEXTANT-269](https://app.plane.so/portolan/browse/SEXTANT-269/) | Vert.x drops a refused route; give routes the `refused` column |
| OI-276 | [SEXTANT-270](https://app.plane.so/portolan/browse/SEXTANT-270/) | Quartz collection forms of `scheduleJob`: the effect is stated, not built |
| OI-277 | [SEXTANT-271](https://app.plane.so/portolan/browse/SEXTANT-271/) | Per-path truth review 2 minors (m1-m10) |
| OI-278 | [SEXTANT-272](https://app.plane.so/portolan/browse/SEXTANT-272/) | Rule 9 review 3 minors: a finally copy counts as a split; Kotlin `?.` untested end to end |
| OI-279 | [SEXTANT-273](https://app.plane.so/portolan/browse/SEXTANT-273/) | Give the request shape its own resolution, apart from the address (Ktor `setBody` branches) |
| OI-280 | [SEXTANT-274](https://app.plane.so/portolan/browse/SEXTANT-274/) | An escape on one branch adds a separate `GET None None unresolved` row beside the resolved rows |
| OI-281 | [SEXTANT-275](https://app.plane.so/portolan/browse/SEXTANT-275/) | Vert.x routes registered through `setupCallback(route)` derive no row |
| OI-282 | [SEXTANT-276](https://app.plane.so/portolan/browse/SEXTANT-276/) | A recursive helper adds an extra `None None None unresolved` row beside its resolved row |
| OI-283 | [SEXTANT-277](https://app.plane.so/portolan/browse/SEXTANT-277/) | Two Vert.x client factories on a ternary give one `None partial` row instead of one row per factory |
| OI-284 | [SEXTANT-278](https://app.plane.so/portolan/browse/SEXTANT-278/) | A branch inside a helper ignores the caller's constant argument |
| OI-285 | [SEXTANT-279](https://app.plane.so/portolan/browse/SEXTANT-279/) | A Vert.x request port set in a helper reads as unknown (fixed in PR #89) |
| OI-286 | [SEXTANT-280](https://app.plane.so/portolan/browse/SEXTANT-280/) | An options object or builder mutated through a getter, a holder object, an array or another method reads as untouched |
| OI-287 | [SEXTANT-281](https://app.plane.so/portolan/browse/SEXTANT-281/) | A second send of the same request after a JDK hand-off gets no row |
| OI-288 | [SEXTANT-282](https://app.plane.so/portolan/browse/SEXTANT-282/) | A request built by a subclass of a catalog type gives no row |
| OI-289 | [SEXTANT-283](https://app.plane.so/portolan/browse/SEXTANT-283/) | A helper entered twice with the same field or parameter is read as two different arguments |
| OI-290 | [SEXTANT-284](https://app.plane.so/portolan/browse/SEXTANT-284/) | A URL passed through a Kotlin extension function's parameter is not followed back to its literal |
| OI-291 | [SEXTANT-285](https://app.plane.so/portolan/browse/SEXTANT-285/) | A nested no-group sibling's facts go into a folder whose name holds a colon (Windows refuses it) |
| OI-292 | [SEXTANT-286](https://app.plane.so/portolan/browse/SEXTANT-286/) | System analyze does not link a call to `host:port` to the participant named `host` |
| OI-293 | [SEXTANT-287](https://app.plane.so/portolan/browse/SEXTANT-287/) | The extractor given no `--classes` reports 0 documents and exits 0 instead of failing |
| OI-294 | [SEXTANT-288](https://app.plane.so/portolan/browse/SEXTANT-288/) | Actor send whose message is built by a static factory reads "class not read" |
| OI-295 | [SEXTANT-289](https://app.plane.so/portolan/browse/SEXTANT-289/) | Actor handler predicate cases: non-literal class and predicate-only onCommand over-reach |
| OI-296 | [SEXTANT-290](https://app.plane.so/portolan/browse/SEXTANT-290/) | ForAnyState case registered before forState gives a hop to a handler that never runs |
| OI-297 | [SEXTANT-291](https://app.plane.so/portolan/browse/SEXTANT-291/) | Classic pub-sub Send to the module's own Put path stays outbound |
| OI-298 | [SEXTANT-292](https://app.plane.so/portolan/browse/SEXTANT-292/) | Akka 2.7+ catalogs unmeasured (repo.akka.io needs a token) |
| OI-299 | [SEXTANT-293](https://app.plane.so/portolan/browse/SEXTANT-293/) | Dispatch: a static event factory called through a subclass is not read |
| OI-300 | [SEXTANT-294](https://app.plane.so/portolan/browse/SEXTANT-294/) | Dispatch: a Spring listener's return value is republished, no hop |
| OI-301 | [SEXTANT-295](https://app.plane.so/portolan/browse/SEXTANT-295/) | Dispatch: derived Kotlin flows (map/filter/onEach) get a new key |
| OI-302 | [SEXTANT-296](https://app.plane.so/portolan/browse/SEXTANT-296/) | Dispatch: CDI fire-site qualifiers not read; CDI hops unchecked on real code |
| OI-303 | [SEXTANT-297](https://app.plane.so/portolan/browse/SEXTANT-297/) | Dispatch: a receive whose lambda handler was not read looks like "no receiver" in hops |
| OI-304 | [SEXTANT-298](https://app.plane.so/portolan/browse/SEXTANT-298/) | Retrofit made by Dagger/Hilt @Provides methods: server address not read (row partial) |
| OI-305 | [SEXTANT-299](https://app.plane.so/portolan/browse/SEXTANT-299/) | MicroProfile RestClientBuilder: address of the object that made the client not read (made_by) |
| OI-306 | [SEXTANT-300](https://app.plane.so/portolan/browse/SEXTANT-300/) | Spring @HttpExchange via HttpServiceProxyFactory: client address not read (argument hop + bean model) |
| OI-307 | [SEXTANT-301](https://app.plane.so/portolan/browse/SEXTANT-301/) | Retrofit made_by limits: requireNonNull receiver, non-literal class argument, builder passed before build(), baseUrl(HttpUrl/URL), expression base |
| OI-308 | [SEXTANT-302](https://app.plane.so/portolan/browse/SEXTANT-302/) | Request chains: a step in a helper or lambda before the hand-off is not folded (row partial) |
| OI-309 | [SEXTANT-303](https://app.plane.so/portolan/browse/SEXTANT-303/) | Ktor/request chains: builder after a suspension, HttpStatement.<init> as the send, two-send client, void by-name terminal, path-less retry rows |
| OI-310 | [SEXTANT-304](https://app.plane.so/portolan/browse/SEXTANT-304/) | Android detection limits: flavored library join, Java resources, AGP 7.4–7.x unmeasured, empty class folders, no AGP 8 fixture |
| OI-311 | [SEXTANT-305](https://app.plane.so/portolan/browse/SEXTANT-305/) | Kotlin Multiplatform modules: jvmMain Java sources unattributed, two jvm targets give a gap, -target suffix may collide with a real project |
| OI-312 | [SEXTANT-306](https://app.plane.so/portolan/browse/SEXTANT-306/) | Gradle detector: Gradle 5.x rejecting --no-configuration-cache is reported as "distribution not present" |
| OI-313 | [SEXTANT-307](https://app.plane.so/portolan/browse/SEXTANT-307/) | Analysis wipes render/ at a repository root that is also a module, removing system.md |
| OI-314 | [SEXTANT-308](https://app.plane.so/portolan/browse/SEXTANT-308/) | Maven: profiles activated at deploy time (-P) are not evaluated; no narrower gap stated after the declared-set gap moved |
| OI-315 | [SEXTANT-309](https://app.plane.so/portolan/browse/SEXTANT-309/) | Dagger/Hilt recipe hop limits: a recipe in a jar the analysis does not scan (not a reactor sibling, not opted in), Provider<T>/Lazy<T>, @Binds/@BindsInstance/component dependencies, field injection (row partial) |
| OI-316 | [SEXTANT-310](https://app.plane.so/portolan/browse/SEXTANT-310/) | Dagger key not mirrored in three details: qualifier default attribute values, wildcard variance, primitive and boxed types as one key (answer none or ambiguous) |
| OI-317 | [SEXTANT-311](https://app.plane.so/portolan/browse/SEXTANT-311/) | Spring constructor injection: the value walk crosses @Bean method parameters only |
| OI-318 | [SEXTANT-312](https://app.plane.so/portolan/browse/SEXTANT-312/) | Koin and Metro: no recipe model (Koin is a lookup call; Metro needs its own bean-model file) |
| OI-319 | [SEXTANT-313](https://app.plane.so/portolan/browse/SEXTANT-313/) | Value walk: a recipe whose every return is off the path answers not_readable, where the caller loop answers nothing (no real input reaches it) |
| OI-320 | [SEXTANT-314](https://app.plane.so/portolan/browse/SEXTANT-314/) | Dagger recipe hop: a platform annotation (@Deprecated, Android @SuppressLint) on a @Provides method leaves its type's unqualified slots unread_type (safe direction) |
| OI-321 | [SEXTANT-315](https://app.plane.so/portolan/browse/SEXTANT-315/) | One reason list everywhere: configuration values, method lookup and hand-off reasons become a general reason plus a detail (ruled B, 2026-11-05) |
| OI-322 | [SEXTANT-316](https://app.plane.so/portolan/browse/SEXTANT-316/) | Peer join fills one placeholder only: an address with two (${host}:${port}) is never resolved |
| OI-323 | [SEXTANT-317](https://app.plane.so/portolan/browse/SEXTANT-317/) | A program that starts another program is not read as outbound |
| OI-324 | [SEXTANT-318](https://app.plane.so/portolan/browse/SEXTANT-318/) | Python types not worked out: container elements, type-variable library returns, dataclass fields, isinstance — **closed 2026-11-08** (#98, #99; leftovers OI-345) |
| OI-325 | [SEXTANT-319](https://app.plane.so/portolan/browse/SEXTANT-319/) | A warm Python analysis reuses nothing (polar warm 27.6 s against a 10 s target) — **closed 2026-11-07** (branch `cov/python-reuse`: a re-run keeps each unchanged file's facts and an unchanged resolve, D01 §7 "Reuse"; polar warm 3.0 s) |
| OI-326 | [SEXTANT-320](https://app.plane.so/portolan/browse/SEXTANT-320/) | Python closures are not read: a nested def's read of an enclosing name is unresolved |
| OI-327 | [SEXTANT-321](https://app.plane.so/portolan/browse/SEXTANT-321/) | exact_methods treats a Python classmethod as never overridden (fix before a Python catalog reads pass-through) |
| OI-328 | [SEXTANT-322](https://app.plane.so/portolan/browse/SEXTANT-322/) | A Python parameter's default value is not a fact (FastAPI Depends / Query defaults) |
| OI-329 | [SEXTANT-323](https://app.plane.so/portolan/browse/SEXTANT-323/) | Decorated Python methods: self.m() names the method, and the external detail does not name the decorator |
| OI-330 | [SEXTANT-324](https://app.plane.so/portolan/browse/SEXTANT-324/) | Decorator factories and reused decorators are not stated (lru_cache(maxsize), retry(...), deco = x(...)) |
| OI-331 | [SEXTANT-325](https://app.plane.so/portolan/browse/SEXTANT-325/) | Command-line gaps after click: typer, argparse, function entry points, group options, flag pairs, parameter types |
| OI-332 | [SEXTANT-326](https://app.plane.so/portolan/browse/SEXTANT-326/) | roots has no reason column: a command behind an unstated decorator says nothing about why its handler is empty |
| OI-333 | [SEXTANT-327](https://app.plane.so/portolan/browse/SEXTANT-327/) | A library module attribute answers no_writer where external may be truer (pytest.mark, System.out) |
| OI-334 | [SEXTANT-328](https://app.plane.so/portolan/browse/SEXTANT-328/) | Python type headers: 13 standard-library classes get none, and a header cannot carry parents_unread |
| OI-335 | [SEXTANT-329](https://app.plane.so/portolan/browse/SEXTANT-329/) | Python control flow: a missing implicit None after a swallowing with; break/continue values after a finally |
| OI-336 | [SEXTANT-330](https://app.plane.so/portolan/browse/SEXTANT-330/) | Python scanner minors: try-import binding, two import roots, property setters, dotted closed lists, globals() |
| OI-337 | [SEXTANT-331](https://app.plane.so/portolan/browse/SEXTANT-331/) | Python detector minors: tests/ requirements, egg-info, empty module lists, build-system-only, unreadable .gitignore |
| OI-338 | [SEXTANT-332](https://app.plane.so/portolan/browse/SEXTANT-332/) | The call-edges-drawn-last guard misses an aliased import or a direct derive |
| OI-339 | [SEXTANT-333](https://app.plane.so/portolan/browse/SEXTANT-333/) | A module-level for / with / except target is not a write, so a function reading that name gets the earlier value |
| OI-340 | [SEXTANT-334](https://app.plane.so/portolan/browse/SEXTANT-334/) | A field written from outside its class (obj.x = v) is not seen, so reads of it keep the class's own value |
| OI-341 | [SEXTANT-335](https://app.plane.so/portolan/browse/SEXTANT-335/) | Three catalog readers key a construction's object by receiver, which a virtual <init> does not have — **closed 2026-11-17** (`values.object_of`: the receiver where present, else the construction's own result; all three readers use it) |
| OI-342 | [SEXTANT-336](https://app.plane.so/portolan/browse/SEXTANT-336/) | Constructor dispatch adds only a subtype's own __init__, missing an inherited mixin __init__ |
| OI-343 | [SEXTANT-337](https://app.plane.so/portolan/browse/SEXTANT-337/) | The second binding round costs 5 s on polar after constructions answer instances |
| OI-344 | [SEXTANT-338](https://app.plane.so/portolan/browse/SEXTANT-338/) | Type-variable rule limits: Enum members, constrained TypeVars, overload type arguments, __new__, imported class subscripts |
| OI-345 | [SEXTANT-339](https://app.plane.so/portolan/browse/SEXTANT-339/) | Python type gaps left after OI-324: union receivers per member, body-first in the scanner, star imports in headers |
| OI-346 | [SEXTANT-340](https://app.plane.so/portolan/browse/SEXTANT-340/) | A pydantic @field_serializer changes a field's output type, which the shape does not read |
| OI-347 | [SEXTANT-341](https://app.plane.so/portolan/browse/SEXTANT-341/) | A construction of a subscripted class (Box[int]()) answers not_readable where external is meant |
| OI-348 | [SEXTANT-342](https://app.plane.so/portolan/browse/SEXTANT-342/) | A type written as text (a quoted annotation or string alias) is not read |
| OI-349 | [SEXTANT-343](https://app.plane.so/portolan/browse/SEXTANT-343/) | A generic type alias (Alias = list[T]; x: Alias[int]) is not substituted |
| OI-350 | [SEXTANT-344](https://app.plane.so/portolan/browse/SEXTANT-344/) | A class-body `x: Final = value` is written as an instance field |
| OI-351 | [SEXTANT-345](https://app.plane.so/portolan/browse/SEXTANT-345/) | Dispatch registration keys are read from static fields only, so an annotated class constant is skipped |
| OI-352 | [SEXTANT-346](https://app.plane.so/portolan/browse/SEXTANT-346/) | A conditional expression choosing between two marker calls gives no parameter marker |
| OI-353 | [SEXTANT-347](https://app.plane.so/portolan/browse/SEXTANT-347/) | A stated hand-off into a defaulted parameter does not read the default (entered_position) |
| OI-354 | [SEXTANT-348](https://app.plane.so/portolan/browse/SEXTANT-348/) | A function named `static` or `new` beside its body gives no parameter default |
| OI-355 | [SEXTANT-349](https://app.plane.so/portolan/browse/SEXTANT-349/) | A parameter default naming a module name rebound after the def takes every write of that name |
| OI-356 | [SEXTANT-350](https://app.plane.so/portolan/browse/SEXTANT-350/) | A local written on two branches with one class but different type arguments loses its owner |
| OI-357 | [SEXTANT-351](https://app.plane.so/portolan/browse/SEXTANT-351/) | class_object does not follow a re-export, so a class re-exported by a package is not taken for a class |
| OI-358 | [SEXTANT-352](https://app.plane.so/portolan/browse/SEXTANT-352/) | Construction typing gaps: a library class factory, and `x: type[X] = <not a call>` |
| OI-359 | [SEXTANT-353](https://app.plane.so/portolan/browse/SEXTANT-353/) | A library IntEnum header has kind class, because enum detection reads only written bases |
| OI-360 | [SEXTANT-354](https://app.plane.so/portolan/browse/SEXTANT-354/) | The resolve has no partial reuse: any changed fact re-runs it whole |
| OI-361 | [SEXTANT-355](https://app.plane.so/portolan/browse/SEXTANT-355/) | A non-generator handler returning Iterator[X] gets no response, where FastAPI keeps the annotation |
| OI-362 | [SEXTANT-356](https://app.plane.so/portolan/browse/SEXTANT-356/) | response_model=Out describes Out as nullable with an empty format, unlike the annotation -> Out |
| OI-363 | [SEXTANT-357](https://app.plane.so/portolan/browse/SEXTANT-357/) | A route with several handler alternatives reads the fallback response of the first only |
| OI-364 | [SEXTANT-358](https://app.plane.so/portolan/browse/SEXTANT-358/) | A route decorator reached through an alias on two paths is not read on both |
| OI-365 | [SEXTANT-359](https://app.plane.so/portolan/browse/SEXTANT-359/) | A bound-method handler is looked up by def name only, missing a subclass's class-level reassignment |
| OI-366 | [SEXTANT-360](https://app.plane.so/portolan/browse/SEXTANT-360/) | An unchanged container constant (methods=VERBS) cannot be read element by element without facts for subscript stores and the literal's kind |
| OI-367 | [SEXTANT-361](https://app.plane.so/portolan/browse/SEXTANT-361/) | The empty_path refusal checks every route on a router, where FastAPI checks those present at the include |
| OI-368 | [SEXTANT-362](https://app.plane.so/portolan/browse/SEXTANT-362/) | A mount or app.host behind a settings condition is taken as made; app.host's host is not read — **closed 2026-11-09** (first half: plan 2 task 10b, a registration under an undecided test is "not evaluated", `endpoint_existence`; second half: plan 2 final review, `app.host` is a mount with a host, `mount[].host_arg`, its rows carry a `host` entry and the call's tests, and are never linked by path) |
| OI-369 | [SEXTANT-363](https://app.plane.so/portolan/browse/SEXTANT-363/) | APIRouter.mount (Starlette Router.mount) is not declared as a mount |
| OI-370 | [SEXTANT-364](https://app.plane.so/portolan/browse/SEXTANT-364/) | Parameter shapes FastAPI refuses or accepts at start-up are not all mirrored |
| OI-371 | [SEXTANT-365](https://app.plane.so/portolan/browse/SEXTANT-365/) | request_body excludes match a type exactly, so a subclass of Request or Response is read as a body |
| OI-372 | [SEXTANT-366](https://app.plane.so/portolan/browse/SEXTANT-366/) | A body parameter of unknown kind is not counted, so embedding counts one body too few |
| OI-373 | [SEXTANT-367](https://app.plane.so/portolan/browse/SEXTANT-367/) | A conditional parameter default (two paths) gives two request readings |
| OI-374 | [SEXTANT-368](https://app.plane.so/portolan/browse/SEXTANT-368/) | A subclass of fastapi.params.Query (or Header, Cookie) is not a parameter marker |
| OI-375 | [SEXTANT-369](https://app.plane.so/portolan/browse/SEXTANT-369/) | A parameter typed `object` is read as a body; FastAPI calls it a scalar |
| OI-376 | [SEXTANT-370](https://app.plane.so/portolan/browse/SEXTANT-370/) | The scanner types pydantic's UUID4 (an Annotated alias) as object |
| OI-377 | [SEXTANT-371](https://app.plane.so/portolan/browse/SEXTANT-371/) | Recipe paths count toward PATH_CAP, so 10 polar sites lost an owner to non_enumerable |
| OI-378 | [SEXTANT-372](https://app.plane.so/portolan/browse/SEXTANT-372/) | A dependency's own body parameters are not read, so they give no request column |
| OI-379 | [SEXTANT-373](https://app.plane.so/portolan/browse/SEXTANT-373/) | A dataclass, library class or pydantic model used as a recipe has no __init__ body read: no parameters, no root |
| OI-380 | [SEXTANT-374](https://app.plane.so/portolan/browse/SEXTANT-374/) | A recipe that is a bound method or a staticmethod read through its class ends not_readable |
| OI-381 | [SEXTANT-375](https://app.plane.so/portolan/browse/SEXTANT-375/) | The named-function rule takes a @property getter as the function, and a def written twice as both bodies |
| OI-382 | [SEXTANT-376](https://app.plane.so/portolan/browse/SEXTANT-376/) | The marker reader loses the call at a list element (dependencies=[Depends(f)]) |
| OI-383 | [SEXTANT-377](https://app.plane.so/portolan/browse/SEXTANT-377/) | Recipe reading edge cases FastAPI does not run: sequential yields, last marker of any kind, a non-route function with a Depends default |
| OI-384 | [SEXTANT-378](https://app.plane.so/portolan/browse/SEXTANT-378/) | A cycle answer kept by values.Kept can reach the shared suffixes above it |
| OI-385 | [SEXTANT-379](https://app.plane.so/portolan/browse/SEXTANT-379/) | An index.objects entry can be worked out while parameter_markers is still being built |
| OI-386 | [SEXTANT-380](https://app.plane.so/portolan/browse/SEXTANT-380/) | Whole-binding reference mode leaves call_edges a round behind its bound_receivers |
| OI-387 | [SEXTANT-381](https://app.plane.so/portolan/browse/SEXTANT-381/) | Resolve speed levers left: shared paths keyed on the whole frame stack, and value_index built twice |
| OI-388 | [SEXTANT-382](https://app.plane.so/portolan/browse/SEXTANT-382/) | pydantic 1-style `class Config:` naming configuration is not read |
| OI-389 | [SEXTANT-383](https://app.plane.so/portolan/browse/SEXTANT-383/) | validate_by_alias=False and response_model_by_alias=False are not read |
| OI-390 | [SEXTANT-384](https://app.plane.so/portolan/browse/SEXTANT-384/) | Generic models in shapes: a nested type argument is lost, and a directly bound type variable has no nullability |
| OI-391 | [SEXTANT-385](https://app.plane.so/portolan/browse/SEXTANT-385/) | pydantic configuration merge differs from pydantic in two contrived forms (breadth-first generator, unset vs False) |
| OI-392 | [SEXTANT-386](https://app.plane.so/portolan/browse/SEXTANT-386/) | The known_types mirror test chooses entries by their by: suffix, so a duplicate type entry is not caught |
| OI-393 | [SEXTANT-387](https://app.plane.so/portolan/browse/SEXTANT-387/) | model_fields imports private names (parameter_markers._site, rooting._catalog_symbol) and duplicates mount_places.weaker; the mirror test imports the scanner module |
| OI-394 | [SEXTANT-388](https://app.plane.so/portolan/browse/SEXTANT-388/) | required differs from pydantic where a default is given twice (Annotated metadata and value) or by a constant holding `...` |
| OI-395 | [SEXTANT-389](https://app.plane.so/portolan/browse/SEXTANT-389/) | response_model=List[X] (typing.List, Dict) is unresolved |
| OI-396 | [SEXTANT-390](https://app.plane.so/portolan/browse/SEXTANT-390/) | 16 pydantic fields keep required NULL: Field arguments through *args (UpdatedAtField), a computed default |
| OI-397 | [SEXTANT-391](https://app.plane.so/portolan/browse/SEXTANT-391/) | FastAPI 0.115.12 names query-model parameters differently from 0.162.0, and the catalog states 0.162's rule |
| OI-398 | [SEXTANT-392](https://app.plane.so/portolan/browse/SEXTANT-392/) | A NULL wire_name renders as "None" in the shapes table |
| OI-399 | [SEXTANT-393](https://app.plane.so/portolan/browse/SEXTANT-393/) | Raised GC thresholds can leak when two analyses overlap on threads |
| OI-400 | [SEXTANT-394](https://app.plane.so/portolan/browse/SEXTANT-394/) | The statement-walk equivalence test does not cover a decided version test |
| OI-401 | [SEXTANT-395](https://app.plane.so/portolan/browse/SEXTANT-395/) | A subclass of a create_model(...) result is a closed shape missing the dynamic fields |
| OI-402 | [SEXTANT-396](https://app.plane.so/portolan/browse/SEXTANT-396/) | A pydantic dataclass given extra='allow' through config= stays closed |
| OI-403 | [SEXTANT-397](https://app.plane.so/portolan/browse/SEXTANT-397/) | A plain Field(exclude_if=...) field is not read as possibly absent on output |
| OI-404 | [SEXTANT-398](https://app.plane.so/portolan/browse/SEXTANT-398/) | dict_construction rewrites every class-body dict display, not only configuration |
| OI-405 | [SEXTANT-399](https://app.plane.so/portolan/browse/SEXTANT-399/) | A descriptor whose __get__ has no annotation and returns self is unknown |
| OI-406 | [SEXTANT-400](https://app.plane.so/portolan/browse/SEXTANT-400/) | A RootModel subclass that redeclares root is published closed with a field `root` |
| OI-407 | [SEXTANT-401](https://app.plane.so/portolan/browse/SEXTANT-401/) | UploadFile's header attributes appear as fields of a shape; on the wire it is a file part |
| OI-408 | [SEXTANT-402](https://app.plane.so/portolan/browse/SEXTANT-402/) | A library function body is not read, so a field default made by a library helper is partial with required NULL |
| OI-409 | [SEXTANT-403](https://app.plane.so/portolan/browse/SEXTANT-403/) | Library class-body call sites and symbols appear in the export index |
| OI-410 | [SEXTANT-404](https://app.plane.so/portolan/browse/SEXTANT-404/) | The system tier does not read endpoint_existence, so a link into a "not evaluated" Python route states no condition |
| OI-411 | [SEXTANT-405](https://app.plane.so/portolan/browse/SEXTANT-405/) | call_site.guards covers if, conditional expressions and early returns only (with the task 10b review's Minors 1-3: an early return inside `with`/`try`, `continue`, a value chosen by a conditional expression) |
| OI-412 | [SEXTANT-406](https://app.plane.so/portolan/browse/SEXTANT-406/) | A function called only through a variable has no callers, so its registrations run unconditionally |
| OI-413 | [SEXTANT-407](https://app.plane.so/portolan/browse/SEXTANT-407/) | A call cycle memoises a partial answer, which can invent an alternative or drop a test |
| OI-414 | [SEXTANT-408](https://app.plane.so/portolan/browse/SEXTANT-408/) | A test that chooses WHAT is registered (a loop's hasattr filter) marks the row "not evaluated" |
| OI-415 | [SEXTANT-409](https://app.plane.so/portolan/browse/SEXTANT-409/) | _simplest keeps the lexicographically first order of a guard set reached in two orders, not the outermost-first one |
| OI-416 | [SEXTANT-410](https://app.plane.so/portolan/browse/SEXTANT-410/) | An include_router of a router a library builds loses its routes with no trace |
| OI-417 | [SEXTANT-411](https://app.plane.so/portolan/browse/SEXTANT-411/) | Vert.x virtualHost metadata is attached to no row |
| OI-418 | SEXTANT-412 | The by-value form of values.object_of is untested at _chain_key and _linked_constructor, and object_of has no unit test of its own |
| OI-419 | SEXTANT-413 | values.object_of reads row["name"] where the readers it replaced read row.get("name"), so a construction row with no name raises instead of being skipped |
| OI-420 | SEXTANT-414 | _chain_key gives an absent receiver and an absent result the same None key, so a construction with neither matches a later call whose receiver is None |
| OI-421 | SEXTANT-415 | An httpx base set after construction (client.base_url = …) is not read: the stale base joins and the row is published resolved |
| OI-422 | SEXTANT-419 | The owner map for an unannotated instance field (R9) feeds single_call only: a fluent or combinator chain on such a field is still unowned |
| OI-423 | SEXTANT-416 | A protocol-relative address (//host/x) on an httpx client with a base is published as written, resolved, where httpx joins it onto the base's host |
| OI-424 | SEXTANT-417 | A relative address on a requests call resolves with a NULL peer; requests raises MissingSchema, so the row describes a call that does not run |
| OI-425 | SEXTANT-418 | The loader does not refuse join: append_to_base beside request_url or address_parts, which that join never reads |
| OI-426 | SEXTANT-420 | A body keyword written as the literal None (data=None) counts as a written body, so the row carries a body the call does not send |
| OI-427 | SEXTANT-421 | A body parameter typed bytes (or any type with no shape) has no descriptor, so the row states no body shape |
| OI-428 | SEXTANT-422 | A serialiser call's body (order.model_dump(by_alias=True)) names the shape of the receiver's WRITTEN type, so a receiver typed as a base class names the base's shape |
| OI-429 | SEXTANT-423 | The fluent engine does not refuse client_arg: receiver in a catalog that cannot use it |
| OI-430 | SEXTANT-424 | The single_call guard harness has no control for the outbound client catalogs, and test_python_outbound holds a stray non-docstring string |
| OI-431 | SEXTANT-425 | url_of_answer's ${…} branch ignores answer.inexact, so an inexact answer holding a placeholder is read as exact |
| OI-432 | SEXTANT-426 | Rows of Catalog.returns_arguments now have two shapes (an integer argument, or a mapping with an optional default), which a future reader of the table can mistake for one |
| OI-433 | SEXTANT-427 | The non-os branches of the scanner's library module-variable typing (variable_type) are untested |
| OI-434 | SEXTANT-428 | The string "environment_read" is defined in two modules |
| OI-435 | SEXTANT-429 | os.getenv("K") or "d" reads as a branch and is published partial with neither the key nor the default |
| OI-436 | SEXTANT-430 | The pydantic placeholder rule's model choice is alphabetical when a module's dependencies are empty or unrecorded, so a bare JVM module could be given the pydantic model |
| OI-437 | SEXTANT-431 | Catalogs are loaded twice per analyze (about 55 ms), once for the models and once for the engines |
| OI-438 | SEXTANT-432 | A named-.env fact file stays in the workspace and keeps matching after the code stops naming it |
| OI-439 | withdrawn | Withdrawn before filing, no Plane item: a .env file named by a settings class in an ignored path is never read, because the file names come from facts (`read_fact_tree`) and facts exist only for scanned files (`stages/named_config_files.py`); the scenario cannot occur |
| OI-440 | SEXTANT-433 | Lower-case keys in a .env file are not matched to a settings field (python-dotenv keeps their case; pydantic-settings folds it) |
| OI-441 | SEXTANT-434 | Two settings classes naming different env_file values layer into one default environment, so a key from one file answers for a field of the other class |
| OI-442 | SEXTANT-435 | A value given at construction time (Settings(rates_url=…), _env_file=…) is not seen, so the field still reads as the environment's key |
| OI-443 | SEXTANT-436 | env_file=None written as a literal is treated as a variable file name, so every key is external where the true answer is the class default |
| OI-444 | SEXTANT-437 | A module variable set from a call with a declared return type (settings = get_settings() under @lru_cache, mealie's get_app_settings) is untyped, so its field reads stay unresolved and its guards stay test — **closed 2026-11-18** (branch cov/python-outbound-gaps) |
| OI-445 | SEXTANT-438 | No scanner test pins a module variable reassigned to None or set from a function call, the shapes that must leave it untyped — **closed 2026-11-18** (branch cov/python-outbound-gaps) |
| OI-446 | SEXTANT-439 | The settings-rung text helper (_text) wraps a one-line call and its docstring was reflowed in the same change |
| OI-447 | SEXTANT-440 | A Python instance-field read takes no class-body default anywhere in the plain walk: 6 polar edges went from partial to unresolved when R23 removed the default |
| OI-448 | SEXTANT-441 | The evidence masking regex (_QUOTED_SETTING) misses ", its default is `X`", so a module's own rule text can re-show a masked value |
| OI-449 | SEXTANT-442 | registration_conditions.existence_rows carries a redundant `or settings is None` clause and a docstring longer than the module's others |
| OI-450 | SEXTANT-443 | settings_keys is recomputed for every guarded resolve instead of once per pass |
| OI-451 | SEXTANT-444 | The /slack/* entry-point rows of dispatch are published with no condition, though a deployment decides whether they are mounted |
| OI-452 | SEXTANT-445 | A pin built from a modified pyproject lock (dispatch) freezes library-absent rows as normal, so a drift in a dependency that is absent from the lock is not visible |
| OI-453 | SEXTANT-446 | The field_check uv path has no test for its online fallback, --python or routing, and a drift between pyproject and the lock is invisible to a frozen sync |
| OI-454 | SEXTANT-447 | aiohttp and urllib3 outbound calls are not read (the REST-out Python cell is partial) — **closed 2026-11-18** (branch cov/python-outbound-gaps) |
| OI-455 | SEXTANT-450 | A settings field's alias written inside Annotated[..., Field(alias="X")] is not read by the settings key rule (name_from reads only the class-body value call's keywords), so the .env file's X is missed and the default fills the per-environment answer |
| OI-456 | SEXTANT-448 | The named env file resolves against the module root, while pydantic-settings resolves it against the process working directory |
| OI-457 | SEXTANT-449 | Placeholder substitution expands ${...} inside single-quoted dotenv values, which python-dotenv does not |
| OI-458 | SEXTANT-451 | settings_form has no loader validation: a misspelled key raises KeyError at resolve time instead of a CatalogError naming the file |
| OI-459 | SEXTANT-452 | a module variable from a def wrapped by a THIRD-PARTY call-through decorator (tenacity.retry) stays untyped: the scanner's call-through set is stdlib-only because extraction must not depend on catalog content |
| OI-460 | SEXTANT-453 | a typed-return `async def` factory, decorated with `@lru_cache` or not, types its call as the annotation though the call gives a coroutine: `settings = get_s()` from an undecorated `async def get_s() -> Service` is typed too (the imports.py call-through set accepts AsyncFunctionDef). A module-level call without `await` cannot run, so this is logged, not code-fixed |
| OI-461 | SEXTANT-454 | a `@lru_cache` def CALLED in its own defining file stays untyped: calls.py:1366 treats the decorated name as a value and never reads its declared return |
| OI-462 | SEXTANT-455 | a star import inside `if` or `try` is not followed (top-level stars only; shortcut comment in star_bases) |
| OI-463 | SEXTANT-456 | a star whose source is a library is skipped, so an earlier in-module star can supply a name Python would take from the library (project.py star precedence) |
| OI-464 | SEXTANT-457 | `__all__ +=` and `__all__.extend(...)` are ignored by the star filter (under-resolution) |
| OI-465 | SEXTANT-458 | aiohttp rows with `./` or `../` segments publish the unnormalized spelling (`/api/../x`) where aiohttp sends the normalized one: same target by RFC 3986, and Ktor measured keeping them (CP-54 rows 135-136), so the shared join stays as written |
| OI-466 | SEXTANT-459 | a `//host/x` address on a based aiohttp session is published as written though aiohttp itself fails the request (engine host-first, OI-423 family) |
| OI-467 | SEXTANT-460 | a base URL carrying a query: aiohttp drops the query where replace_last_segment appends it (degenerate shape, unexpressed, the catalog comment states it) |
| OI-468 | SEXTANT-461 | an aiohttp call writing `data=` and `json=` together publishes the `data=` body though aiohttp raises ValueError: `body_arg` has no word for "rejected together"; a strict xfail pins it |
| OI-469 | SEXTANT-462 | a urllib3 call writing `body=` and `json=` together publishes the `body=` body though urllib3 raises TypeError: same gap; a strict xfail pins it |
| OI-470 | SEXTANT-463 | a relative address on urllib3.request / PoolManager.request publishes resolved-with-no-peer though urllib3 raises LocationValueError (requests.yml behaves the same today) |
| OI-471 | SEXTANT-464 | urllib3 `fields=` is not read: it is the URL query on GET/HEAD/DELETE/OPTIONS and a multipart body otherwise, which one `request` methods row cannot express |
| OI-472 | SEXTANT-465 | `pool.request('GET', '/stock')` on an `HTTPConnectionPool(host, port)` or `connection_from_url(...)` result matches the urllib3 owner (`RequestMethods`), so the row carries the true verb, path and body at status `resolved` with NO peer, though the pool knows its host. The base is host and port constructor arguments; `fill_authority` is accepted only for an options-object ladder (`client_base_key.py` rung check) and `base_arg` names one URL argument, so the catalog cannot express it; no corpus uses it |
| OI-475 | SEXTANT-468 | status `resolved` with no peer for a relative address on a constructed urllib3 pool (OI-472) and on `urllib3.request` / `PoolManager.request` (OI-470): the status should be below `resolved` while no peer is known |
| OI-476 | SEXTANT-469 | `from .b import X` written BEFORE `from .a import *`, where module a also exports X: Python binds a.X (the later statement wins) but the scanner takes b.X, since an explicit binding is checked before stars whatever the statement order (rare shape) |
| OI-473 | SEXTANT-466 | `PoolManager.urlopen`, `request_encode_url` and `request_encode_body` are real call surfaces the catalog does not read (probe rows 37-38) |
| OI-474 | SEXTANT-467 | no test pins the general unresolved REASON code on aiohttp/urllib3 rows (tests assert status and peer only) |
| OI-478 | SEXTANT-471 | a Flask REST-in plan: `flask.yml` reads routes, blueprints and request reads, pinned on the fixture, redash and CTFd · **CLOSED 2026-11-19** (OI-208 plan 5) |
| OI-479 | SEXTANT-472 | Flask `MethodView` / `as_view` class handlers are not read |
| OI-480 | SEXTANT-473 | Flask-RESTful resources are not read: redash's API surface, 71 of 100 `url_map` rules · **PARTLY DONE 2026-11-29**: `flask-restful.yml` reads a resource class registered with a written url; redash's `add_org_resource` builds the url in a comprehension (ruled not supported 2026-11-23), so its 118 pairs are 4 rows with no path, each naming one class of many |
| OI-481 | SEXTANT-474 | Flask-RESTX namespaces are not read: CTFd's API surface, 92 of 174 `url_map` rules · **CLOSED 2026-11-29**: `flask-restx.yml`; CTFd's 154 Flask-RESTX method pairs all agree with `url_map` on method, path and handler class |
| OI-482 | SEXTANT-475 | `subdomain=` on routes and blueprints is not read |
| OI-483 | SEXTANT-476 | `strict_slashes` / `merge_slashes` are a stated boundary: the rule's trailing-slash redirect is not modelled |
| OI-484 | SEXTANT-477 | request body reads (`request.json`, `get_json`, `form`) are not read: the overlay case |
| OI-485 | SEXTANT-478 | a route whose `def` sits under a conditional wrapper decorator publishes no handler (CTFd 74 of 95 rows, redash 16 of 37) |
| OI-486 | SEXTANT-479 | prefix edge spellings: an explicit `url_prefix=None` and a positional `url_prefix` are not read |
| OI-487 | SEXTANT-480 | `add_url_rule` on an untyped parameter is not read: CTFd's plugin assets, 3 of 98 pairs |
| OI-488 | SEXTANT-481 | a prefixless blueprint's slash-less rule publishes a resolved row for code Flask refuses: the `fluent.py` suppression carries "" not None |
| OI-489 | SEXTANT-482 | `register_blueprint(bp, **opts)` keeps the blueprint's own prefix behind the hole: `at.prefix is not None` does not count an unpacked `**` |
| OI-490 | SEXTANT-483 | a nested child under `url_prefix=''` with an empty rule: `/p` against Flask's `/p/` |
| OI-491 | SEXTANT-484 | the value walk explodes on strongly-connected regions (hass `components/template` ran over 65 minutes): provisional keeping, `WALK_BUDGET` and `DEPTH_CAP` · **FIXED, pending merge** |
| OI-492 | SEXTANT-485 | cold-run memory peaks at the Python/DuckDB border: bulk writes now cross in chunks; the peak that remains is the library-AST parse-once cache (OI-493) · **FIXED, merged in #174** |
| OI-493 | SEXTANT-486 | a resource-cap flag · **BUILT, merged in #174** (`--memory-limit`, 2048 MiB where no number is given, covers the whole run: [DR-7](ARCHITECTURE.md), measured in [performance.md](performance.md). A repository that needs more finishes and warns: Home Assistant 3702 MiB, py-polar 2403) |
| OI-494 | SEXTANT-487 | cycle-region summary answers: one answer per region would amend ruling M-1 / §1c (answers are per path) · design decision pending (open) |
| OI-495 | SEXTANT-488 | a marker walk drops a budget cut silently (`parameter_markers.py`) · logged, revisit before FastAPI/marker work (open) |
| OI-497 | SEXTANT-490 | an untyped value handed to a call before its use answers `escapes`, though an immutable value (a string) cannot be changed by the call — reproduced on main 2026-11-22, cause found: the window rule, not the second route (open, a yield rule to rule on) |
| OI-498 | SEXTANT-491 | the fluent reader tuple cannot carry the inexact flag, so an inexact template publishes resolved on the fluent path (fixed on `fix/inexact-template-fluent`) |
| OI-499 | SEXTANT-492 | the fluent concat arm carries one address, so a second path's address is dropped or the first one is lost (fixed on `fix/route-text-read-per-path`: one row per value) |
| OI-501 | SEXTANT-494 | fan-out alias chain (low) |
| OI-502 | [SEXTANT-495](https://app.plane.so/portolan/browse/SEXTANT-495/) | a registration in a loop or a comprehension is not read, and no question names its line (plan 2026-11-23-python-django-redesign, medium) (the question is fixed on `fix/django-open-issues`, ruled 2026-11-25 R4: the row files `not_read`, column `path`, reason `non_enumerable`, naming the registering method and its call; the facts hold no source line of a call, so the call is named by its ordinal; `tests/application/test_django_routes.py::test_a_registration_in_a_loop_whose_path_is_not_read_files_a_question`, `::test_two_loops_of_one_wire_identity_share_one_question`. The registration itself stays not read, as ruled 2026-11-23) |
| OI-503 | [SEXTANT-496](https://app.plane.so/portolan/browse/SEXTANT-496/) | the keywords of a `**kwargs` parameter are not read (zulip `rest_path`) (plan 2026-11-23-python-django-redesign, medium) |
| OI-504 | [SEXTANT-497](https://app.plane.so/portolan/browse/SEXTANT-497/) | a lookup by key in a dict is not read (zulip `rest_dispatch`) (plan 2026-11-23-python-django-redesign, medium) |
| OI-505 | [SEXTANT-498](https://app.plane.so/portolan/browse/SEXTANT-498/) | `as_view(http_method_names=...)` and an overridden `as_view` are not read (plan 2026-11-23-python-django-redesign, low) (helper case fixed on `fix/django-open-issues`: a `returns_receiver` call the value walk passes is on the path (`Path.passed`), so an `as_view(http_method_names=...)` made in a helper leaves the rows `partial`; `tests/application/test_django_class_views.py::test_an_http_method_names_initkwarg_in_a_helper_leaves_the_verbs_partial`. The keyword's value is still not read (a stated boundary); an overridden `as_view` stays open with OI-523) |
| OI-506 | [SEXTANT-499](https://app.plane.so/portolan/browse/SEXTANT-499/) | Django's first-match order for two patterns with one path is not modelled (plan 2026-11-23-python-django-redesign, low) (ruled 2026-11-25, R8: Django takes the rule Vert.x has, under two conditions. NOT BUILT, stopped on the first condition, 2026-11-25. `passes_on` with an empty list is refused at load (`pass_through.py::pass_through_of`: "a non-empty list"), and where it is let through the rule it switches on orders routes "within one method by their root calls' order" (`fluent.py::_tried_before`, D02 `matches.passes_on`). Django tries patterns in LIST order, which is not call order: `extra = [path('login/', b)]`, then `urlpatterns = [path('login/', a)] + extra` calls `b`'s `path` first and serves `a`. The rule would drop the row Django serves and keep the other `resolved`. A route's order as its position in the list the root reaches is a new order, and it needs a catalog word that says so; the user's decision) |
| OI-507 | [SEXTANT-500](https://app.plane.so/portolan/browse/SEXTANT-500/) | Django admin routes are not read (plan 2026-11-23-python-django-redesign, medium); model routes DONE 2026-11-30 (`django-admin.yml`), the remainder is OI-587 |
| OI-508 | [SEXTANT-501](https://app.plane.so/portolan/browse/SEXTANT-501/) | a route list added under a test is published behind the `<prefix>` hole, without its condition (plan 2026-11-23-python-django-redesign, medium). **Fixed** (ruling R1 of 2026-11-25, fact schema 23): the write carries its tests (`field_write.guards`) and the routes are at their address, "not evaluated"; `tests/application/test_django_includes.py::test_a_list_added_under_a_test_gives_its_routes_the_condition` |
| OI-509 | [SEXTANT-502](https://app.plane.so/portolan/browse/SEXTANT-502/) | a root setting written twice, or under a test, gives two roots with no condition (plan 2026-11-23-python-django-redesign, high). **Fixed for a root written under a test** (ruling R1 of 2026-11-25): its routes carry the test, "not evaluated"; `tests/application/test_django_includes.py::test_a_root_setting_written_under_a_test_gives_its_routes_the_condition`. Two roots each written under no test stay two roots with no condition (two projects in one repository) |
| OI-510 | [SEXTANT-503](https://app.plane.so/portolan/browse/SEXTANT-503/) | a held list handed to module code that changes it is read as written (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: the list stays read when handed on; where the body it is handed to is read and makes a changing call on the parameter it fills, there or in a body it hands that parameter on to, it is `escapes`; `tests/application/test_fastapi_routes.py::test_a_verb_list_held_in_a_module_name_is_read`) |
| OI-511 | [SEXTANT-504](https://app.plane.so/portolan/browse/SEXTANT-504/) | a JVM static array changed by an element store is read as known (plan 2026-11-23-python-django-redesign, low) |
| OI-512 | [SEXTANT-505](https://app.plane.so/portolan/browse/SEXTANT-505/) | a read-only list method written as a call makes a held list `escapes` (plan 2026-11-23-python-django-redesign, low) |
| OI-513 | [SEXTANT-506](https://app.plane.so/portolan/browse/SEXTANT-506/) | `x[f()] += v` writes the call `f()` twice (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: the target's object and index are read once, and the store takes the values the read took; `tests/ingress/extract/python/test_calls.py::test_an_augmented_element_store_reads_its_object_and_index_once`) |
| OI-514 | [SEXTANT-507](https://app.plane.so/portolan/browse/SEXTANT-507/) | a value stored by `d[k] = obj` counts as handed on (plan 2026-11-23-python-django-redesign, low) |
| OI-515 | [SEXTANT-508](https://app.plane.so/portolan/browse/SEXTANT-508/) | some changes to a held list record no change (plan 2026-11-23-python-django-redesign, low) (partly fixed on `fix/django-open-issues`: an element inside a tuple target is stored at module level as in a function, and `del (x[0], y)` deletes it; `tests/ingress/extract/python/test_calls.py::test_an_element_inside_a_tuple_target_is_stored_or_deleted`. Still open: a store two levels down, `x[0][1] = v`, and a call on a field a base class declares) |
| OI-516 | [SEXTANT-509](https://app.plane.so/portolan/browse/SEXTANT-509/) | a list changed through a second name stays known by its first name (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a field written as another name's list is that list, so a change through it makes the first name not known too; `tests/application/test_values.py::test_a_list_changed_through_a_second_name_is_not_known_by_its_first`) |
| OI-517 | [SEXTANT-510](https://app.plane.so/portolan/browse/SEXTANT-510/) | an alias write adds its members to the PATH_CAP exemption (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: through an alias only the answers that chose an element of a list are exempt; `tests/application/test_values.py::test_the_alternatives_a_second_name_reads_count_against_the_path_cap`) |
| OI-518 | [SEXTANT-511](https://app.plane.so/portolan/browse/SEXTANT-511/) | the scanner's list-name table does not follow `global X` or a function body's order (plan 2026-11-23-python-django-redesign, low) |
| OI-519 | [SEXTANT-512](https://app.plane.so/portolan/browse/SEXTANT-512/) | `{{` and `}}` in a template become plain braces (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a template whose text holds `{}` beside a value is unread, since its holes are `{}`; other braces are kept; `tests/ingress/extract/python/test_calls.py::test_a_template_whose_text_holds_braces_that_are_no_hole`) |
| OI-520 | [SEXTANT-513](https://app.plane.so/portolan/browse/SEXTANT-513/) | `list(S)` of a string name is written as a copy of a list (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: an unpacked element that reaches a value through no list or tuple element is `not_readable`, its characters named by no fact; `tests/application/test_fastapi_routes.py::test_a_verb_list_held_in_a_module_name_is_read`) |
| OI-521 | [SEXTANT-514](https://app.plane.so/portolan/browse/SEXTANT-514/) | a library override of a stated method does not stop the ancestor match (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a type whose header lists the method stops the match as a read body does; `tests/application/test_django_class_views.py::test_a_library_override_of_a_stated_method_stops_the_ancestor_match`) |
| OI-522 | [SEXTANT-515](https://app.plane.so/portolan/browse/SEXTANT-515/) | an unbound call through a subclass answers the class object (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: through a class to a stated method that takes `self`, the receiver is the first argument; `tests/application/test_python_outbound.py::test_an_unbound_call_through_a_client_subclass_is_its_first_argument`) |
| OI-523 | [SEXTANT-516](https://app.plane.so/portolan/browse/SEXTANT-516/) | `as_view` on an instance, through `super()` or through `cls` is not read (plan 2026-11-23-python-django-redesign, low) |
| OI-524 | [SEXTANT-517](https://app.plane.so/portolan/browse/SEXTANT-517/) | the value-model match on ancestors is for Python modules only (plan 2026-11-23-python-django-redesign, low) |
| OI-525 | [SEXTANT-518](https://app.plane.so/portolan/browse/SEXTANT-518/) | a client subclass of httpx: `base_url` and the peer are not read (plan 2026-11-23-python-django-redesign, low) (base half fixed on `fix/django-open-issues`: a construction through a module class that inherits a ladder rung's method is that rung's (`Dispatch.heirs`, as `single_call` reads the calls); `tests/application/test_python_outbound.py::test_a_client_subclass_joins_the_base_its_construction_was_handed`. Still open: `with Api(...) as c: c.get(...)` gives no row, since the call on `c` names no owner and its receiver binding ends `not_readable`) |
| OI-526 | [SEXTANT-519](https://app.plane.so/portolan/browse/SEXTANT-519/) | `include(x)` of a tuple held in a name reads the string as a member (plan 2026-11-23-python-django-redesign, low) (not true any more on `fix/django-open-issues`: `include`'s `element: 0` is applied to the held tuple too, so the app name is no member, also where it is a module's dotted name; `tests/application/test_django_includes.py::test_include_a_list_and_app_name_tuple_held_in_a_name`) |
| OI-527 | [SEXTANT-520](https://app.plane.so/portolan/browse/SEXTANT-520/) | two holes with the same `<prefix>` text merge (plan 2026-11-23-python-django-redesign, low) (not true any more on `fix/django-open-issues`: the rows merge, but the row's `mount_prefix` question keeps one candidate per mount; `tests/application/test_django_includes.py::test_two_holes_with_one_text_keep_both_mounts_in_the_question`) |
| OI-528 | [SEXTANT-521](https://app.plane.so/portolan/browse/SEXTANT-521/) | the scanner writes a cumulative list per write (plan 2026-11-23-python-django-redesign, low) |
| OI-529 | [SEXTANT-522](https://app.plane.so/portolan/browse/SEXTANT-522/) | `urlpatterns = [a]` then `urlpatterns = [b]` publishes `a` (plan 2026-11-23-python-django-redesign, low) |
| OI-530 | [SEXTANT-523](https://app.plane.so/portolan/browse/SEXTANT-523/) | a module that includes itself recurses (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: it raised `RecursionError` out of the resolve; the mount tree read now does not enter a module, mount or call already open on its own path (the walk's `cycle`), so the module's own rows are published and none through the mount of itself; `tests/application/test_django_includes.py::test_a_module_that_includes_itself_is_read_once`) |
| OI-531 | [SEXTANT-524](https://app.plane.so/portolan/browse/SEXTANT-524/) | `include(module_object)` of a module not in the scan is a route at `partial` (plan 2026-11-23-python-django-redesign, low) |
| OI-532 | [SEXTANT-525](https://app.plane.so/portolan/browse/SEXTANT-525/) | a decorator usable bare or with arguments gives `narrowed` rows naming the view and the wrapper (plan 2026-11-23-python-django-redesign, medium) (investigated 2026-11-24, not fixed: the two `return`s are two paths, as every callee's returns are, and the bare `return actual_decorator` is the lambda itself, which captures nothing; no existing rule drops it. Dropping it needs a new truth rule, "a tested parameter the call fills holds", plus a guard on a `return`, which no fact carries: user decision) (FIXED 2026-11-25, ruling R5: the test record is written on a `return` (`method_return.guards`, fact schema 24) and a test on a value the code fixes is decided on the path (R2); `@d` and `@d(x=2)` give the view alone: `tests/application/test_django_verbs.py::test_a_decorator_usable_bare_or_with_arguments_names_the_view`) |
| OI-533 | [SEXTANT-526](https://app.plane.so/portolan/browse/SEXTANT-526/) | a wrapper that calls `helper(view_func)(request)` is not looked through (plan 2026-11-23-python-django-redesign, medium) (fixed on `fix/django-open-issues`: what a call on the captured function gives is what runs, and a function made and returned is captured where it is made; zulip's 13 `require_server_admin` rows now name no wrapper, but stay `partial` with no handler, because `add_logging_data` is entered twice on their path, OI-537, and `@zulip_login_required` sits on top, OI-532) |
| OI-534 | [SEXTANT-527](https://app.plane.so/portolan/browse/SEXTANT-527/) | a wrapper's own calls are not in the call graph (plan 2026-11-23-python-django-redesign, medium) (fixed on `fix/django-open-issues`: each module wrapper the handler's paths ran through is a `roots` row at the route's address, as a recipe is; wrapper roots: healthchecks 5, bookwyrm 1, weblate 10, zulip 14; resolve time unchanged; `tests/application/test_django_verbs.py::test_a_module_wrapper_the_view_runs_through_is_a_root_at_the_address`) |
| OI-535 | [SEXTANT-528](https://app.plane.so/portolan/browse/SEXTANT-528/) | a function defined in a loop captures the iteration's value (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a name a loop the `def` is in writes (its target or its body) is captured `unresolved`, as a name written again after the `def` is; `tests/ingress/extract/python/test_calls.py::test_a_name_a_loop_writes_is_captured_unread_by_a_def_in_the_loop`) |
| OI-536 | [SEXTANT-529](https://app.plane.so/portolan/browse/SEXTANT-529/) | a capture of a deeper function's own name is recorded (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a nested function's reads of the names it holds itself are left out of the captures of the functions around it (`_reads_within`); `tests/ingress/extract/python/test_calls.py::test_a_name_a_deeper_function_holds_itself_is_no_capture_of_the_middle`) |
| OI-537 | [SEXTANT-530](https://app.plane.so/portolan/browse/SEXTANT-530/) | one helper entered twice on one path names no handler (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a position is a cycle only when entered again under the same innermost call (`_Walk._guarded`), and a path that entered one helper on two calls is held (`_entered` keeps the first crossing); healthchecks +5 resolved rows; zulip's 13 `require_server_admin` rows name their view, beside OI-532's wrapper row, `partial`; resolve time zulip 19.9 s → 18.8 s, weblate 20.2 s → 20.4 s; `tests/application/test_values.py::test_one_wrapper_entered_twice_on_one_path_stands_for_the_view`, `::test_a_recursive_wrapper_is_a_cycle`) (review 2026-11-25, Critical, fixed on `fix/django-open-issues`: a narrowing list (`require_http_methods(ms)` in a project factory `only(ms)`) was read with no path, so every caller's list narrowed every view, `resolved` (on `main` too); and with one helper held per path, `@only(['GET']) @only(['POST'])` read the first list alone. The list is now read on the handler's path, and where that path entered the list's helper on two calls no method is read, `unresolved`; `tests/application/test_django_verbs.py::test_one_project_decorator_factory_on_two_views_narrows_each_by_its_own_list`, `::test_one_project_decorator_factory_applied_twice_reads_no_method`) (ruled 2026-11-25, R6, built: the guard moved from the verb reader (`fluent._walked_verbs`) into the walk, `resolve_positions_on_paths`, so every reader of a value within such a path (mount prefixes, schedules, client bases) answers `not_readable` where its read crosses out of the helper entered twice; the dead `dropped` branch of `receiver_binding` is removed; `tests/application/test_values.py::test_a_value_read_through_a_helper_the_path_entered_on_two_calls_is_not_read`) |
| OI-538 | [SEXTANT-531](https://app.plane.so/portolan/browse/SEXTANT-531/) | some reads of the request method are missed, so an any-method row stays `resolved` (plan 2026-11-23-python-django-redesign, high) |
| OI-539 | [SEXTANT-532](https://app.plane.so/portolan/browse/SEXTANT-532/) | a view object names no handler (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: the handler is the class's `__call__`, found in its lookup order; `tests/application/test_django_class_views.py::test_a_view_object_names_its_class_call_method`) |
| OI-540 | [SEXTANT-533](https://app.plane.so/portolan/browse/SEXTANT-533/) | a doubted any-method row gets no question (plan 2026-11-23-python-django-redesign, medium) (fixed on `fix/django-open-issues`, ruled 2026-11-25 R4: the new question kind `not_read`, the 18th, one per wire identity, each candidate the column `method`, the reason and the code: `not_readable` at the call that reads the method or hands the request to another handler, or at the registration where the row names no handler; `external` at a library handler whose body was not read; `tests/application/test_django_verbs.py::test_a_view_that_reads_request_method_files_a_not_read_question`, `::test_a_helper_that_reads_the_method_is_the_code_the_question_names`, `tests/application/test_django_class_views.py::test_an_unread_library_dispatch_files_a_not_read_question`) |
| OI-541 | [SEXTANT-534](https://app.plane.so/portolan/browse/SEXTANT-534/) | a class below an unread base names no handler (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: past the type not read, the one stated type among the ancestors read gives the call's value, `inexact`; the class's rows are the verb methods of the read types in their own order past that type (`Dispatch.order_past_unread`), `partial`; with no verb method, one any-method row naming no handler, `partial`; `tests/application/test_django_class_views.py::test_a_class_whose_base_is_not_read_is_partial`, `::test_a_verb_of_a_library_base_past_a_base_not_read_is_partial`, `::test_no_member_found_past_a_base_not_read_names_no_method`) |
| OI-542 | [SEXTANT-535](https://app.plane.so/portolan/browse/SEXTANT-535/) | a library attribute read in an `if` test is written twice (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a test read again for its guard (`_fields`) writes no call of its own; `tests/ingress/extract/python/test_libraries.py::test_a_library_attribute_read_in_an_if_test_is_written_once`) |
| OI-543 | [SEXTANT-536](https://app.plane.so/portolan/browse/SEXTANT-536/) | a library body's outbound call is dropped with the library's rows (plan 2026-11-23-python-django-redesign, low) (ruled 2026-11-25, R9: the borrowed-rows rule stays; with the library named in `extract_libraries` the row is published, OI-560) |
| OI-544 | [SEXTANT-537](https://app.plane.so/portolan/browse/SEXTANT-537/) | DRF `APIView` rows under `path()` name no handler (plan 2026-11-23-python-django-redesign, low) · **CLOSED 2026-11-30**: `APIView` is in `django.yml`'s `supertype` and `as_view` is stated; the rows name the method functions |
| OI-545 | [SEXTANT-538](https://app.plane.so/portolan/browse/SEXTANT-538/) | a nested library class's bodies are not read (plan 2026-11-23-python-django-redesign, low) (fixed on `fix/django-open-issues`: a nested class a lookup order holds keeps its functions' bodies, the class around it its header alone; `tests/ingress/extract/python/test_libraries.py::test_a_nested_library_class_in_a_lookup_order_has_its_method_bodies_read`) |
| OI-546 | [SEXTANT-539](https://app.plane.so/portolan/browse/SEXTANT-539/) | `APIRouter(...)` in a project that subclasses the router gives `narrowed` call edges (plan 2026-11-23-python-django-redesign, low) |
| OI-547 | [SEXTANT-540](https://app.plane.so/portolan/browse/SEXTANT-540/) | reading library bodies grows the export and the traces; their cost is not measured (plan 2026-11-23-python-django-redesign, low) (measured 2026-11-25 on `fix/django-open-issues`, without → with library class bodies: bookwyrm facts 32,937 → 38,203, scan 4.1 → 4.5 s, resolve 3.1 → 3.9 s, export 9.4 → 10.6 MB, call edges 17,948 → 21,441, reachability rows 4,761 → 5,203; weblate facts 164,737 → 184,853, scan 17.8 → 19.4 s, resolve 17.1 → 20.5 s, export 39.4 → 44.7 MB, call edges 99,985 → 113,331, reachability rows 33,896 → 36,680; no defect found, open for a ruling on the cost) |
| OI-548 | [SEXTANT-541](https://app.plane.so/portolan/browse/SEXTANT-541/) | a mount whose router argument is not read is published as a route with no handler (plan 2026-11-23-python-django-redesign, low) |
| OI-549 | [SEXTANT-542](https://app.plane.so/portolan/browse/SEXTANT-542/) | zulip's six `re_path` routes to `SCIMView.as_view(implemented=False)` publish no row (plan 2026-11-23-python-django-redesign, medium) (fixed on `fix/django-open-issues`: a library class of no verb method whose `dispatch` was not read is that `dispatch`'s any-method row, `partial`) |
| OI-550 | [SEXTANT-543](https://app.plane.so/portolan/browse/SEXTANT-543/) | zulip's language-prefixed (`en-us/`) route copies have no row (plan 2026-11-23-python-django-redesign, medium) (fixed on `fix/django-open-issues`, ruled 2026-11-24 option A: a call into code that is not read that takes a route list and whose result is read as one is a mount whose prefix is not read; its lists are behind `<prefix>` at `partial` with `mount_prefix` naming the call; `tests/application/test_django_includes.py::test_a_library_call_that_takes_the_list_is_a_mount_whose_prefix_is_not_read`. A call already open on the read's path is not entered again, so `urlpatterns = format_suffix_patterns(urlpatterns)` keeps `/a/` `resolved` beside one `/<prefix>a/` (`::test_a_call_already_open_on_the_read_is_not_entered_again`). Limit: of several unread members of one list, only the first one's call is followed: in `[path('h/', v)] + i18n_patterns(*x) + other(y)`, `y`'s rows are behind the plain hole and their question names the `path()`, not `other`; the walk keeps one trailing unread answer per list, and one per call would give the other readers repeated answers) |
| OI-551 | [SEXTANT-544](https://app.plane.so/portolan/browse/SEXTANT-544/) | an attribute read on an untyped parameter makes a string value a hole (plan 2026-11-23-python-django-redesign, low) |
| OI-552 | [SEXTANT-545](https://app.plane.so/portolan/browse/SEXTANT-545/) | Java/Kotlin: a test in code around a registration or a write is not recorded, so `if (config.dev) router.get("/x")` (Vert.x, Javalin, Ktor) gives a row with no condition; the JVM scanner writes no `guards` (`facts.py:614-619`) and must name the test from compiled code. Follow-up of the 2026-11-25 ruling that Python records the test on a field write (OI-508, OI-509). Not counted on real projects yet (medium) |
| OI-554 | [SEXTANT-547](https://app.plane.so/portolan/browse/SEXTANT-547/) | Python environments, ruled 2026-11-25 "A for now": an environment is each settings module the repository ships that holds the root setting (`root_setting`), named by the module. Known limits: (1) a template module is an environment (weblate `settings_example.py`, zulip `prod_settings_template.py`); (2) a module that only an entry point names and the repository does not ship is no environment (weblate `weblate.settings`), and which module a process selects (`DJANGO_SETTINGS_MODULE` in `manage.py`, Docker, CI) is not read; (3) a split made by a test inside one settings chain stays one environment (zulip `PRODUCTION`, from `/etc/zulip/zulip.conf`); (4) Django only: Flask config classes and settings with no root setting give `default` (medium) (BUILT 2026-11-25, limits (1) to (4) unchanged: `resolve/passes/settings_modules.py`, `tests/application/test_django_settings.py`; measured environments: healthchecks 1, bookwyrm 2, weblate 3, zulip 2, see OI-568) |
| OI-555 | [SEXTANT-548](https://app.plane.so/portolan/browse/SEXTANT-548/) | Python environments: a project's own list that selects the env file is not read (polar `Environment` enum of 5, `server/polar/config.py:47-81`, picks `.env` / `.env.testing`); 1 project in 12 (low) |
| OI-556 | [SEXTANT-549](https://app.plane.so/portolan/browse/SEXTANT-549/) | a test of the form `x in LIST` on a settings list is not decided (9 of the 11 settings tests that decide routes: weblate 6, zulip 3 through a derived flag); the narrow forms ruled 2026-11-25 are a bare name, `not x`, `x is None`; awaits the user's word (medium) |
| OI-557 | [SEXTANT-550](https://app.plane.so/portolan/browse/SEXTANT-550/) | a decorator of the two-use form (`def d(function=None, ...)`: `if function: return actual(function)`; `return actual`) used WITH arguments names no handler. A project copy gives one row, handler NULL, `partial` (measured 2026-11-25); the library copies (`login_required(login_url=...)`, `staff_member_required(...)`) write no argument 0, so their value-model entry `result_calls: arg0` states nothing and the walk ends (`value-models/django.yml:11-13`). 0 uses with arguments in healthchecks, bookwyrm, weblate, zulip, netbox, saleor. The project copy is in the OI-532 build (ruled 2026-11-25, option A); the library copy is ruled A1 (2026-11-25): the model entry states the two uses (argument 0 written: `result_calls`; not written: `result_returns`) (low) (FIXED 2026-11-25, ruling R5/A1: project copy with OI-532; library copy by the two-use value-model entry, `result_calls: arg0, result_returns: arg0`, measured in `scripts/probes/django_rules.md`: `tests/application/test_django_verbs.py::test_a_stated_decorator_called_without_the_view_hands_the_view_on`) |
| OI-558 | [SEXTANT-551](https://app.plane.so/portolan/browse/SEXTANT-551/) | the path of the value walk records only the first call into a helper it enters on two calls (`_entered`, OI-537, ruled 2026-11-25 option A): a value read inside such a helper is not read (`unresolved`), where the exact answer needs each entry with its own call (`@only(['GET']) @only(['POST'])` serves no method). The M-1 sentence "the path records every crossing" is rewritten with this bound (`values.py` module text, R6). The guard is the walk's (`resolve_positions_on_paths`); the readers that join a producer's path to another (`Path.joined`: `producing_calls`, `mounts.of_route`, `client_base`) drop a path that chose another call, as before. 0 real cases in the four Django projects (low) |
| OI-559 | [SEXTANT-552](https://app.plane.so/portolan/browse/SEXTANT-552/) | a held list handed to a module helper that changes it answers `escapes` (OI-510, ruled 2026-11-25 option A), where the helper's `append`/`extend` of known values could be read as a builder's helper calls are (TV:5522); a call on the parameter that only reads (`v.count(x)`) is `escapes` too. Same check owed for a Java field array handed to a helper that writes an element. A reviewer's case: 0 real rows in the four Django projects (low) |
| OI-560 | [SEXTANT-553](https://app.plane.so/portolan/browse/SEXTANT-553/) | Python: an outbound call in a library the module opts into (`extract_libraries`) gives no endpoint row, where an opted-in JVM library's rows are published (`drop_borrowed_endpoints.sql`: "Consent is the difference"). Measured 2026-11-25 on zulip with `extract_libraries: [social-auth-core]`: 362 library documents scanned, the `requests.request(method, url, ...)` call site of `social_core/backends/base#BaseAuth#request` is in the facts and its callers are in `call_edges`, and outbound rows stay 25 (inbound 670), none with a `social_core` caller. Cause not found yet (OI-543 is the same call without the opt-in) (medium) (fixed on `fix/django-open-issues`, ruled 2026-11-25 R9. Cause: where a module class extends a library class, the header document holds that class's bodies (fact schema 22), and the opted-in library's own document holds them again; the row was derived from the header document's call site and deleted by the second statement of `drop_borrowed_endpoints.sql`, which keyed on every symbol of the header document. A symbol a document that is not the header document holds too is now not borrowed, there and in `header_symbols`. zulip with `social-auth-core` opted in: outbound 25 → 26, the row of `BaseAuth#request` (`requests`, `unresolved`: method and url are its parameters); inbound 628 unchanged. `tests/application/test_python_outbound.py::test_an_opted_in_librarys_outbound_call_is_published`. What stays open is OI-567) |
| OI-561 | [SEXTANT-554](https://app.plane.so/portolan/browse/SEXTANT-554/) | limits of the test record on a write (R1, f49d6875; review 2026-11-25): (1) a name written with no test and then REPLACED under a test (`urlpatterns = [a]`; `if T: urlpatterns = dev.urlpatterns`; a prefix `p = "api/"`; `if V2: p = "v2/"`; root `a` beside `if T: ROOT_URLCONF = "b"`): the first value's rows carry no condition, though they are not served where the test holds; (2) a write under a test that a later plain write replaces still gives its rows, with the condition; (3) the `guards` of a write from a parameter (`self.x = param` under a test) are in the fact and no reader uses them (`values.py` ~1679) (low) |
| OI-562 | [SEXTANT-555](https://app.plane.so/portolan/browse/SEXTANT-555/) | a write or a registration in the arm a constant test never runs is still read, with no condition (found 2026-11-25 while building R2): `urlpatterns = [a]`, `if False: urlpatterns += dev.urlpatterns` publishes the `dev` routes `resolved`. The scanner decides a constant test and `TYPE_CHECKING` (`calls.py::_runs`) only to write no guard; it reads both arms. A test the resolver decides false (R2) gives nothing; the same test written as the literal `False` gives a row. Real case not counted (low) (FIXED 2026-11-25: the arm a constant test or `TYPE_CHECKING` never runs carries a guard with the written value, which the resolver decides false (R2): `tests/application/test_django_includes.py::test_a_list_added_under_a_test_the_language_decides_false_gives_nothing`. A field of an object written in such an arm keeps the guard not decided, OI-563 (6)) |
| OI-563 | [SEXTANT-556](https://app.plane.so/portolan/browse/SEXTANT-556/) | limits of the decided tests (R2, 2026-11-25): (1) a settings module imported directly (`from proj import settings`, `if settings.DEBUG:`, `DEBUG = False` written once) is a module name with one value, so the test is decided, though the deployment may choose another settings module (`DJANGO_SETTINGS_MODULE`); the walk knows a pydantic settings field (`settings_fields`) and no Django settings module (R3 is not built). `from django.conf import settings` is not affected: its reads name no module field; (2) a module name written `None` is not decided (a `None` write reads `not_readable`); (3) the evidence of a test not decided does not state the known value (`a condition this analysis does not evaluate:` has no place for it); (4) a symbol answer that is an enum constant is not told from a function, where the walk answers one for a test (0 cases seen); (5) a route list that only a write decided false added is the list no root reaches: its rows are behind the `<prefix>` hole at `partial`; (6) cost bounds on the test of a WRITE (`values._Walk._ran`, `_may_decide`; measured on weblate, resolve 21 s to 35 s without them): it is decided only where the name is read on the shared upward path (a module name, a static field; a field read on an object stays not decided), only where one caller passes the tested parameter a written value directly or one write gives the tested name one (a value that reaches its literal through two steps is not decided), and it is read in no frame unless the walk descended into the writing method. The test of a call and of a `return` has none of these bounds (low) (2026-11-25, R3 built: a read on `django.conf.settings` is the key `${X}` and a test on it a `property` condition, never decided; point (1), the settings module imported directly, is unchanged and still decided: no row of the four real projects is removed by it, measured) |
| OI-564 | [SEXTANT-557](https://app.plane.so/portolan/browse/SEXTANT-557/) | review of cfce4c14 (2026-11-25), recorded: (1) a function reference handed to a library is not counted as a caller: `uvicorn.run(create_app, factory=True)`, or `partial(create_app, True)()`, beside one call `create_app(False)`, gives no `/db` row; (2) a value present in both arms of an if/else gets both arms' tests where it should get none: `if env: VERBS = ['get', 'post']` / `else: VERBS = ['get']`, and `if w: return ['get', 'post']` / `return ['get']`: `GET` carries `W` true and `W` false; (3) a decided caller clears the condition but does not narrow the handler: `routes(v) + routes(w, True)` with `if on: return [path('f/', view)]` gives `/f/` with `v` and `w` both `narrowed`; (4) `@zlr(login_url='/z')` of the zulip shape gives the view at `partial` where the bare use gives `resolved`, and `login_required(*ARGS)` gives `partial` with no question (low) |
| OI-565 | [SEXTANT-558](https://app.plane.so/portolan/browse/SEXTANT-558/) | Python: a name a module writes and a later `from m import *` rebinds is read as the module's own write (`project.py::ProjectHeaders.member` answers the module's own binding before any star; a star inside `if` or `try` is not read at all, `imports.star_bases`). Smallest input: `local_config.py`: `VERB = 'post'`; `config.py`: `VERB = 'get'`, `from .local_config import *`; a route with `methods=[config.VERB]` publishes `GET`, Python serves `POST` (`tests/application/test_fastapi_conditions.py::test_a_name_a_later_star_import_rebinds_is_read_as_the_star_gives_it`, expected failure). Since 091c63cb a TEST on such a name is not decided (`star_may_rebind`), also where the star is written BEFORE the module's write (`from .base import *`, then `DEBUG = False`), where it could be decided: the order of the two is not read. Since ruling R10 (2026-11-25, fact schema 25) the rule is one mark on the write (`field_write.replaceable`) that the decide step alone reads (`values._truth`, `Answer.replaceable`), so the value is not decided through a parameter, a local name, a second module name or a return either (`tests/application/test_fastapi_conditions.py::test_a_value_a_star_import_can_replace_decides_nothing_at_any_depth`); the scanner-only check of 091c63cb is removed. Limits of the mark: (a) a star source that is not read counts wherever it is written, also before the last star that gives the name; (b) two equal values on one path, one from a marked write and one not, are one answer and the first read keeps or drops the mark (no real shape seen); (c) a value a local name takes from a call's result is no test value, so such a test was never decided (medium) |
| OI-566 | [SEXTANT-559](https://app.plane.so/portolan/browse/SEXTANT-559/) | the question `not_read` (R4, 2026-11-25) is filed for the two cases the ruling names. Not filed: a path not read outside a loop (`path(os.environ['X'].strip(), v)`: one row, no path, `unresolved`, no question); a row whose method list was not read (`@only(['GET']) @only(['POST'])`, OI-558: method NULL, not any-method); an any-method row `partial` because one path of the handler value passes `require_POST` and another does not. A call is named by its ordinal in the method: the facts hold no source line of a call. Counts on the four Django projects: not measured (low) |
| OI-567 | [SEXTANT-560](https://app.plane.so/portolan/browse/SEXTANT-560/) | Python: the scan of an opted-in library (`extract_libraries`) types no call into ANOTHER library: it is run with no library index (`scanner.py`: "The libraries are read from the module's own scan only", D04 §2a), so `requests.get(...)` in a library function is written with owner `requests#`, not the defining `requests/api#`, and no catalog matches it. Measured 2026-11-25 on a fixture: an opted-in `stubclient` with `def ping(): return requests.get('https://a.example/p')` gives no row; the same call in a class a module class extends gives one, through the header document's body (OI-560). On zulip 827 call sites are written twice with one `(caller, ordinal)` (header document and library document), 364 symbols in both. Options: (A) the library scan gets the module's library index (the stage hands it `dependency_archives` and `environment`; the JVM scanner must then not read headers for a library scan); (B) the module's scan reads the bodies of an opted-in library itself and the separate scan goes. Both change D04 §2a: the user's decision (medium) |
| OI-568 | [SEXTANT-561](https://app.plane.so/portolan/browse/SEXTANT-561/) | Python environments (R3, built 2026-11-25): a settings module the test runner's collection rules name is test code and is not read, so it is no environment: zulip `zproject/test_settings.py` (pytest's default `test_*.py`), where ruling R3 says `test_settings` IS an environment (weblate `settings_test.py` is read: its `pyproject.toml` names other patterns). Zulip gives 2 environments (`zproject.computed_settings`, `zproject.settings`), not 3. The fix is a decision on the test-code rule (ruled 2026-11-09), not on the reader (low) |
| OI-569 | [SEXTANT-562](https://app.plane.so/portolan/browse/SEXTANT-562/) | Python settings modules, limits of the rows (R3, built 2026-11-25): (1) a setting with several values has no value: a list (`INSTALLED_APPS`, so `'app' in settings.INSTALLED_APPS` has no evidence value), a name written again under a test (zulip `ROOT_URLCONF`), `None`; the row is `not_readable` with a detail, and `resolved_config.value` is one text; (2) every module-level name a settings module holds is a key, a lowercase helper name too (Django reads only upper-case names; that rule is a catalog word not approved); (3) a setting and an environment variable share one key space, as a pydantic field and its variable do by design: `SECRET_KEY = os.getenv('SECRET_KEY')` gives key `SECRET_KEY` the value `${SECRET_KEY}`, which a per-environment substitution (`resolved_peers`) reads as a cycle; no outbound row of the four real projects reads a setting; (4) an unresolved row is one "Configuration key unresolved" line of the module document per environment (measured counts in `.superpowers/fixes/w4-report.md`); (5) a name a star gives and the module also writes is the module's own write, whatever the order (OI-565) (low) |
| OI-570 | [SEXTANT-563](https://app.plane.so/portolan/browse/SEXTANT-563/) | Python environments (R3, 2026-11-25): what is not built. (1) BUILT 2026-11-25: a test on a setting is decided per environment where the test has an R2 form, the environment's settings module gives the key one written literal and no door is in its chain (`registration_conditions.Conditions.setting_holds`, `values.Tests.setting`; `tests/application/test_django_settings.py::test_a_test_on_a_setting_is_decided_per_environment`). The doors: an environment read, a write a star import can replace (`field_write.replaceable`, R10), a module that runs a text as its own code (`exec(code)`, counted first: 1 settings module of the four real projects, `weblate/settings_docker.py:1777`), a value that is not one literal. On the four real projects: weblate `settings.DEBUG` is decided true in `weblate.settings_example` and `weblate.settings_test` (1 route) and not in `weblate.settings_docker` (not one value); zulip's 6 keys are not decided: 5 have no one value read in either environment, and `TWO_FACTOR_AUTHENTICATION_ENABLED` is `False` in `zproject.settings` through `configured_settings`, whose star imports of `prod_settings` and `dev_settings` sit in an `if` (a door: the deployment's file may replace it); healthchecks and bookwyrm have no such test. Limits left: (a) a key written beside a star import that binds it (`from .base import *`, `DEBUG = True`, the common shape of a derived settings module) is not decided, the order is not read (OI-565); (b) the evidence of a decided verdict keeps the property condition's phrase ("`K` is set by the deployment; this module's `<env>` configuration sets `v`"), so the document's masking of a quoted value still applies; (c) `exec` with a second argument, and `exec` in a function, are no door; (d) a settings module imported directly (`from proj import settings`) is decided by R2 before this step, on that one module (OI-563 (1)). (2) `getattr(settings, 'X', default)` and `'app' in settings.INSTALLED_APPS` are tests whose reads are not all a key read, or whose key has no one value (OI-569 (1)): the first stays kind `test`. (3) The root condition is on EVERY row a root reaches, also where every settings module names the same root (healthchecks, bookwyrm, weblate): it is literal to the approved note; a narrower rule (only where the settings modules name more than one root) is one line in `shapes/mount_lists.py`. (4) FIXED 2026-11-25: the evidence of a key a settings module writes with no one value (a list, a name written twice such as zulip `ROOT_URLCONF`, `None`) read "a placeholder this module does not fill" (`property_evidence`'s phrase), which is false: the module writes the name. On a registration condition the evidence now says the `resolved_config` row's own detail ("sets no readable value: `<unresolved_detail>`"; `tests/application/test_django_settings.py::test_a_setting_written_with_no_one_value_says_why_in_the_evidence`). The evidence of a JVM bean condition is not changed. (5) A root written under a test the code fixes (`if False: ROOT_URLCONF = ...`) keeps its R2 decision; the root condition itself is never decided (medium) Review of dc402bf7 (2026-11-25): `exec(code, globals())` was no door (one argument only): corrected, every `exec` in a module body is the door (`test_a_test_on_a_setting_with_a_door_in_its_chain_is_not_evaluated[a text run in the module's names it is handed]`). Recorded, not built (no row of the four real projects): (a) an `exec` inside a function the module body calls (`def load(): exec(..., globals())`, `load()`) is no door; (b) `globals().update(...)` is no door, and to make it one is a new rule; (c) `settings/__init__.py: from .base import *` is not decided in the environment `app.settings` (safe: "not evaluated"); (d) per-file reuse: `ProjectHeaders.header` returns before it records that a star's module is absent, so when that file appears later and does not bind the name, the kept file still says `replaceable: true` (safe direction; a fresh scan says nothing). |
| OI-571 | [SEXTANT-564](https://app.plane.so/portolan/browse/SEXTANT-564/) | a route path built from a configuration key and a text loses the text (review of R3, 2026-11-25): `path(settings.API_PREFIX + 'u/', v)` and `path(os.environ.get('P') + 'e/', v)` publish path NULL, `unresolved`. The walk answers `${API_PREFIX}u/` and `${P}e/` (`expression`, rows "Concat, one part unknown" and "`${KEY}` placeholder, environment read"), the fluent engine hands the text to `url_of` as an expression (`fluent._partly_read`, pinned by `tests/application/test_fluent_registrations.py::test_a_partly_read_placeholder_text_stays_an_expression`), and `url_of` reads an expression only where it has a `{}` hole (`shapes/call_urls.py`, "a hole is required"; only `url_of_answer` reads a walked `${…}` text). The environment read had this loss before R3. The settings read is a row made worse by 0771bf07: before it the path was `/<host>u/` at `partial` (an unread first piece, the known piece kept). The correct answer by the two rows is the expression that keeps both parts (`${API_PREFIX}u/`) at `partial`. Not fixed here: the rule is in the address reader every fluent catalog uses (JVM clients and routers too), so one change moves JVM rows, and it must decide `partial` against the `resolved` that `url_of_answer` gives a whole `${KEY}` text. Real case not counted (medium) · **CLOSED 2026-12-29** (`/${API_PREFIX}u/`, `resolved`: a text with a key and no hole is a whole text in the fluent address reader; `tests/application/test_django_routes.py::test_a_route_joined_from_a_key_and_a_text_keeps_both`) |
| OI-553 | [SEXTANT-546](https://app.plane.so/portolan/browse/SEXTANT-546/) | Java/Kotlin: check that a test on a value the code fixes is decided as Python decides it (ruled 2026-11-25: a test on a name with exactly one literal per path is evaluated). javac removes the dead arm for a constant `static final` only; a parameter with one literal caller, or a non-final field with one write, gives alternatives with no verdict. Revisit when the Python build is done (low) |
| OI-572 | [SEXTANT-565](https://app.plane.so/portolan/browse/SEXTANT-565/) | Python: a route path from a helper with two returns, called with a literal (`@app.get(pick(False))`), is not read: path NULL, `unresolved` (review ledger 2026-11-25, low) |
| OI-573 | [SEXTANT-566](https://app.plane.so/portolan/browse/SEXTANT-566/) | Python: a test on a captured flag in a nested function (`inner()`) is not decided by ruling R2 (review ledger 2026-11-25, low) |
| OI-574 | [SEXTANT-567](https://app.plane.so/portolan/browse/SEXTANT-567/) | Python: a return after a nested test (`def verbs(a, w): if a: if w: return ['post']` / `return ['get']`) gives a `resolved` row with no condition (`_guard_after` only where a whole arm returns) (review ledger 2026-11-25, low) |
| OI-575 | [SEXTANT-568](https://app.plane.so/portolan/browse/SEXTANT-568/) | the handler-path read (`fluent.py::_handler_paths`) runs for every inbound fluent row and wrapper bodies are roots, JVM too; the cost on the JVM pins is not measured (review ledger 2026-11-25, low) |
| OI-576 | [SEXTANT-569](https://app.plane.so/portolan/browse/SEXTANT-569/) | the question `not_read` (R4) is filed for Vert.x also (a registration in a loop with no path); nobody read the effect on the JVM documents (low) |
| OI-577 | [SEXTANT-570](https://app.plane.so/portolan/browse/SEXTANT-570/) | Python: a setting whose helper returns a comparison or a conversion of an environment read is not read (`return v == "True"`: the scan records no operand; `int(x)` answers the class): healthchecks 21 keys through `envbool` (ruled 2026-11-26: recorded, not designed now, medium) |
| OI-578 | [SEXTANT-571](https://app.plane.so/portolan/browse/SEXTANT-571/) | Python: a setting with two true values (an environment variable or a file, healthchecks `envsecret`, 13 keys) has no key row value: one `resolved_config` row holds one value (ruled 2026-11-26: recorded, medium) |
| OI-579 | [SEXTANT-572](https://app.plane.so/portolan/browse/SEXTANT-572/) | Python: weblate's environment helper `get_env_str` is not read, about 230 settings: a name assigned in both arms of an `if` is ONE `non_enumerable`; also `typing.cast` and a call of itself (ruled 2026-11-26: recorded, medium) |
| OI-580 | [SEXTANT-573](https://app.plane.so/portolan/browse/SEXTANT-573/) | Python: Django test files named `tests.py` are scanned as production code where the project has no pytest settings (zulip `zerver/webhooks/*/tests.py`, about 90 files); effect on rows not measured (low) |
| OI-581 | [SEXTANT-574](https://app.plane.so/portolan/browse/SEXTANT-574/) | Python: with the star-order rule of OI-565, the `replaceable` mark on weblate's `settings_test.py` moves 8 call edges in code far from it; zero with that file out of the scan; cause not found (low) |
| OI-582 | [SEXTANT-575](https://app.plane.so/portolan/browse/SEXTANT-575/) | Python: a read inside `env.prefixed(p)` (environs) is published as `${name}`, not `${p + name}`; 0 uses in the four Django projects (low) |
| OI-583 | [SEXTANT-576](https://app.plane.so/portolan/browse/SEXTANT-576/) | Python: Flask-RESTful limits of `flask-restful.yml`: the urls after the first in one `add_resource` call give no row (redash 2 calls; the shape of the library's own documentation); `Api.init_app(blueprint)` drops the Api's prefix in the library and is read with it; a nested blueprint prefix that ends with `/` is joined with two slashes (low, the last two); `add_resource(R, url, methods=[...])` keeps every method function's row (low); a helper that registers and calls itself loses the inner call's rows (contrived) |
| OI-584 | [SEXTANT-577](https://app.plane.so/portolan/browse/SEXTANT-577/) | Python: Flask-RESTX limits of `flask-restx.yml`: (`ns = api.namespace(...)` on an `api` imported from another file: DONE 2026-11-30, value-model form `returns_new`); a call that has an `identified_by` entry and a `returns_new` entry answers its type before its identity (no shipped catalog states both); `add_namespace(ns, path='')` is read as the empty prefix (the library takes it as not written); the urls after the first in `@ns.route('/a', '/b')` give no row (low) |
| OI-585 | [SEXTANT-578](https://app.plane.so/portolan/browse/SEXTANT-578/) | Python: Django REST Framework limits of `django-rest-framework.yml`: the format-suffix twin and the API root view of `DefaultRouter`; automatic `OPTIONS`; `trailing_slash=False`; `lookup_field` and `http_method_names` on a viewset class are not read (rows `partial`); `@x.mapping.<verb>`; a router subclass that defines a method gives `partial` rows (weblate, netbox); an `@action` `url_path` that is a regular expression is published as written; a router built inside a function (`return router.urls`) is behind `<prefix>` at `partial` (low) |
| OI-586 | [SEXTANT-579](https://app.plane.so/portolan/browse/SEXTANT-579/) | Python: Django request reads, what is not read (`django.yml`, 2026-11-30): (`request.POST.get` and a subscript: DONE 2026-11-30, kind `form`); `request.data`, `request.FILES`, Flask `request.form` (no probe rule yet); `request.META['HTTP_X']` (the header name needs a transform, about 22); `getlist`; a read through `self.request` (55); a read in a helper the view hands the request to; review 2026-11-30, recorded: a parameter written `WSGIRequest` gives no `GET` or `COOKIES` row (the class defines them itself); (a subscript under a test, `if 'q' in request.GET:`, states no requirement: DONE 2026-11-30); a read in a comprehension over written names is one row with no name; a read in a nested function or after `request = wrap(request)` gives no row; a second untyped parameter of a Django view that has `.GET` or `.headers` is read as the request (medium) |
| OI-587 | [SEXTANT-580](https://app.plane.so/portolan/browse/SEXTANT-580/) | Python: Django admin, what is not read (`django-admin.yml`, 2026-11-30): the site's own routes (index, `login/`, `logout/`, `password_change/`, `autocomplete/`, `jsi18n/`, the app index); a registration in a library's `admin.py` (most of bookwyrm's 93 admin patterns); an admin class that defines `get_urls` (its own routes are not read; the six rows are `partial` since 2026-12-01, `changed_by`, also where `get_urls` calls its parent and the six are true; a library admin class's own `get_urls`, `UserAdmin`, leaves the rows `resolved` and the route it adds is not read; `get_urls = f` in the class body is not seen); the second model of `@admin.register(A, B)`; `User = get_user_model()` then `register(User, ...)`, and a registration in a loop: one `unresolved` row with no path; the site's `final_catch_all_view`; a site replaced through `AdminConfig.default_site` stays `resolved`; `@admin.register(M, site=other)` rows are `partial` below the default site's mount; an `AppConfig` on a parent package gives its label to a sub-app that has no config class (`resolved`, wrong where the sub-app is installed on its own); `Meta.app_label` of an abstract parent model is not read; `register(M, admin.ModelAdmin)` written in full is `partial` where no class of the program extends `ModelAdmin`; `INSTALLED_APPS` is not read, so a model in an app with no config class and no `models` module has the label `<label>` (`partial`; 0 in the four projects), and a library model's label is the package before `models`, not the library config class's `label` (`resolved`; wrong for a library whose label is not its package name, `wagtaildocs`); `site.urls` held in a variable before the mount; a mount prefix that is a template (`path(f"{prefix}admin/", ...)`, healthchecks) is the whole hole `<prefix>`, so 60 rows read `/<prefix>accounts/profile/`, one the same text as another route; every row on a library site the program replaces is `partial` even where the new object's class changes no route (weblate, 198 rows); the handler of a row of `ModelAdmin` is named only where a class of the program extends it |
| OI-588 | [SEXTANT-581](https://app.plane.so/portolan/browse/SEXTANT-581/) | Python: the forms of a wrapper's method test that are not read (2026-12-01, `call_site.compared_with`, `compared_to`, `guards[].compares`). Hand-over forms not seen, the row names the wrapper, any method, `resolved`: a class decorator's `self.f(request)`, a named helper `_run(f, request)`, `partial(f, request)()`, `f(*args)`; a wrapper `def inner(*args, **k)` that tests `args[0].method` is not seen at all; 0 in healthchecks, weblate, zulip. Tests not read, the route stays one `partial` any-method row: a refusing arm that raises, `elif` arms with different methods, a test of two parts. Wrong where written: `request.method in 'GET,POST'` (a text, not a list) gives one method `GET,POST`; lower-case texts are published as written; a member added to a copy of the compared list (`allowed = list(methods); allowed.append('OPTIONS')`) is lost. A wrapper put on a class view with `method_decorator` does not narrow the class's rows |
| OI-589 | [SEXTANT-582](https://app.plane.so/portolan/browse/SEXTANT-582/) | Python: aiohttp and Home Assistant server routes, what is not read (2026-12-02, `aiohttp-server.yml`, `homeassistant-views.yml`): a view `url` written per object in `__init__` (15 rows of py-home-assistant, no path); `ConnectionTestView()`, an f-string `url` with `{{connection_id}}` (no method); a mount on an application the walk cannot follow serves the sub-application at its own paths, `resolved` (every fluent catalog); review minors (a mount with a forgotten `prefix_arg` loads as unprefixed; a route table never added is at its own paths; `add_routes` of a generator; `wrap(h)` names `h`; the `_<verb>` name rule of the identity test; a Flask-RESTful object whose class defines `__call__`) |
| OI-590 | [SEXTANT-583](https://app.plane.so/portolan/browse/SEXTANT-583/) | Python: own-object reads through a helper method on `self` pair across classes, wrong `resolved` (2026-12-03, final review of `cov/python-pubsub`, older than the branch): `def go(self): requests.request(self.verb, self.build_url())` with `build_url` returning `self.url`, class attributes in `Base` and `B(Base)`, gives `GET b/q` and `POST a/p` on `Base#go`; the per-class path step holds reads together only within one run of one method |
| OI-591 | [SEXTANT-584](https://app.plane.so/portolan/browse/SEXTANT-584/) | Python: a field written by a non-constructor method (`configure(self, url): self.url = ...`) on objects of two subclasses pairs across classes, wrong `resolved` (2026-12-03, older): the JVM getter walk's `_object_writes` role is not used by the Python own-object read |
| OI-592 | [SEXTANT-585](https://app.plane.so/portolan/browse/SEXTANT-585/) | Python: limits of the `escapes` rule (2026-12-02/03, `handed_on_values._Uses`, `values._listed`): a function written into a field inside a dict literal `{'k': fn}` is not seen (the scanner keeps only the dict's type), so it can give a wrong owner (low); the check runs once before the binding rounds (can drop a row, never wrong); a `@property` getter listed in a library type header can be taken as a method |
| OI-593 | [SEXTANT-586](https://app.plane.so/portolan/browse/SEXTANT-586/) | Python: a whole URL passed to a helper parameter does not resolve (`def send(url): requests.get(url)`; `send('https://x.example/p')` gives `unresolved`, while `f'https://x.example{url}'` resolves); observed 2026-12-03, same on the base revision, cause not examined |
| OI-594 | [SEXTANT-587](https://app.plane.so/portolan/browse/SEXTANT-587/) | Python: an attribute read on an object leaves no trace in the facts (`r = Base(); r.handler`; a class-level read through a subclass is spelled `Sub#handler.`), so a decorated method inside a class is always taken as escaping: 12 true py-home-assistant outbound rows missing (buienradar, worxlandroid, mjpeg ×4, amcrest, cast, webostv, wiim, openalpr_cloud, lifx_cloud) (2026-12-03) |
| OI-595 | [SEXTANT-588](https://app.plane.so/portolan/browse/SEXTANT-588/) | Python: test files — every file below a `testpaths` entry is taken as test code, so Socorro's `testpaths = socorro/` skips its production package (2026-12-02). Our own derivation, not a user ruling; the right one: a file pytest collects, or one only test files reference, is test code; a file non-test code references is production (user 2026-11-26) |
| OI-596 | [SEXTANT-589](https://app.plane.so/portolan/browse/SEXTANT-589/) | Python: a workspace member that imports its own files by the full package path (`backend.pipeline.transcription.processor`) names them wrongly, so calls through them get no owner (2026-12-02, radio-transcription; `imports.py:302`; the 2026-11-06 §3e import-root rule does not cover a project run from a parent folder) |
| OI-597 | [SEXTANT-590](https://app.plane.so/portolan/browse/SEXTANT-590/) | Python: a member module's import of a SIBLING member (`backend.pipeline.common...` from the transcription member of radio-transcription, a member the Dockerfile copies into the image) is looked up as a library and names nothing, so calls through its types get no owner; the derived import root (A15, approved 2026-12-03) does not cover it (2026-12-03) |
| OI-598 | [SEXTANT-591](https://app.plane.so/portolan/browse/SEXTANT-591/) | Python: an overloaded `__get__` (overloads with different returns for class and instance access) gives no type, ruling R2-1 (audit A16, research G1a, 2026-12-03); measured count 0 on the pins (the one project class is set at run time with `setattr`), so logged, not built |
| OI-609 | [SEXTANT-602](https://app.plane.so/portolan/browse/SEXTANT-602/) | guard `scheduled_chain.a-pairing-call-with-NO-PAIRING-is-undecided` survives: its pinned test still passes with the guard off |
| OI-610 | [SEXTANT-604](https://app.plane.so/portolan/browse/SEXTANT-604/) | guard `fluent.root-owner-is-the-declared-type` survives: three pinned tests pass with the owner check off (FastAPI, Flask, Pub/Sub publish and pull); all sixteen are measured since 2026-12-17 |
| OI-611 | [SEXTANT-605](https://app.plane.so/portolan/browse/SEXTANT-605/) | The JVM extractor gives the parameter markers of merged candidates in no fixed order |
| OI-612 | [SEXTANT-606](https://app.plane.so/portolan/browse/SEXTANT-606/) | Spring Data REST derived a `/search/` route for a `default` repository method · **CLOSED 2026-12-15** |
| OI-613 | [SEXTANT-607](https://app.plane.so/portolan/browse/SEXTANT-607/) | Spring Data REST: a CRUD method switched off with `@RestResource(exported = false)` still gives its route, `resolved` · **CLOSED 2026-12-15** |
| OI-614 | [SEXTANT-608](https://app.plane.so/portolan/browse/SEXTANT-608/) | Spring Data REST: the base method whose `@RestResource` an override takes is found by descriptor alone |
| OI-615 | [SEXTANT-609](https://app.plane.so/portolan/browse/SEXTANT-609/) | Spring Data REST: a repository on the bare `Repository` that declares its own CRUD methods gives no route |
| OI-616 | [SEXTANT-610](https://app.plane.so/portolan/browse/SEXTANT-610/) | Spring Data REST: `RepositoryRestConfiguration.disableDefaultExposure()` is not read |
| OI-617 | [SEXTANT-611](https://app.plane.so/portolan/browse/SEXTANT-611/) | Comments and docs still say that Sextant never runs Maven or that a Maven module has no transitive dependencies |
| OI-618 | [SEXTANT-612](https://app.plane.so/portolan/browse/SEXTANT-612/) | 35 functions are over 100 code lines |
| OI-619 | [SEXTANT-613](https://app.plane.so/portolan/browse/SEXTANT-613/) | Small gaps in three development tools (`facts_diff.py`, `test_nested_walks_pass_their_reads.py`, and `guard_check.py`, which can report a guard as survived from an old `.pyc`) |
| OI-620 | [SEXTANT-614](https://app.plane.so/portolan/browse/SEXTANT-614/) | The test of the hops reset passes without the reset · **CLOSED 2026-12-16** |
| OI-621 | [SEXTANT-615](https://app.plane.so/portolan/browse/SEXTANT-615/) | The receiver binding's index is built without `not_hand_offs` and `hand_off_effects`; with them no row changes (48 fixtures, 13 Python pins) · **CLOSED 2026-12-17** (part 4 of SEXTANT-603 gives them; no row changes, Home Assistant included) |
| OI-622 | [SEXTANT-616](https://app.plane.so/portolan/browse/SEXTANT-616/) | The first `--auth api-key` enrichment of a module can stall on the host name lookup (Tradewind 0.19.1; 106 s measured on one Mac) — **closed 2026-12-16** (Tradewind 0.19.2 asks no name server: 1.1 s) |
| OI-623 | [SEXTANT-617](https://app.plane.so/portolan/browse/SEXTANT-617/) | A catalog value of the wrong form can stop the run with a plain Python error (`TypeError`, `KeyError`) that names no file and no key, or be ignored with no message; only in a catalog that a user writes wrong |
| OI-624 | [SEXTANT-618](https://app.plane.so/portolan/browse/SEXTANT-618/) | The receiver binding builds its list of unread library calls again each round, but a path kept from an earlier round that rested on the old list is not walked again (its read is not recorded); one pair too many on 2 of 8 Python repositories, no row changes |
| OI-625 | [SEXTANT-619](https://app.plane.so/portolan/browse/SEXTANT-619/) | The binding's reference mode (`incremental=False`, tests only) does not settle in 8 rounds on healthchecks, mealie and zulip; the endpoints are the same in both modes |
| OI-626 | [SEXTANT-620](https://app.plane.so/portolan/browse/SEXTANT-620/) | A reference circle in `shapes/chains.py::chain_ends` keeps the shared value index in memory after a resolve with a chain catalog, until the garbage collector runs; no row is wrong |
| OI-627 | [SEXTANT-621](https://app.plane.so/portolan/browse/SEXTANT-621/) | `Context.handed_on` (`passes/receiver_paths.py::context_of`) is built from the index of the first binding round and read by every later round; effect on rows not measured |
| OI-628 | [SEXTANT-622](https://app.plane.so/portolan/browse/SEXTANT-622/) | The walk guard (`tests/architecture/test_nested_walks_pass_their_reads.py`) does not see a write into an object a walk part holds (`held.found[key] = ...`); no walk reads such a cache today · **CLOSED 2026-12-18** (the guard reads which class each fold builder returns and checks writes into it; the one write, `built_markers`, is named with why it is no cache) |
| OI-629 | [SEXTANT-623](https://app.plane.so/portolan/browse/SEXTANT-623/) | `Stated` holds the catalog's own dicts, not frozen copies; nothing writes into them today · **CLOSED 2026-12-18** (`Stated` holds a frozen deep copy (`index_build._frozen`)) |
| OI-630 | [SEXTANT-624](https://app.plane.so/portolan/browse/SEXTANT-624/) | `ValueIndex` is not frozen: `__slots__` stops new attributes, but nothing refuses an assignment after `__init__` · **CLOSED 2026-12-18** (`ValueIndex.__setattr__` refuses a write once built) |
| OI-631 | [SEXTANT-625](https://app.plane.so/portolan/browse/SEXTANT-625/) | Probe `scripts/probes/cp37_join_product/product_sizes.py:99` builds `core.Walk(index, ())` without `deps`: a TypeError since before part 5; the fix is `core.Walk(index, deps=[])` · **CLOSED 2026-12-18** (the probe builds `core.Walk(index, deps=[])` and wraps `joined` with its own arguments (#166)) |
| OI-632 | [SEXTANT-626](https://app.plane.so/portolan/browse/SEXTANT-626/) | Five shared catalog words are read raw in two or three modules (`roots`, `terminal`, `supertype`, `class_label`, `mount`); the structure test checks only which modules read the dictionary · **CLOSED 2026-12-19** (the owner reads each word once: `mount_rules_of(catalog, chain)`, `path_join_of(catalog, mounts)`, `Root.path_fallback`, `chain_entries.declared_of`; `test_each_word_has_one_reader` holds it) |
| OI-633 | [SEXTANT-627](https://app.plane.so/portolan/browse/SEXTANT-627/) | The export orders `symbols` by `symbol` alone, and a symbol can have several rows (stub overloads: 70 in py-zulip), so their order in `graph/symbols.parquet` and the line the index takes for them change from run to run (found by `facts_diff.py --bundles`, SEXTANT-603 part 7) · **FIXED, merged in #174**: `symbols`, `bound_receivers`, `endpoints` and the index's `located_symbols` have a complete order (the memory cap's branch) |
| OI-634 | [SEXTANT-628](https://app.plane.so/portolan/browse/SEXTANT-628/) | A fresh install takes DuckDB 2.0, and `module analyze` fails there: it refuses the lambda syntax of `derive_endpoints.sql` · **CLOSED 2026-12-21** (the new syntax; floor `duckdb>=1.5`) |
| OI-635 | [SEXTANT-629](https://app.plane.so/portolan/browse/SEXTANT-629/) | Where `module analyze --memory-limit` gets SIGTERM and its child process does not, the child goes on writing the fact files until its scan ends (10.9 s on py-redash), and a run started in that time shares the folder with it. Without the flag the JVM extractor can do the same (final review of the memory cap) |
| OI-636 | [SEXTANT-630](https://app.plane.so/portolan/browse/SEXTANT-630/) | `api.query` answers the overloads of one symbol in no fixed order: its reads order by symbol and file, and stub overloads share both (6 orders in 30 reads of one `question_callees` on Home Assistant). No row is wrong and no file is written from them |
| OI-637 | [SEXTANT-631](https://app.plane.so/portolan/browse/SEXTANT-631/) | A call on the element of a loop over a list of functions is not followed (`for task in TASKS: task.delay(x)`, or `task(x)`): no hop and no call edge. weblate `collect_metrics`, one site. A value-walk gap, not Celery's |
| OI-638 | [SEXTANT-632](https://app.plane.so/portolan/browse/SEXTANT-632/) | A call on an object made in the same function (`a = Plain()`, then `a.go()`) also names the override of each subclass. Python; a value passed to it also goes to those overrides (`Base().load(url)`; py-home-assistant's `_TimeoutSession#request` gets the address of a plain `requests.Session()`) |
| OI-639 | [SEXTANT-633](https://app.plane.so/portolan/browse/SEXTANT-633/) | An attribute read on one of several values (`x = f() if c else g()`, then `x.kept.go()`) is not written in the facts; only a call carries them (`receiver_value`). Tried: 116 wrong answers in weblate and +45 % cost. Python |
| OI-640 | [SEXTANT-634](https://app.plane.so/portolan/browse/SEXTANT-634/) | `return cls()` in a class method with no written return names every subclass of the class that writes it, not the class before the dot. Python |
| OI-641 | [SEXTANT-635](https://app.plane.so/portolan/browse/SEXTANT-635/) | Three calls of Home Assistant's `_prepare_result_json` lost by the limit of 256 paths (205 before). Python |
| OI-642 | [SEXTANT-636](https://app.plane.so/portolan/browse/SEXTANT-636/) | A recursive type alias (`type J = dict[str, J] \| str`) read two levels deep names only `str`, `partial`. Python |
| OI-643 | [SEXTANT-637](https://app.plane.so/portolan/browse/SEXTANT-637/) | A library decorator written `def same[F](f: F) -> F` is not seen to keep its function, so a method below it held in a name stays open; the `TypeVar` form works. Python |
| OI-644 | [SEXTANT-638](https://app.plane.so/portolan/browse/SEXTANT-638/) | A parameter the code writes with the wrong class (`device: HomematicipGenericEntity`, given a `Device`) loses 12 right answers in Home Assistant: the written type is the type. Python |
| OI-645 | [SEXTANT-639](https://app.plane.so/portolan/browse/SEXTANT-639/) | After `if isinstance(x, One): return` / `elif isinstance(x, Two): return`, only the first test is a guard of the code that follows, so `Two` is still called. Python |
| OI-646 | [SEXTANT-640](https://app.plane.so/portolan/browse/SEXTANT-640/) | An `isinstance` test of an attribute (`self.a`) says nothing about a later read of it (`run(self.a)`): the attribute can be written again between them. Python |
| OI-647 | [SEXTANT-641](https://app.plane.so/portolan/browse/SEXTANT-641/) | Past a failed `type(x) is C`, an object of a subclass of `C` also arrives and is not named; the answer is `resolved`. Python · **FIXED on the branch that caused it** (`narrowed_exact`, U7, is back); `main` never had it |
| OI-648 | [SEXTANT-642](https://app.plane.so/portolan/browse/SEXTANT-642/) | `if TYPE_CHECKING: class P(Protocol)` / `else: P = object`: both arms are kept. Home Assistant: 4 calls main answered name nothing. Python · 28 places in 7 projects write the shape; a type needs the first arm and a call the `else` arm, so each name needs two bindings |
| OI-649 | [SEXTANT-643](https://app.plane.so/portolan/browse/SEXTANT-643/) | The test in a comprehension (`for e in xs if isinstance(e, A)`) and `cast` to a type variable narrow nothing. Home Assistant: 3 calls. Python · **FIXED on the branch of SEXTANT-641** |
| OI-650 | [SEXTANT-644](https://app.plane.so/portolan/browse/SEXTANT-644/) | `Base.helper(self, x)` with a static `helper` drops its first argument; a lambda in `K.run(k, lambda ...)` takes the next parameter's type. 0 in about 10,000. Python |
| OI-651 | [SEXTANT-645](https://app.plane.so/portolan/browse/SEXTANT-645/) | Members a library class gets at run time (metaclass, class decorator, `locals()`, `__slots__`, set later) have no target. Python |
| OI-652 | [SEXTANT-646](https://app.plane.so/portolan/browse/SEXTANT-646/) | A name written again with another type keeps the first written type (`conf: list[dict]`, then `conf = {...}`). One function in 12 projects (saleor); also in main. Python |
| OI-653 | [SEXTANT-647](https://app.plane.so/portolan/browse/SEXTANT-647/) | A value with more than 256 sources loses its whole answer: about 19 calls that `main` answers, in ten projects (weblate, saleor). Python · Tried: keeping the classes of the known values gave about 200 answers in saleor, most with classes that cannot arrive. Since stores on an object are read (2026-12-28), more values pass 256: weblate loses about ten calls (`ModelChoiceField.prepare_value`, `get_breadcrumbs`), polar one method (`_get_static_price_line_item`, 32 classes), Home Assistant one; each now says it is not known · Tried: one path for all stores of an attribute gave some back and lost other right ones |
| OI-654 | [SEXTANT-648](https://app.plane.so/portolan/browse/SEXTANT-648/) | `x = {"a": One()} if ok else {}`: the two arms have different type arguments, and neither is kept. Python |
| OI-655 | [SEXTANT-649](https://app.plane.so/portolan/browse/SEXTANT-649/) | Type arguments written on a name (`s: Store[X] = Store()`) or by a subclass made directly do not reach the object; an attribute of the open type can name what another object holds. 8 such names in 17 projects, none reads such an attribute. Python |
| OI-656 | [SEXTANT-650](https://app.plane.so/portolan/browse/SEXTANT-650/) | Overloads that differ only in `self`, two `__get__` overloads of one shape, weblate's `sanitize_task_result`. Python |
| OI-657 | [SEXTANT-651](https://app.plane.so/portolan/browse/SEXTANT-651/) | A method held under another name is not followed (`register = plugins.register`, `run = go` in a class, `partial(...)`, a callable in an attribute). Python |
| OI-658 | [SEXTANT-652](https://app.plane.so/portolan/browse/SEXTANT-652/) | A literal address in a development page gives an outbound row (zulip). Python |
| OI-659 | [SEXTANT-653](https://app.plane.so/portolan/browse/SEXTANT-653/) | A value written through a property's setter is not read (weblate, amqp); a getter that gives a descriptor names the descriptor's class. Python |
| OI-660 | [SEXTANT-654](https://app.plane.so/portolan/browse/SEXTANT-654/) | A type that names an abstract or tuple class lists classes that cannot arrive (`tuple`, `reversed()`, a TypedDict past `isinstance(x, dict)`). Python |
| OI-661 | [SEXTANT-655](https://app.plane.so/portolan/browse/SEXTANT-655/) | `(a and B()).go()` also lists the class of `a`; the JVM form `(c ? a : b).play()` has no receiver value. Python |
| OI-662 | [SEXTANT-656](https://app.plane.so/portolan/browse/SEXTANT-656/) | A base URL that is a property overridden in a subclass can add a wrong `resolved` row; main has the same error with a method. Python |
| OI-663 | [SEXTANT-657](https://app.plane.so/portolan/browse/SEXTANT-657/) | An inherited constructor given a value also lists the subclass's class attribute; also in main. Python |
| OI-664 | [SEXTANT-658](https://app.plane.so/portolan/browse/SEXTANT-658/) | A call that can reach many classes is walked through every one (`self.get_queryset()`, `type[X]()`, a Protocol). Python |
| OI-665 | [SEXTANT-659](https://app.plane.so/portolan/browse/SEXTANT-659/) | Shapes of a class not followed: a library class whose parent is a call, `async __new__`, a nested class through a subclass of its outer class, a star import of an own module. Python |
| OI-666 | [SEXTANT-660](https://app.plane.so/portolan/browse/SEXTANT-660/) | Type forms read only in part: bare `type X[T] = T`, some `type[T]`, a TypedDict argument, a `...` body, a data class constructor's lambda, an own type file that differs from its source. Python |
| OI-667 | [SEXTANT-661](https://app.plane.so/portolan/browse/SEXTANT-661/) | A loop or generator over values only the resolver knows names nothing (`for x in [s.one(1)]`). Python |
| OI-668 | [SEXTANT-662](https://app.plane.so/portolan/browse/SEXTANT-662/) | An arm that raises writes no guard in some forms; a write on a local object before it is handed on, and `setattr` on an unknown object, are not seen. Python |
| OI-669 | [SEXTANT-663](https://app.plane.so/portolan/browse/SEXTANT-663/) | A parameter whose written type lacks the attribute the body reads (dispatch, `previous_incident: dict` given an `IncidentRead`): the written type is the type. Python |
| OI-670 | [SEXTANT-664](https://app.plane.so/portolan/browse/SEXTANT-664/) | An attribute made by a library's own property class whose `__get__` has no written type (Django's `cached_property` on `def slug(self) -> str`) has no type; `functools.cached_property` works. Python |
| OI-671 | [SEXTANT-665](https://app.plane.so/portolan/browse/SEXTANT-665/) | The `.value` of an enum member (`Place.A.value`) gives no value: the library's metaclass makes the member. Python |
| OI-672 | [SEXTANT-666](https://app.plane.so/portolan/browse/SEXTANT-666/) | A positional argument of a constructor the code does not write (`Config("http://p/x")` of a dataclass) gives no field value; a keyword does. Python |
| OI-673 | [SEXTANT-667](https://app.plane.so/portolan/browse/SEXTANT-667/) | A value a validator of the class changes (`@field_validator("url")` returning `v.rstrip("/")`) is published as it was given at the construction. Python |
| OI-674 | [SEXTANT-668](https://app.plane.so/portolan/browse/SEXTANT-668/) | A value written through a property setter (`a.url = v` with `@url.setter`) is not read: the store does not name the setter it runs. Python · **CLOSED 2026-12-28** (a store is the call of the setter `url=`, so the method the class writes runs) |
| OI-675 | [SEXTANT-669](https://app.plane.so/portolan/browse/SEXTANT-669/) | A member of a plain `Enum` is read as the text it is written with where it chooses a library's overload (`w(PK.Q)` takes `Literal["q"]`). Python |
| OI-676 | [SEXTANT-670](https://app.plane.so/portolan/browse/SEXTANT-670/) | A `@Value` constructor parameter handed to a call gives no key; a field with the same annotation does. Java and Kotlin |
| OI-677 | [SEXTANT-671](https://app.plane.so/portolan/browse/SEXTANT-671/) | Two inbound rows of one topic from two catalogs merge, also where two methods read it: the second handler is lost. All languages |
| OI-678 | [SEXTANT-672](https://app.plane.so/portolan/browse/SEXTANT-672/) | An SQS queue URL is split into peer and path by `aws-sqs-sdk.yml` and kept whole by the other catalogs, so a Java sender and a Python reader do not link |
| OI-679 | [SEXTANT-673](https://app.plane.so/portolan/browse/SEXTANT-673/) | A configured topic or queue name inside a record, a message header, a lambda, a builder or an exchange and key pair gives no key; as an argument of the call it does. Java and Kotlin |
| OI-680 | [SEXTANT-674](https://app.plane.so/portolan/browse/SEXTANT-674/) | Two overridden methods called on one `self` are not read as methods of one class, so a value of subclass A goes into a base method A does not use: 1 wrong row in py-bookwyrm (`GET libris.kb.se /bib/{}`) and 2 in py-home-assistant (`LgWebOSMediaPlayerEntity#_async_fetch_image` gets the address of `WiimMediaPlayerEntity`; `_TimeoutSession#request` gets the address of a plain `requests.Session()`) · **CLOSED 2026-12-30** (each step up through `self` states the classes of the object; the `_TimeoutSession` row has the cause of OI-638) |
| OI-681 | [SEXTANT-675](https://app.plane.so/portolan/browse/SEXTANT-675/) | A relative address is not joined to the client's base where the verb or the path is one of several known values: the row is `narrowed` with no peer. All catalogs with `client_base` |
| OI-682 | [SEXTANT-676](https://app.plane.so/portolan/browse/SEXTANT-676/) | A client object handed on through an inherited method (`Base.do` calls `self.run(self.client)`) gets the class of each subclass's client in each subclass's `run`: where `Two` holds an object that is no client, its `c.get(url)` is still a row, `narrowed`. The rule of OI-680 is for the readers of values only; for the reader of the call that made an object it cost 16-18 % more on py-home-assistant and changed no row there, and with the reader of its class too the run did not end in 60 minutes. Python |
| OI-684 | [SEXTANT-678](https://app.plane.so/portolan/browse/SEXTANT-678/) | A class held in a parameter written `type[T]` and called (`def f(self, one: type[T]): one().go()`) gives no type for `go`, also where a caller hands the class over; without the annotation it does. At most 6 calls in 5 projects (2026-12-31). Python |
| OI-685 | [SEXTANT-679](https://app.plane.so/portolan/browse/SEXTANT-679/) | An attribute read on an object whose type argument is not written (`coordinator: Bridge`, `class Bridge[T](Coordinator[T])`, `coordinator.data[x]`) gives what every class writes there, also classes that are no `Bridge`: comelit's calls in Home Assistant go to classes of other integrations, on main too (2026-12-31). Python |
| OI-686 | [SEXTANT-680](https://app.plane.so/portolan/browse/SEXTANT-680/) | A data file that makes one fact larger than 32 MB stopped the analysis (netbox, a tuple of 110,000 pairs). Fixed in PR #193; the file still costs about 170 s of 290 s |
| OI-687 | [SEXTANT-681](https://app.plane.so/portolan/browse/SEXTANT-681/) | A method that calls itself with what it reads from its own parameter (`read(one.next())` inside `read(one)`) was `RecursionError` and failed the module, and so was a chain of about 28 typed hand-offs: the same question was asked inside itself, and each nested walk counted its levels from zero (fixed on `fix/nested-question-depth`) |
| OI-688 | [SEXTANT-682](https://app.plane.so/portolan/browse/SEXTANT-682/) | A route whose response is one of several classes (FastAPI `response_model=A \| B`, `Union[A, B]`, `Annotated[A \| B, ...]`) has its method, path and handler and is still `unresolved`; the written return `-> A \| B` gives `partial` (2 of 25 routes of radio-transcription) |
| OI-689 | [SEXTANT-683](https://app.plane.so/portolan/browse/SEXTANT-683/) | A dangling symbolic link named like a requirements file stops detect (azul, `requirements.trans.txt`) |
| OI-690 | [SEXTANT-684](https://app.plane.so/portolan/browse/SEXTANT-684/) | A lone surrogate in a Python string stops resolve: `Malformed JSON … invalid low surrogate` (clusterfuzz, `HTMLLexer.py`) |
| OI-691 | [SEXTANT-685](https://app.plane.so/portolan/browse/SEXTANT-685/) | Resolve does not finish in 1,500 s on two medium Python projects, emblem and turbinia; the cause is not known |
| OI-692 | [SEXTANT-686](https://app.plane.so/portolan/browse/SEXTANT-686/) | Endpoints of different files that share an unknown prefix and a library handler merge into one row (zentral, `instances/`) |
| OI-693 | [SEXTANT-687](https://app.plane.so/portolan/browse/SEXTANT-687/) | `DefaultRouter(trailing_slash=False)` still gets a slash (IntelOwl) |
| OI-694 | [SEXTANT-688](https://app.plane.so/portolan/browse/SEXTANT-688/) | An outer Python module reads the files of the modules inside it again, so their rows come two times (alerce) |
| GAP-1 | [SEXTANT-179](https://app.plane.so/portolan/browse/SEXTANT-179/) | functional routing's BUILDER form is unread, on both stacks · 0 of 20, twice |
| GAP-2 | [SEXTANT-180](https://app.plane.so/portolan/browse/SEXTANT-180/) | the linking tier does not exist · FR-8, M05, M06 |
| GAP-3 | [SEXTANT-181](https://app.plane.so/portolan/browse/SEXTANT-181/) | the async SQS client is read for one call · 1 of 28 |
| GAP-4 | [SEXTANT-182](https://app.plane.so/portolan/browse/SEXTANT-182/) | the messaging templates' receive halves: three of four read, SQS's not |
| GAP-5 | [SEXTANT-183](https://app.plane.so/portolan/browse/SEXTANT-183/) | Spring Integration reads 7 of 11 channel annotations |
| GAP-6 | [SEXTANT-184](https://app.plane.so/portolan/browse/SEXTANT-184/) | Spring Data REST derives for JPA and MongoDB repositories, 7 of 28 contracts |
| G-10 | [SEXTANT-186](https://app.plane.so/portolan/browse/SEXTANT-186/) | FR-11 to FR-14 unbuilt |
| G-71 | [SEXTANT-187](https://app.plane.so/portolan/browse/SEXTANT-187/) | blast radius has no surface at all |
| P-2 | [SEXTANT-185](https://app.plane.so/portolan/browse/SEXTANT-185/) | the CI test job takes ~20 minutes |
| akka-pekko-actors | [SEXTANT-178](https://app.plane.so/portolan/browse/SEXTANT-178/) | register: akka-pekko-actors |
| apache-camel | [SEXTANT-171](https://app.plane.so/portolan/browse/SEXTANT-171/) | register: apache-camel |
| apache-execute-httphost-peer | [SEXTANT-175](https://app.plane.so/portolan/browse/SEXTANT-175/) | register: apache-execute-httphost-peer |
| gateway-and-of-two-paths | [SEXTANT-166](https://app.plane.so/portolan/browse/SEXTANT-166/) | register: gateway-and-of-two-paths |
| gateway-detect-4x-coordinate | [SEXTANT-168](https://app.plane.so/portolan/browse/SEXTANT-168/) | register: gateway-detect-4x-coordinate |
| gateway-order-mid-chain | [SEXTANT-167](https://app.plane.so/portolan/browse/SEXTANT-167/) | register: gateway-order-mid-chain |
| javalin-crud | [SEXTANT-170](https://app.plane.so/portolan/browse/SEXTANT-170/) | register: javalin-crud |
| jdk-body-publisher | [SEXTANT-173](https://app.plane.so/portolan/browse/SEXTANT-173/) | register: jdk-body-publisher |
| jdk-newbuilder-copy | [SEXTANT-174](https://app.plane.so/portolan/browse/SEXTANT-174/) | register: jdk-newbuilder-copy |
| ktor-wildcard-segment | [SEXTANT-169](https://app.plane.so/portolan/browse/SEXTANT-169/) | register: ktor-wildcard-segment |
| quarkus-grpc-mutiny | [SEXTANT-176](https://app.plane.so/portolan/browse/SEXTANT-176/) | register: quarkus-grpc-mutiny |
| quartz | [SEXTANT-177](https://app.plane.so/portolan/browse/SEXTANT-177/) | register: quartz |
| url-openconnection | [SEXTANT-172](https://app.plane.so/portolan/browse/SEXTANT-172/) | register: url-openconnection |

**Stop rules (§13.8).** Third occurrence of an error class → stop and raise.
**Second principle violation → stop and raise.** The running count is below and is
kept here rather than in an agent's head.

---

# GAPS — what Sextant does not yet read

GAP-1 to GAP-6 are Plane items now (the map above). Their figures were measured against the
frameworks' own jars by `scripts/probes/w19_catalog_surface/run.sh`; re-run it rather than
trusting a figure, because a release that adds an addressable method widens a gap without
touching any record.


## GAP-7 — analysing a reactor module costs ~111s · **NOT A GAP — moved to `docs/performance.md` P-1**

Kept under this number so old references resolve. A performance cost, not a missing feature:
the output is the same with or without it (user ruling 2026-09-12). The register no longer
carries it; [`performance.md`](performance.md) does.

---

### Principle-violation count: 2 confirmed

**PV-1 (2026-09-07) — claims about our own system asserted without measuring them.**
Seven false statements were written into `docs/superpowers/specs/2026-09-06-java-kotlin-completeness-design.md`
and its plan, all of the same class: written from the conversation that produced them rather
than from the repository. Found by a systematic audit of every claim in both documents
(`8701c0a`), not by review.

Counted as **one** violation, not seven: one error class. Counting instances would inflate the
register and make §13.8's stop rule meaningless. **The consequence stands — the next principle
violation stops work.**

| | claimed | measured |
|---|---|---|
| 1 | "capability 9.19, extracted today with no consumer" | no 9.19 exists; `_CAPABILITIES` holds 14, highest 9.18 |
| 2 | W1 opens with "bump asm 9.7 → 9.10.1" | already shipped in `0674bfd`; `build.gradle.kts` pins 9.10.1 |
| 3 | `terminal_kind`'s set "derived from the corpora, not invented here" — `database`, `remote`, `queue`, `cache` | already declared at `D00-fact-schema.md:205`; the four names match neither it nor `target_kind`, and a second definition fails `test_source_rules.py:158` |
| 4 | `dependents_of` and `blast_radius` are D01 named queries | neither exists |
| 5 | "`_NO_DECLINING_TEST_YET` lists 25 of the 55 catalogs" (as written then) | 27 when re-counted; **24 of 64 today** — the backlog shrinks as waves add declining tests, so the figure is dated rather than standing |
| 6 | "Nothing in Wave 1 changes derived output" | false for 2 of 8 items — the worst, because it told a reviewer not to look |
| 7 | "grepping 200KB instead of 50MB is the entire point" | never measured; removed rather than dressed up |

**Closed by** `8701c0a`, `e2530f6`, `0444e63`. **What prevents recurrence:** every factual
claim in the spec and plan now carries the `verify:` command that produces it, so a claim that
goes stale is detectable rather than silently wrong (user ruling, option C). All seven were in
planning documents and none reached shipped code or output.

*Four further errors were in spoken review findings rather than in the documents, each
corrected in the same exchange: the stale-stamp guard called "silent" when it refuses loudly;
cross-repo boundary identity called unspecified when `D06 §5b` defines it; three commitments
called "open-ended" when all three are countable (14 twins, 19 catalogs, 36 attributes); and
the W3→W39 window described as leaving a bug persisting when it is today's behaviour plus a
label.*

**PV-2 (2026-11-23) — new concepts decided during the work and reported after it.** On the
Django plan (branch `cov/python-django`, 2026-11-22/23) seven decisions were built without the
user's approval, against GUIDELINES §1.1 (decide-then-inform; "extending a set the spec calls
*closed*"), and without applying the four rulings now written as §8.8. Found by the review of
2026-11-23.

Counted as **one** violation, not seven: one error class, as PV-1 was counted. This is the
second, so §13.8's stop rule applied: work stopped and the mechanism was settled with the user
before resuming.

| | decision built without approval |
|---|---|
| 1 | a new open-question kind |
| 2 | a fourth catalog word |
| 3 | a task removed from the plan |
| 4 | a truth rule |
| 5 | a narrowed root rule |
| 6 | a gate that applies to one framework only |
| 7 | a third catalog word not shown to the user first |

**What prevents recurrence:** GUIDELINES §8.8 (the four rulings) and §8.9 (a new concept is the
user's decision), approved 2026-11-23, and the two tests that enforce §8.9:
`tests/architecture/test_vocabulary_ratchet.py` fails on a catalog key, a word value of a
catalog key, a member of a closed set in `domain/closed_sets.py` or an open-question kind that
`tests/architecture/vocabulary.yml` neither holds in its baseline nor records as approved (by
whom, when, under which ruling), and `tests/architecture/test_principles_check.py` fails on a
spec or plan dated on or after 2026-11-23 without a `## Principles check` section that names
`docs/value-reading-scenarios.md`. Not caught, and left to the principles check and review by
§8.9: a new concept that is not a word (a scan fact's shape, a truth rule, a change to an
approved design), an existing mechanism built a second time (the branch's own list walk in
`shapes/mounts.py`, beside the value walk), a word in other code, and an untrue approval or
exemption. The sites the decisions left on the branch are §8.8's audit list; that branch is
not merged.

Five candidates were judged NOT violations and are recorded so the judgement can be
overturned rather than forgotten:
- **`entry_point` ships as a `RootKind` member with no producer** (OI-22). §5.3's
  defect is an *unstated* claim; this one is stated in D00, COVERAGE §7, the enum,
  a test asserting no such row can appear, and its own register row. Producing it
  would have required a language rule in `resolve/`, which ARCHITECTURE §10
  forbids — so the alternative was violating a different principle.
- **F2's merge changed behaviour for 38 catalogs and moved zero tests** (OI-12).
  Brushes §10. Judged a coverage gap rather than a violation because the widening
  is a union of declarations already shipped elsewhere, and it is registered.
- **`roots` copies three wire columns off `endpoints`** (2Q close, defect 1).
  Brushes D01 §6's "no fact that was merely copied", which the table's own
  schema comment cites as its reason for carrying no trust columns. Judged NOT a
  violation on three grounds, recorded so the judgement can be overturned rather
  than forgotten: (1) §6's rule is about a claim that can DIVERGE, and these
  cannot — one pass writes both halves, from one read of `endpoints`, replacing
  the table whole, below every pass that writes any of the three; (2) an address
  is the row's own identity, while `resolution`/`evidence` are judgements about a
  different row, which is the distinction the schema comment draws; (3) the
  alternative — the renderer joining `roots` to `endpoints` — violates the
  ENFORCED "Egress is read-only" contract, so the choice was between a brush and
  a breach. The drift the rule warns about was real and is now measured:
  `roots.the-address-is-the-one-the-endpoint-row-ends-with`.
- **`## Traces` shipped a bounded document as its DEFAULT** (2Q close, defect 2;
  OI-30, now closed). Judged NOT a violation and instead §13.8's step 4 — *"if no
  existing principle covers it, the missing principle is the finding"*. The
  candidates were checked and none reached it: §8's *exclude only on proof* governs
  what is DERIVED, not what a rendering of derived rows chooses to draw; §8.1 rule 3
  requires a stated omission, and this one was stated three ways. Nothing written
  down said the default must be the complete form. GUIDELINES **§8.4** is that
  missing rule, and it ships with the audit list §8.3 requires — one live entry, the
  budget itself, closed the same day and its site deleted the day after with
  `render --brief`. If this judgement is ever overturned the consequence is §13.8
  step 3, not another correction: the rule now exists, and what enforces it is
  that there is no bound left in `## Traces` to flip — the guard that ratcheted the
  default went with the behaviour it pinned.

- **Stage 4 measured `microprofile-graphql`'s naming rule, found it WRONG, and shipped
  the wrong rule anyway** (`OI-5`). Brushes the cardinal sin directly: a wrong address
  keeps going out, now with a measurement saying so. Judged NOT a violation on three
  grounds, recorded so the judgement can be overturned rather than forgotten: (1) the
  defect is pre-existing and the pass neither introduced nor widened it — what changed is
  that it is measured, stated in `docs/COVERAGE.md` §5.4, and **asserted by a test**, so it
  can no longer be lost; (2) the exact rule is direction-dependent per annotation and
  `mapping.path_fallback` is one catalog-level word, so every available encoding makes a
  case that is right today newly wrong, which §8.1 rule 1 forbids in as many words; (3) the
  alternative of dropping `path_fallback` trades one wrong address for the silent loss of
  every correctly-named un-annotated operation, which is the second sin bought with the
  first. If this judgement is overturned the consequence is that `OI-5` becomes a blocker
  rather than a backlog row, not that a different approximation ships.
  **Discharged 2026-09-06** by the `annotation_driven` vocabulary pass: `OI-5` is closed,
  the wrong address no longer ships, and the grammar gap the judgement rested on is gone. The
  judgement is left standing rather than deleted, because what it argued — that raising a
  grammar gap beats encoding an approximation — is the reasoning the pass then acted on, and
  a register that erased it would lose the only record of why the defect was allowed to stand
  for a month. The count stays **0**.

### The §13.8 stop rule fired in Stage 4: THREE catalogs whose real rule the grammar cannot say

Recorded here rather than in an agent's head, because §13.8 says the third occurrence of an
error class is a diagnosis rather than a third correction. One dispatch found three, in three
different catalogs, all the same shape — **the framework's rule is known exactly and the
catalog vocabulary has no word for it**:

| # | issue | the rule | the word that is missing |
|---|---|---|---|
| 1 | `OI-5` | the un-named-operation fallback strips a bean-accessor prefix, and WHICH prefix depends on which annotation matched | `mapping.path_fallback` is one scalar per catalog; it would have to be per annotation |
| 2 | `OI-35` | the operation name may come from any of four OTHER annotations on the same method, in a fixed order | `mapping.path_from` names attributes on the MATCHED annotation only |
| 3 | `OI-36` | two listener annotations on one method are folded by javac into a container the framework reads | `annotation_driven` has no `container` word; `scheduled_work` has one, for this exact reason |

**The cause is one thing, not three.** `annotation_driven` is the style twenty-one catalogs
use, and its vocabulary grew a key at a time against whichever framework was in front of the
implementer. Each of the three above was reachable by adding one more key — and each was left
open instead, because §8.1 rule 1 forbids the approximation and adding a key mid-dispatch
would widen the engine every one of those twenty-one catalogs runs through, on one framework's
evidence. **The mechanism §13.8 asks for is a design pass over `annotation_driven`'s
vocabulary that takes all three at once**, with the three measurements above as its input;
`scheduled_work`'s `container` and `disabled` keys are the shape it would follow. Until then
the three rows stay open and none of them is fixed in isolation.

**The audit table the pass left behind is now CLOSED too, 2026-09-06, by CP-17.** That
report named four annotations whose repeatability *nothing had measured* — `@PulsarListener`,
`@SqsListener`, `@KafkaHandler`, `@RabbitHandler` — and called them measurement gaps rather
than grammar ones. All four are measured: **none of them is `@Repeatable`**, at any of the ten
versions read. Three of the four answers say the catalogs' silence was right and it is now a
claim rather than an absence of evidence; the fourth, `@PulsarListener`, turned out to have a
container the framework reads and the language never writes (`OI-38`), which is why the
prediction that it would be "the Kafka case" was worth refusing to encode. Two further defects
came out of the same reading and neither was on any backlog: `OI-39` (a whole inbound
annotation named nowhere) and `OI-40` (a class-level shape that did not exist when the comment
denying it was written).

**THE PASS RAN, 2026-09-06, and all three rows are CLOSED below.** Three words, designed
together and each naming the measurement that forces it —
`mapping.annotations[].container` (`OI-36`, CP-16), `mapping.path_from_siblings` (`OI-35`,
CP-15 rows 1-2 and the new row 6), and `mapping.annotations[].path_fallback` with the two
measured accessor words (`OI-5`, CP-15 rows 3-5). Every word is optional and inert while
absent, so the other seventeen `annotation_driven` catalogs derive byte-identically; the
design, what was rejected, and the §8.3 audit of which catalogs gained expressiveness are in
`.superpowers/sdd/2026-09-03-phase-2o-spring-surface/vocabulary-pass-report.md`, and the
vocabulary itself is D02 §2. **`OI-37` was in the pass's input and is NOT closed by it** —
its row says why, and the reason is a missing measurement rather than a missing word.

Severity: **Critical** = publishes a wrong row a reader would act on ·
**Major** = wrong under a realistic input, or a silent drop · **Minor** = stale
prose or a latent shape with no live consequence.

---

## Closed while listed under OPEN

*Every open entry that stood under this heading is a Plane item now (the map above); what remains closed here, kept as history.*

### OI-150 — the value walk does not cross a lambda's CAPTURE, so a value a lambda closes over is `external` · **CLOSED 2026-10-18**
**Major · entered 2026-10-18, measured on a probe module built from `ruoyi`'s own shape · `src/sextant/application/resolve/values.py::_Walk._parameter`**

A lambda's body is a synthetic method whose first parameters are the values it captured. The
facts record the capture — the `invokedynamic` site carries the captured values as arguments,
and the lambda entry of the argument grammar carries `captures: 2` — but `value_edges` emits
no `bound_to_parameter` edge for it, so `ValueIndex.callers` has **no entry at all** for a
lambda body's parameters and the walk answers `external`:

```java
putPathPrefix(prefixes, "/admin-api", "**.controller.admin.**", matcher);   // two Strings
...
private void putPathPrefix(Map<String, Predicate<Class<?>>> prefixes,
        String prefix, String pattern, AntPathMatcher matcher) {
    prefixes.put(prefix, clazz -> … && matcher.match(pattern, clazz.getPackage().getName()));
}                                        // `pattern` is CAPTURED — unresolved(external)
```

**Measured**, on a probe that differs from `fixtures/orders-pathprefixes` only in holding the
two strings as parameters rather than on an object:

```
prefix  (an argument of `put`, resolved through callers)  ->  /admin-api, /app-api
pattern (captured by the lambda)                          ->  unresolved(external)
```

so both controllers publish `/orders/{id}` and the two collapse into one path — exactly
`OI-148`'s symptom, one spelling to the side. `ruoyi` itself dodges it because its pattern
comes off a captured OBJECT (`api.getController()`), which resolves through the field and
`<init>` edges instead, and the fixture dodges it because `javac` inlines a `static final`
String into the lambda body.

**Real triggering input:** ordinary. Capturing a local or a parameter in a lambda is the most
common thing a lambda does; this is visible only where a catalog asks about a value inside
one.

**Why it is filed rather than fixed inside `OI-148`:** it is a WALK EDGE, the same shape of
work as the sixth edge (`2026-10-18-the-sixth-edge-design.md` — its own spec, its own
additivity proof, its own PR). The honest accounting is that §4's reader is complete for the
declarations it can see, and this is the seventh edge.

**Closes when** a `bound_to_parameter`-equivalent edge binds a lambda body's parameters to the
values the capture site hands it, and the probe above resolves both patterns. The `captures`
count on the lambda entry is already in the facts, so this is an edge-query and walk change
rather than an extractor one — to be confirmed by measuring, not assumed.

### OI-154 — a peer was published for a helper whose host ANOTHER caller supplies · **CLOSED 2026-10-19**
**Major · entered and closed 2026-10-19, found by review of `spec/discovery-peer-and-fluent` before it merged, measured on a probe and then on `fixtures/orders-discovery` · `src/sextant/application/resolve/shapes/call_urls.py::authority_of`, `src/sextant/application/resolve/values.py::_Walk._value`**

`authority_of`'s own docstring promised to refuse "several answers (several peers for one call
is not a peer)". It could not keep that promise, and the reason is worth stating exactly:
**both multiplicity checks ran AFTER the competing answers had already been removed.**

```java
private String fetch(URI host) {                        // the concat is HERE
    return restTemplate.getForObject(host + "/orders", String.class);
}
public String viaDiscovery() {
    return fetch(discoveryClient.getInstances("customers-service").get(0).getUri());
}
public String viaCallersHost(URI supplied) {            // nothing in the facts reads this
    return fetch(supplied);
}
```

| | published for `fetch` |
|---|---|
| `main` | peer NULL · `<host>/orders` · partial — true |
| the branch, as reviewed | peer **`customers-service`** · `/orders` · **resolved** |
| after this fix | peer NULL · `<host>/orders` · partial |

A parameter is one path per calling context, so operand 0 answered twice: `customers-service`
yielding an authority, and `external` from the unbound parameter. Then

1. the `preserves` filter in `_value` kept the pairs whose `yields` matched and **dropped the
   rest**, where the two arms beside it return all of `identified`; and
2. the peer question collected only the authority-yielding answers, so `len(answers) == 1`
   was true of a set it had just made singular.

Either layer alone hid the second path, so the fix is both: a path the entry cannot carry is
**replaced** with an unresolved answer rather than dropped, and the peer question **refuses
unless every path answers an authority and they all agree**.

**Two other routes to the same false fact, both measured on probes:** a field written once in
the constructor from a lookup and once by a `reconfigure(URI)` setter ("several writers are
several answers"), and a helper with two returns — `if (legacy) return
URI.create("http://legacy-gateway:8080");` then the lookup. All three now publish
`<host>/orders` with no peer. Guards
`arguments.a-PEER-is-refused-where-ANY-path-did-not-answer-one` and
`values.a-path-a-RENDERING-cannot-carry-is-replaced-never-dropped`, both pinned by
`test_a_host_another_caller_supplies_refuses_the_peer` on a fixture class added for it.

*The two-branch shape is an UNDER-report once refused, and deliberately so: one branch names
`legacy-gateway` and the other `customers-service`, and the honest row for a single peer
column is neither. Publishing one row per branch is a feature, entered as `OI-157`.*

### OI-167 — on Maven the header read sees only DIRECT declarations, and Spring Boot's starters put every type one hop behind · **CLOSED 2026-10-21**
**Major · entered and closed 2026-10-21 (spec `2026-10-21-maven-classpath-design.md`, rulings a/b/c) · `src/sextant/ingress/detect/maven.py` (`dependency_archives`), `extractor-jvm/.../TypeHeaders.java`**

**Closed by asking Maven itself** — `mvn -o dependency:build-classpath` once per analysis from
the reactor root, re-used while no POM is newer, the POM-declared set kept as a LABELLED
fallback (`dependency_source: declared`, with Maven's reason) where Maven cannot be asked. Not
by the resolver the entry below proposed: the detector's own comment calls that "a resolver,
not a parse", and a wrong archive here is a wrong hierarchy fact. **Measured through `analyze`
itself after the build:**

| module | before: headers / in no archive | after | dependency set |
|---|---|---|---|
| `spring-petclinic-genai-service` | 9 / 80 | **94 / 29** | Maven's, 286 coordinates |
| `spring-petclinic-rest` | 13 / 186 | **197 / 61** | Maven's, 150 |
| `yudao-module-system` | 0 / 445 | **335 / 176** | Maven's, 278 |
| `mall-admin` | — | 233 / 113 | **declared** — Maven refused offline: the dependency plugin version its POM pins is not in the local repository; `--allow-resolve` fetches it |
| `spring-petclinic-api-gateway` | — | 0 / 64 | **declared** — Maven refused offline on a TEST-scoped artifact `mvn compile` never fetched (spec §2, fact 1); same escape |

*Both fallbacks closed 2026-10-21: the field checker primes the classpath goal beside `mvn compile` (the one step it may reach the network from), and the default offline analysis then answers from the file — `mall-admin` 139 headers, `petclinic-api-gateway` 68, both `dependency_source: maven`. Nothing about `analyze` changed.*

The two fallbacks are the ruling working as ruled: the weaker set, named as such, in the
document's own coverage line. The "in no archive" that remains on Maven's answer is the
platform's own types, which the walk stops at on purpose. Both `@ControllerAdvice` rows now
produce on the field corpus, and the same file answers `resolve/base/dependencies.py`'s gate — on
`orders-service`, Spring Integration was on the compile classpath through `spring-cloud-stream`
and its catalog was SKIPPED for a month; it runs.

*The entry as written when it was opened:*


The `type_header` read (D00 §5) looks up every dependency type a module refers to in the
jars on its classpath. On Maven that classpath is built from `dependency_versions` — the
module's **direct** declarations — because the POM parse records direct declarations only
(the boundary `Data REST — a module whose build declares the framework only TRANSITIVELY`
already states for one catalog). A Spring Boot module declares `spring-boot-starter-web`, a
jar with no classes, and gets `spring-web`, `spring-context`, `spring-beans` as that starter's
transitives — none of which is on the list this reads.

**Measured, and it is the whole yield:**

| module | direct deps | jars on the classpath | headers read | unscanned owners |
|---|---|---|---|---|
| `spring-petclinic-genai-service` | 24 | 20 | **9** | 73 |
| `spring-petclinic-rest` | 25 | 25 | **13** | 234 |
| `yudao-module-system` | 1 (a sibling) | **0** | **0** | 2,146 |

So the mechanism works to the framework's rule where a type's jar is declared directly
(`fixtures/orders-advice` declares `spring-context` for exactly this reason, and says so),
and reaches almost nothing on the corpus it was built for — Maven-built Spring Boot — until
the classpath is the RESOLVED one. Gradle has no such gap: its init script reports
`compileClasspath`'s resolved artifacts with their files.

**Real triggering input:** every Maven module using a starter, which is every Spring Boot
module in the pinned corpora. **Not a false fact** — a type that is not found gets no fact and
the walk stops where it always did — but it caps the two `@ControllerAdvice` rows this read
closed at "true where declared directly".

**Closes by** resolving Maven's transitive closure from the local repository's own POMs
(`_local_repository_pom` already reads them for BOM imports): each direct dependency's POM
names its compile/runtime dependencies and `dependencyManagement`, and the walk is the one
Maven itself performs — scopes, `optional`, exclusions — which is why it is its own item and
not a line in this one. **Falsified by** `genai` reading headers for the Spring types its
handlers and clients name, and `yudao-module-system` reading more than zero.

### OI-169 — the exporter masks `endpoints.path` but ships `endpoint_metadata.path` verbatim · **CLOSED 2026-10-23**
**Re-rated Major and closed 2026-10-23** (branch `fix/peer-userinfo`): the entry understated it. `endpoint_metadata` carries OUTBOUND rows, and an outbound `path` may be a whole address, so an outbound call that sets a header shipped `https://svc:s3cret@…` in `endpoint_metadata.parquet` — a credential in the bundle, which by the standing ruling is never Minor. Its export now masks `path` by `REDACTED_ADDRESSES`, and its paths join the map; pinned by `redaction.endpoint-METADATA-and-CONDITIONS-mask-the-endpoints-path`. The `endpoint_conditions` half was closed by `conditional-beans` (below).

**Originally Minor · logged 2026-10-22 (final review of spec 2026-10-22-boundary-vocabulary-and-diff);
restated 2026-10-23 when `cov/conditional-beans` merged `main` ·
`src/sextant/storage/duckdb/export_queries.py::EXPORT_QUERIES`, `src/sextant/application/boundary/source.py`**

`export` passes `endpoints.path` (and `peer`) through the `REDACTED_ADDRESSES` map, while
`endpoint_metadata` and `endpoint_conditions` are exported whole, `path` included. Both are
tied to their endpoint by carrying its identity columns rather than a key, and the boundary
source joins them on `path` — so on a BUNDLE side, an endpoint whose path the redactor
changed (userinfo in a path, a value pattern matching it) carries the masked path while its
requirement and condition rows carry the verbatim one, and the join misses them: the
endpoint reads with no requirements and no conditions, and a diff against the workspace it
came from reports them removed.

**What happens today:** 0 such paths across 44 workspaces, measured by the whole-branch
review of `h/meridian` on 2026-10-22 (not re-measured when this entry was logged) — no inbound
path in that set is changed by masking, so nothing misses.

**Real triggering input:** an endpoint path the redactor rewrites, e.g. a `redact:` value
pattern a route segment matches, on a module with a requirement or a condition on that route.

**The `endpoint_conditions` half is closed** (no longer part of this entry): spec
2026-10-22-conditional-beans exports the `endpoint_conditions` view with `path` masked through
the same `REDACTED_ADDRESSES` map `endpoints.path` uses, so a bundle's condition rows join
their endpoint on the masked spelling. `endpoint_metadata.path` is still exported verbatim.

**Verify:** `grep -n '"endpoint_metadata": NAMED_QUERIES' src/sextant/storage/duckdb/export_queries.py`.
**Closes** when the exporter masks `endpoint_metadata.path` through the one
`REDACTED_ADDRESSES` map as well, so it stays spelled like `endpoints.path` in a bundle.

### OI-187 — an `@GrpcClient` on a constructor or method PARAMETER derived nothing · **CLOSED 2026-10-24**
**Major · logged and closed 2026-10-24 (task review of Quarkus gRPC) · `src/sextant/application/resolve/engines/injected_client.py::_matches`**

`io.quarkus.grpc.GrpcClient` targets FIELD and PARAMETER (CP-52 row 2); `injected_client` joined an
annotation to a declared FIELD's type only, so a parameter-position client hit the
`stub_type is None` branch and was skipped: no row, no gap, no question. Measured at the time: 0 of
the 4 `@GrpcClient` uses in `examples/quarkus-quickstarts` were parameters.

**Closed** the same day, once the entry's own check found the parameter annotations were already
recorded: the extractor writes them on the method signature's `parameters[].annotations` (D00 §5a),
beside the declared type. `injected_client` now reads an annotated parameter of a method or
constructor, joined to that parameter's declared type, through the same fence and identity read as a
field — one rule for every `injected_client` catalog, with no per-catalog switch. net.devh's
`@GrpcClient` targets PARAMETER too (`javap` on 3.1.0.RELEASE), so it gains the same read. Pinned by
`tests/application/test_grpc_quarkus.py` and `tests/application/test_injected_client.py`, guard
`injected_client.a-PARAMETER-is-an-injection-point`.

### OI-191 — `injected_client`'s fence was tripped by protoc's own nested classes · **CLOSED 2026-10-24**
**Critical by effect · logged and closed 2026-10-24 (Task 4 field measurement of spec `2026-10-24-quarkus-messaging-and-grpc`) · `src/sextant/application/resolve/engines/injected_client.py::_fenced_outer_classes`**

The fence withholds an injected stub's outbound row when the module implements the service,
judged by any `extends` edge into the stub's outer class. protoc-gen-grpc-java emits
`<Service>FileDescriptorSupplier` and `<Service>MethodDescriptorSupplier`, each extending
`<Service>BaseDescriptorSupplier`, inside every full-protobuf `<Service>Grpc`. Those edges fenced
the outer class by themselves.
- On `grpc-plain-text-quickstart`, `examples/GreeterGrpc#` was in the fenced set, and only those
  two edges reached it.
- On a copy of `fixtures/orders-quarkus`, giving its stand-in stub that pair made the
  `acme.pricing.Pricing` client row vanish, and no question was filed.

So every module that compiles its own `.proto` lost every resolved gRPC client row, net.devh and
Quarkus alike. A published stubs jar gave an unresolved row, so on real code no client row was
ever resolved.

**Closed** the same day. An edge whose subclass is nested in the same outer class as its target
fences nothing, and a module class extending `<Service>ImplBase` from outside it still fences.
Pinned by `test_the_generated_classs_own_nested_extends_edges_do_not_fence` and
`test_a_genuine_implementer_beside_the_generated_suppliers_is_still_fenced`
(`tests/application/test_injected_client.py`), and by
`test_a_quarkus_client_beside_protocs_own_generated_nesting_derives_its_row`
(`tests/application/test_grpc_quarkus.py`). Guard:
`injected_client.a-GENERATED-class-own-nesting-does-not-fence`.

### OI-193 — `supertype_derived` read a generated base's own declarations only, so no real gRPC handler matched · **CLOSED 2026-10-24**
**Major by effect · logged and closed 2026-10-24 (Task 4 task review of spec `2026-10-24-quarkus-messaging-and-grpc`) · `src/sextant/application/resolve/engines/supertype_derived.py::_matches`**

`overridden_public_methods` compared an implementer's methods with those its supertype DECLARES.
protoc-gen-grpc-java emits every handler as a default method on the nested
`<Service>Grpc$AsyncService` interface; `<Service>ImplBase implements BindableService,
AsyncService` and declares only `<init>` and `bindService`.
- Measured on `fixtures/grpc-probe` (1.62.2): the module derived only `grpc-schema`'s row for
  `sextant.grpcprobe.OrderService/GetOrder`, with handler NULL, and no `supertype_derived` row.
- Every real ImplBase service lost its handler (grpc-java, Spring gRPC, net.devh, Quarkus).
  Where `@GrpcService` was present, the corroboration also filed a false `service_identity`
  question.
- The unit tests and `fixtures/orders-quarkus`'s first stand-in both declared the handler on the
  base class, a shape protoc no longer emits, so they passed.

**Closed** the same day. A supertype's members are now what a subclass inherits: the methods it
declares plus those of every type above it, its superclasses and implemented interfaces,
transitively, default methods included (`_inherited_names`, D02 `overridden_public_methods`). It
is pinned on real protoc output by
`tests/e2e/test_grpc_java_inherited_handlers.py::test_an_rpc_inherited_from_the_generated_interface_names_its_handler`,
and on the rebuilt Quarkus stand-in by
`tests/e2e/test_grpc_quarkus_delivered.py::test_a_quarkus_grpc_service_derives_and_is_corroborated`.
Guard: `supertype_derived.a-supertypes-members-are-what-it-INHERITS`. `grpc-java.yml` is the only
`supertype_derived` catalog, so no other catalog's rows can move.

### OI-151 — an outbound row keeps its query string in `path`, where the inbound row records the same parameter as metadata · **CLOSED 2026-10-19**
**Major · entered 2026-10-18, measured on `spring-petclinic-microservices` and `apollo-portal` · `src/sextant/application/resolve/shapes/call_urls.py::url_of`, `src/sextant/application/resolve/passes/request_requirements.py`**

**Nothing is wrong at runtime, and the first version of this entry implied otherwise.** The
call succeeds: the server declares `@RequestParam("petId")` and the caller sends `?petId=…`,
which is the same contract from both ends. What disagrees is how Sextant RECORDS the two
ends.

| | `endpoints.path` | `endpoint_metadata` |
|---|---|---|
| `visits-service` serves | `/pets/visits` | `inbound, GET, /pets/visits, kind=param, name=petId, required` |
| `api-gateway` calls | `/pets/visits?petId={petId}` | *nothing* |

So the two rows cannot be compared on the address, and the linking tier (`GAP-2`) would miss
a link that is exact in the code. A reader diffing the two columns sees a mismatch that is
not one.

`apollo-portal` carries the same shape at `partial`: `POST {}?env={env}`.

**Not caused by the constant work that exposed it** — `{}?env={env}` predates it; what
changed is that the first fully RESOLVED row of this shape now exists, which is how the
disagreement became visible.

**It needs no ruling, which the first version of this entry got wrong too.** The model
already has the right home and the inbound half already uses it: `endpoint_metadata` carries
`kind=param` rows — 299 of them across the corpora — and its `direction` column is written
`inbound` every time, because nothing outbound writes one. The outbound side should do what
the inbound side does: `path` without the query, plus one `param` row per query parameter,
`value` NULL where the value is a runtime expression exactly as a declared `@RequestParam`
records none.

**Real triggering input:** ordinary — any client that passes a query parameter in the URI
template, which is how `RestTemplate` and `WebClient` are normally used.

**Closes when** `/pets/visits?petId={petId}` publishes as `/pets/visits` plus an outbound
`param` row named `petId`, the two sides compare equal on the address, and `apollo-portal`'s
`{}?env={env}` does the same.

> **CLOSED 2026-10-19.** Measured on the pinned commits, both sides read from the workspace:
>
> | | row | entry |
> |---|---|---|
> | `api-gateway` calls | `GET /pets/visits` · peer `visits-service` · resolved | `outbound, query, petId, value NULL, unresolved` |
> | `visits-service` serves | `GET /pets/visits` · resolved | `inbound, param, petId, value NULL, resolved, required` |
>
> The addresses the two modules share went from none to `{('GET', '/pets/visits')}`.
> `apollo-portal`'s row is `POST <host>` with one `query` entry named `env`. Both pins were
> re-recorded; the other four are unchanged.
>
> **One deviation from this entry's own prediction, and it is deliberate: `kind` is `query`,
> not `param`.** The looser word has a stated rule — "`param` only for the two APIs that
> cannot tell the query string from a form body" (`@RequestParam`, `params=`, the Servlet's
> `getParameter`) — and an outbound URI template is not one of them: `?petId={petId}` is the
> query string and nothing else, so writing `param` would say LESS than the class file does.
> **The consequence lands on `M06`:** the two sides do not compare equal on `kind` alone, and
> a client's `query` SATISFIES a server's `param` because `param` is the union of query and
> form. That is a matching rule for the stitcher, recorded here and in `GAP-2` rather than
> paid for with a looser column.
>
> **Three refusals, each leaving the query ON the path** rather than guessing — stripping a
> query this cannot describe would delete evidence the row had: a parameter whose NAME
> carries a hole or a `${…}`, one written with no `=` at all (`?debug` states a parameter
> with no value, and neither `resolved` with a NULL value nor `unresolved` says that — no
> corpus or fixture carries one, so the word is not invented), and an empty name.
>
> **It made `single_call` a FOURTH origin writing `endpoint_metadata`**, which
> `test_every_origin_writing_endpoint_metadata_holds_a_redactor` caught: the first draft
> built the row in a shared helper that held the only redactor, so the engine would have
> written values it never read and the rule would have been vacuous for the next origin. The
> address rule is shared and each engine builds and masks its own row — which is what both
> already did for every other row they write. `?token=sk-live-…` is pinned in both fixtures.
>
> Guards `arguments.a-QUERY-STRING-is-not-part-of-the-address` and
> `arguments.a-QUERY-parameters-value-is-masked-by-its-own-name`.

### OI-148 — a configured path prefix is never applied, so every path in a module can be wrong · **CLOSED 2026-10-18, both halves**
**Major · entered 2026-10-18, measured on `ruoyi-vue-pro` and on the PINNED `spring-petclinic-rest` · `src/sextant/application/resolve/engines/annotation_driven.py`**

Three spellings of one gap. An inbound path is read from annotations alone, and a prefix the
framework prepends at runtime is never added:

| spelling | evidence | where it is live |
|---|---|---|
| `server.servlet.context-path` | **pure configuration, one line** | `spring-petclinic-rest`, a PINNED corpus: `application.properties` sets `/petclinic/` and all **44** pinned routes lack it |
| `spring.mvc.servlet.path`, `spring.webflux.base-path` | pure configuration | not yet seen in the corpus |
| `management.endpoints.web.base-path` | pure configuration | already a stated boundary (COVERAGE §5.1, CP-5 rows 7-8) |
| `RequestMappingHandlerMapping.setPathPrefixes` | a Spring MVC API, values from configuration, predicate in application code | `ruoyi-vue-pro`: **all 480** inbound rows across three modules |

**What the document says versus what the app serves.** `/system/user/page` against
`/admin-api/system/user/page`. Worse than incomplete: ruoyi's admin and app controllers both
map `/system/tenant/get-by-website`, distinguished ONLY by their prefixes, so the two collapse
into one path in the document and a reader sees one endpoint where two exist.

**The cause is one boundary already written down** — `annotation_driven` never reads
`resolved_config` (COVERAGE §5.1 states it for Actuator's base path and §9 restates it as
per-ENGINE). The first three rows above need nothing but that read. The fourth needs a ruling:
the prefix VALUES are configuration, but which classes receive which prefix is a lambda over
package names (`clazz.getPackage().getName()` matched against `**.controller.admin.**` from
config), and evaluating it is business logic. The honest stop for that one may be to STATE the
prefix in the gaps section rather than publish a path nobody serves.

**Real triggering input:** ordinary, and a pinned corpus already carries it.

*The INBOUND half of the family `OI-111` holds the other half of: there, a gateway's
`StripPrefix`/`PrefixPath` filters change the path sent UPSTREAM while the outbound row carries
the `uri` verbatim. Same shape — a path the framework transforms and the document publishes
untransformed — in the other direction, by another mechanism, and neither fix is the other's.
Filed apart deliberately, cross-referenced so a reader costing "paths we publish wrong" finds
both.*

**Verify:** `grep context-path examples/spring-petclinic-rest/src/main/resources/application.properties`
against `scripts/field-expectations/spring-petclinic-rest.json`'s `routes.inbound`.

**Closes when** a `context-path`-setting module publishes its paths with the prefix, the pin
moves with it, and `ruoyi-vue-pro`'s own prefix is either applied or named as a gap.

> **THE CONFIGURATION HALF IS BUILT (2026-10-18)**, spec
> `2026-10-18-configured-path-prefixes-design.md`.
>
> `catalogs/server-models/spring-boot.yml` declares the keys with the framework and version
> range they were measured on (CP-38, from Boot's own
> `META-INF/spring-configuration-metadata.json` at 2.7.18, 3.5.14 and 4.1.1), and
> `resolve/passes/path_prefix.py` applies them to every inbound row of the protocols the entry
> names — one pass, so a catalog written later is covered without knowing anything about it.
> It runs immediately after `derive_endpoints` and before `record_roots`,
> `record_routing_conflicts` and `record_self_exchange`, which key on the address.
>
> **Measured: `spring-petclinic-rest` publishes all 44 inbound rows under `/petclinic`**,
> where all 44 lacked it. The pin moved in the same commit, reviewed by `OI-32`'s procedure
> and asserted rather than eyeballed: 44 rows before and after, and **every change is the
> prefix alone** — no route gained, lost or otherwise altered.
>
> **What it refuses, which is the half that could have published a wrong address.** A key
> whose environments DISAGREE is refused outright and the row keeps the path it had, because
> choosing one environment's value publishes an address the others do not serve; a module
> whose framework version is outside the measured range takes no prefix (guard
> `path_prefix.a-version-outside-the-measured-range-takes-no-prefix`); `websocket` is not in
> the shipped protocol list, because a handshake path is *probably* under the context path
> and probably is not a measurement.
>
> **`setPathPrefixes` IS BUILT TOO (2026-10-18)**, §4 of the same spec, once the walk's sixth
> edge landed and `getAdminApi()` → the field → the constructor that wrote it began to resolve.
>
> `class_path_prefixes` in `catalogs/server-models/spring-boot.yml` names five framework
> symbols and `resolve/passes/path_prefix.py` reads them: the installer call is the gate, each
> `Map#put` whose second argument is a lambda is an entry, the prefix is that site's argument 0
> and the pattern is the `AntPathMatcher#match` argument inside the lambda body. What makes it
> a READING rather than a guess is the discriminator — `match`'s second argument must come
> from `Package#getName` on `Class#getPackage`, so a map of strings to predicates that is about
> anything else contributes nothing (guard
> `path_prefix.a-package-predicate-is-what-identifies-a-declaration`).
>
> **Measured on `ruoyi-vue-pro`, the three built modules, 480 inbound rows: 472 now carry the
> prefix the app serves them under** — 466 `/admin-api`, 6 `/app-api` — and the 8 that do not
> are `yudao-server`'s own `DefaultController`, whose package (`…server.controller`) matches
> neither pattern and which the app genuinely serves unprefixed. Every row was `/system/...`
> before. `spring-petclinic-rest` and the other five field pins are unchanged.
>
> **One correction to the spec, declared rather than quietly made (GUIDELINES §1.1).** §4 said
> the prefix and its pattern pair *by the site*, on the reasoning that "each `put` is its own
> site". Measured, that is false for the corpus the whole item exists for: ruoyi has ONE `put`
> site, inside a `putPathPrefix` helper called once per API group, so the walk answers both
> prefixes AND both patterns there and pairing by site is a cross product — two of its four
> pairings would serve a package family under another family's prefix. They are paired BY PATH
> instead, through a new `values.resolve_positions`, which is `resolve_site`'s several-sites
> case: both values leave through the same context (the two `new Api(…)` sites in
> `WebProperties#<init>`) and a pair that chose differently there is refused. That is the
> spec's own stated requirement — *"two entries cannot cross"* — met by a mechanism the spec's
> premise did not need to be right about. Pinned by the e2e fixture, whose four controllers
> cover both shapes, and by guard
> `path_prefix.a-prefix-pairs-with-the-pattern-on-ITS-OWN-path`.
>
> **Three wrong rows were reachable from ordinary Java in the first build of this, all three
> found by review on probe modules and all three fixed before the commit.** Each is now a
> conjunct with its own guard and its own controller in the fixture asserting the path it
> keeps:
>
> | what published a wrong address | the row it published | what refuses it now |
> |---|---|---|
> | a map of the same shape handed to NOBODY (`auditCategories()`) | `GET /AUDIT/audit-logs/{id}`, and the same path into `roots` | an entry counts only where the map it writes into is the map an installer receives, compared by the object's ORIGIN — `_origins`, which follows a return into its callee and a parameter to its callers, because `ruoyi`'s `put` is two frames away from its installer |
> | a prefix that is a placeholder | `${api.ext-prefix}/ext/{id}` — not even path-shaped | a prefix must be path-shaped; Spring resolves the key through `embeddedValueResolver` first, so an unresolved one is refused |
> | a functional route whose class merely SITS in a prefixed package | `GET /admin-api/fn/items`, where `RouterFunctionMapping` has no prefixes at all | the predicate's OTHER conjunct, `clazz.isAnnotationPresent(RestController.class)`, read off the lambda and required of the handler's class |
>
> Two under-reports came with them, both ordinary Java and both fixed: a map variable declared
> as `LinkedHashMap` rather than `Map` (javac emits `LinkedHashMap.put`, so the entry is now
> matched on the method name with the identity join doing the identifying), and
> `class MyMapping extends RequestMappingHandlerMapping` (the gate now resolves a subclass
> through the module's own hierarchy). The reactive stack's own `RequestMappingHandlerMapping`
> is declared beside the servlet one for the same reason.
>
> **What §4 still will not do:** read a predicate that tests no annotation at all (what it
> means is "every handler this mapping serves", which is not a set these facts can name), and
> settle a package two patterns claim — the framework applies the first entry of a
> `LinkedHashMap` and the facts do not record that order, so the row keeps the path it had.
> A pattern or prefix a lambda CAPTURES is `OI-150`.

### OI-144 — `fluent` takes a whole assembled address or nothing, where `single_call` now takes the half it read · **CLOSED 2026-10-19**
**Major · raised from Minor on measurement (the row is DROPPED, not degraded) · entered 2026-10-18 while implementing spec 2026-10-18 · `src/sextant/application/resolve/engines/fluent.py::_url_argument`**

Spec 2026-10-18 gave `single_call` and `url_of` a third answer for an assembled address:
where the walk read part of it, the row publishes the part it read at `partial`
(`{}/services/admin`). `fluent`'s concat arm asks the same walk one commit earlier and
still takes only a WHOLE literal:

```python
settled = [literal for _, literal, resolution in assembled if resolution == "resolved" and literal]
return {"kind": "string", "value": settled[0]} if len(settled) == 1 else argument
```

So `WebClient.create().uri(host + "/owners/{id}")` publishes `path` NULL where the same
assembly through `restTemplate.exchange` now publishes `/owners/{id}`. **Two engines, two
answers about one piece of evidence** — which is the disease the walk was built to end
(spec 2026-09-22 §0a).

**Why it was NOT widened in the same change, stated rather than quietly skipped.** `fluent`
composes `base + path` and reads both halves with `string_value`, so carrying an expression
through means deciding what a partly-known base composed with a known path IS — three new
cases (expression base, expression path, both) in a function the spec did not design.

**Re-measured 2026-10-18, and it is worse than this entry said: the row is DROPPED, not
degraded.** One address through the two engines:

```java
restTemplate.getForObject("http://customers-service/owners/" + ownerId + "/pets", …);  // single_call
builder.build().get().uri("http://customers-service/owners/" + ownerId + "/pets");      // fluent
```
```
single_call:  path='/owners/{ownerId}/pets'  peer='customers-service'  partial
fluent:       path=NULL                      peer=NULL                unresolved
```

`customers-service` and the path pattern are both in the facts, and the fluent row publishes
neither. That is three of `spring-petclinic-microservices`'s four genai calls. The
cross-engine lesson of `OI-143` is to carry the QUESTION across engines, and this is it
carried, with its answer deferred rather than guessed.

**Real triggering input:** any fluent client whose address is assembled from a value and a
literal.

> **CLOSED 2026-10-19, and it was the READER rather than the walk.** Two one-line causes, each
> measured on `fixtures/orders-fluentaddress`, where one address is written once through each
> engine:
>
> 1. the assembled-address arm asked `channel_of_answer`, which refuses a template **on
>    purpose** — a broker resolves a destination it is GIVEN and half of one is not a
>    destination — where an HTTP address has the url reader for exactly this case. It now asks
>    `_assembled_text`, which hands back the template VERBATIM: passing `url_of_answer`'s own
>    output back in split the address twice and published nothing, which is why that reader
>    exists rather than reusing the other;
> 2. the row then recomputed `resolved`/`unresolved` from the address, throwing away `partial`
>    even when the reader answered it. It now carries the address's own word, which is
>    `single_call`'s rule verbatim (spec 2026-10-18 §5).
>
> **Measured on a PINNED corpus:** `petclinic-genai-service`'s three blank outbound rows now
> carry their paths —
>
> | | before | after this cause | after `OI-138` cause 3 |
> |---|---|---|---|
> | genai → customers | `GET (unresolved)`, `POST (unresolved)` ×2 | `GET <host>/owners`, `POST <host>/owners`, `POST <host>/owners/{ownerId}/pets` | `GET customers-service /owners`, `POST customers-service /owners`, `POST customers-service /owners/{ownerId}/pets` |
>
> — and the expectation was re-recorded. The other five pins are unchanged, which is the thing
> to check for a change inside an engine every fluent catalog shares.
>
> **The third column is a SECOND cause, closed in the next commit on the same branch**, and
> the middle column is what this one is worth on its own: the path, with the host still
> unread. `OI-138` cause 3 then read the host's service NAME out of
> `discoveryClient.getInstances("customers-service")…getUri()`, so the rows now name the peer
> too. Guard `fluent.an-assembled-address-is-read-with-the-URL-reader`.

### OI-145 — three field pins fail on `terminal_kinds`, and have since a terminal kind landed · **CLOSED 2026-10-18**
**Minor · entered 2026-10-18, found while running the field check for spec 2026-10-18 · `scripts/field-expectations/{jhipster-sample-app,mall-admin,spring-petclinic-rest}.json`**

`scripts/field_check.py` fails on three of its six pins, each the same way:

```
jhipster-sample-app  expected {'persistence/database': 70, 'unresolved': 1071}
                     got      {'persistence/database': 70, 'throws': 40, 'unresolved': 1071}
```

`mall-admin` gains `'throws': 242` and `spring-petclinic-rest` `'throws': 15`. **Endpoint
counts and route sets agree on all six** — only the terminal classification moved.

**It is a stale pin, not a regression.** `throws` became a terminal kind in `211ac499`
(2026-09-12, G-74) and these three pins were never re-recorded against it. Verified by
running the check at `HEAD` with the branch's own changes stashed: byte-identical failure.

**Why it matters, and `OI-32` already argued it.** That entry is the same situation on the
same corpus — `spring-petclinic-rest`'s pinned ROUTES, stale through the whole of 2O — and it
states the cost: *"a suite that is known-red is a suite nobody reads: the next real regression
in these two repositories lands in a check that was already failing, and looks identical to
this."* Written 2026-09-06, closed 2026-09-07, and re-derived here from scratch on 2026-10-18
instead of cited, which is what a duplicate costs even when the instances differ. The instance
IS different — `OI-32` was route spellings after an identity migration, this is
`terminal_kinds` after a terminal kind landed — and the ruling is the same one.

**Real triggering input:** running `scripts/field_check.py`, which is how the pins exist.

**Fix: `OI-32`'s procedure, applied to `terminal_kinds`.** Re-record on the three pins against
current `main`, in a commit that says what moved and why — `field_check.py` calls refreshing a
pin *"a deliberate, reviewed act"*, and `OI-32` is the worked example of doing it properly:
someone looked at the rows, agreed the new values were right, and recorded that they had.

**CLOSED 2026-10-18. The rows were looked at; here is what was seen.**

**Nothing was reclassified — `throws` is purely additive.** Every count these pins already
recorded is identical today, which is the measurement that separates "the corpus gained a kind"
from "a rule stopped matching and its rows fell into `unresolved`":

| pin | unchanged | added |
|---|---|---|
| `jhipster-sample-app` | `persistence/database` 70, `unresolved` 1071 | `throws` **40** |
| `mall-admin` | `persistence/cache` 41, `persistence/database` 199, `unresolved` 5112 | `throws` **242** |
| `spring-petclinic-rest` | `persistence/database` 102, `unresolved` 1972 | `throws` **15** |

*The re-recording script asserts both halves rather than trusting the eye: each prior count must
match, and `throws` must be the only new key.*

**Spot-checked against the upstream source, and each is a real throw exit:**

* `BankAccountResource#updateBankAccount` — 3 terminals, 3 explicit
  `throw new BadRequestAlertException(…)` (lines 80, 83, 87); `partialUpdateBankAccount` the
  same three (114, 117, 121).
* `GeneratedCriteria#addCriterion` — **228** of `mall-admin`'s 242, one per MyBatis-generated
  `*Example` class, each `throw new RuntimeException("Value for condition cannot be null")`.
* `JdbcOwnerRepositoryImpl#findById` — `throw new ObjectRetrievalFailureException(…)` in the
  `EmptyResultDataAccessException` catch; `EntityUtils#getById` — the trailing `throw` after
  its loop.
* `CallMonitoringAspect#invoke` — 3 terminals and **no `throw` in the source**: the method is
  `try { return joinPoint.proceed(); } finally { … synchronized … }`, which javac compiles to
  handler code ending in `athrow`. A true "this trace exits by throwing" and worth naming,
  because the kind holds two shapes — a source `throw` and a compiler-generated rethrow — and
  a reader counting `throws` against source statements will not find them all.

**Cause, for the record:** `throws` became a terminal kind in `211ac499` (2026-09-12, `G-74`),
and nothing re-recorded the pins. Five weeks of red.

**All six pins pass**, which is the first time the field check has been green since
`apollo-portal` joined it.

### OI-143 — a project's own HTTP client wrapper derives nothing, and it is the dominant real shape · **CLOSED 2026-10-21**
**Major · entered 2026-10-18, measured on `apolloconfig/apollo` (530 non-test Java files, 8 modules, commit `ea35677`) · `src/sextant/application/resolve/values.py::_joined`**

> **CLOSED 2026-10-21 — the fifth cause, by the design the user ruled "take your partial
> approach"** (spec `docs/superpowers/specs/2026-10-21-merged-values-design.md`). The
> extractor writes a merged value's CANDIDATES (capability 9.19) instead of a sourceless
> `unresolved`; the walk resolves a merge whose candidates share a ROOT — `x` beside a call
> on `x`, read off two facts and never off what the call does — to `x`'s answers marked
> inexact, published at `partial`; a merge with no root stays `unresolved`, ruling 1
> unchanged. No `substring` entry anywhere: the user refused one parser per string
> manipulation, and the rule never asks what `f` is. Found on the way: the wrapper hands the
> VERB through as a parameter too, so `single_call` now reads it from the same walked
> binding as the path.
>
> **Measured through `analyze` on `apollo-portal` at `ea35677`:** the two addressless
> wrapper rows are **68 rows at `partial`, every one with its verb** — GET 39, POST 14,
> DELETE 8, PUT 7; 65 distinct verb + path pairs — against 68 call sites in the module's
> main sources. The falsifier this entry set ("publishing the 64 call sites' own paths") is
> met, at this commit's 68. `partial`, not `resolved`, on purpose: the authority is a
> discovered service (decision 6 stands) and what `substring` did to the path was never
> read — the row carries each caller's literal as written. The field pin
> (`apollo-portal.json`) moved 10 → 69 outbound rows with this cause beside it.


**The inbound half works on real production code and the outbound half does not.** Measured
across Apollo's four code-bearing modules:

| | rows | resolved |
|---|---|---|
| inbound | **411** | **411 — all of them** |
| outbound | 8 | **0** |

Apollo makes **64** outgoing HTTP calls whose verb AND path are both written at the call
site:

```java
restTemplate.get(env, "apps/{appId}/clusters/{clusterName}/namespaces", ...)
restTemplate.post(env, "apps", app, AppDTO.class)
restTemplate.delete(env, "/apps/{appId}?operator={operator}", appId, operator)
```

64 call sites, 64 distinct verb+path pairs. **None derives a row.** The eight rows that DO
derive point at the wrapper's own internals — `RetryableRestTemplate#doExecute`,
`#exchangeGet` — each with `path` NULL. So the document says this module makes eight calls
to unknown destinations, when it makes 64 to known paths.

**The shape, and why it is not a catalog problem.** `restTemplate` here is not Spring's — it
is Apollo's own `RetryableRestTemplate`, injected through an abstract `API` base class. A
framework catalog cannot name it: it is application code, one project's abstraction. Sextant
catalogs frameworks.

**But the facts are all there, and the blocker is one deferral of mine.** The wrapper funnels
every call into:

```java
restTemplate.exchange(parseHost(service) + path, method, entity, responseType, uriVariables)
```

a concatenation whose `path` operand is a PARAMETER tracing back to those 64 literals
(`bound_to_parameter`, which the walk crosses) and whose host operand is a discovered
service address. `_joined` refuses it, by this rule written into it on 2026-10-17:

> *"an operand that is not exactly one answer — several enumerable answers are several
> possible addresses, and one row per combination is ruling 1's multiplicity rule applied
> across operands. That product is deliberately NOT built here: it needs a path-merge across
> operands that disagree, **nothing in the 27 measured corpora reaches it**, and carrying the
> template under-reports rather than inventing."*

**"Nothing in the 27 measured corpora reaches it" was true and misleading.** The first real
production codebase tried after that sentence was written reaches it 64 times. The corpora
were fixtures plus three field pins that are inbound-only (`OI-138`) — a set that could not
contain the shape, so measuring it said nothing about how rare the shape is. *The lesson is
about the denominator, not the deferral: "nothing in the corpus does X" is a statement about
the corpus whenever the corpus was not chosen to contain X.*

**What happens today:** any project with its own HTTP client wrapper — a very common
structure, and the one Apollo, and most codebases of that size, actually use — publishes its
real outgoing calls nowhere.

**Real triggering input:** ordinary. The thinner the wrapper, the more total the loss.

**Verify:**
```
git clone --depth 1 https://github.com/apolloconfig/apollo.git examples/apollo
cd examples/apollo && mvn -q -B -DskipTests compile
.venv/bin/sextant module analyze examples/apollo/apollo-portal
```
**WHY IT WAS MISSED, which is four parts and the first is the one that stings.** Measured
by probing each in turn on this module:

1. **`single_call` asks the walk only where a catalog declares `channel_via`**
   (`elif "channel_via" in method:`). `spring-resttemplate`'s `exchange` row declares
   `url_arg`, so the walk is never consulted and `url_of` sees a `concat` and gives up.
   **The identical hole was found and fixed in `fluent` on 2026-10-17**, with the reasoning
   written into that file — *"An ASSEMBLED address is not a hop, so it needs no `url_via`"* —
   and the question was never carried to the other two engines. One engine fixed, three
   engines affected, and the argument was already in hand.
2. **`_joined` is all-or-nothing.** The template here is `{}{}` — `parseHost(service) +
   path`, two holes and no literal text. One hole never resolves, so nothing is filled even
   though the other hole is known 64 ways.
3. **Multiplicity across operands was deferred** on "nothing in the 27 measured corpora
   reaches it" — a corpus that could not contain the shape (see above).
4. **An expression address is unpublishable by this engine.** `url_of` requires a plain
   string; `fluent._address_of` publishes a `${…}` expression as a path with `peer` NULL and
   `single_call` has no equivalent. `Resolution.PARTIAL` exists in the closed set and is
   what a half-known address should carry.
5. **A local REASSIGNED between the literal and the call reaches the call as a merge of two
   producers, and no edge follows a merge.** Found by fixing 1–4 and measuring, not by
   reading. It is what still blocks the 64, and it is below the walk — see the block at the
   end of this entry.

*A probe confirmed 2 and 3 alone are not enough: partial fill plus the product, applied
without 1 and 4, left the module at 8 rows and 0 paths — because the walk is not asked and
the answer could not be published if it were. Measured, then reverted.*

**ALL FOUR ARE FIXED, AND IT DOES NOT CLOSE** (spec
`docs/superpowers/specs/2026-10-18-partly-known-addresses-design.md`, 2026-10-18). The
sentence above said *"closes with all four"*; implementing them found a FIFTH cause nobody
had looked for, measured on the same module:

```java
private <T> T execute(HttpMethod method, Env env, String path, …) {
  if (path.startsWith("/")) {
    path = path.substring(1);        // ← reassigned, so the call sees a MERGE
  }
  …
  doExecute(method, extraHeaders, serviceDTO, path, request, responseType, uriVariables);
```

`path` is reassigned one frame above the concat, so the fact for that argument is a bare
`{kind: unresolved}` with **no `source` at all** — one of two producers, and no edge to
follow. The crossing reaches `execute` and stops. **The 64 rows are still not derived.**

**What the four causes DID move, measured on `apollo-portal` before and after on the same
commit:**

| | rows | carrying a path |
|---|---|---|
| before | 8 | **0** |
| after | 10 | **8, at `partial`** |

The eight are real addresses the source states and the document never showed:
`{}/health`, `{}/services/admin`, `{}/services/config`, `{}?env={env}` — each a
`parseHost(service) + "/literal"` whose host is a discovered service. Two rows
(`doExecute`, `exchangeGet`) stay addressless, and they are the 64's funnel. The count rises
by two because `PortalManagementController#getServerAddress` and
`SystemInfoController#getServerAddress` each make TWO calls that were indistinguishable
while both paths were NULL.

**What closing now needs** — one of two pieces of work, neither designed:

* the extractor reporting a merge's CANDIDATES rather than collapsing them to
  `{kind: unresolved}`; or
* a transform model that knows `String#substring` returns a substring of its receiver,
  which is `OI-142`'s identity-versus-rendering question in another form.

Guessing either from here publishes a wrong address at `resolved`, which is the one failure
this work risks. **Falsified by** `apollo-portal` publishing the 64 call sites' own paths.

> **STILL OPEN, re-measured 2026-10-19, and the parenthetical remnant is the only part that
> closed.** The mirror this entry left standing — *"`fluent`'s concat arm still takes only a
> WHOLE literal, so a fluent chain whose assembled address is partly known publishes `path`
> NULL"* — closed as `OI-144`. That is a cross-engine fix and not this entry's own subject.
>
> **The 64 are still not derived.** `apollo-portal` publishes ten outbound rows, and reading
> their callers says exactly which ten they are:
>
> | rows | caller | published |
> |---|---|---|
> | 8 | `SystemInfoController`, `PortalManagementController`, `AdminServiceAddressLocator`, `ConfigReleaseWebhookNotifier` | `<host>/health`, `<host>/services/admin`, `<host>/services/config`, `<host>?env={env}` — at `partial` |
> | 2 | `RetryableRestTemplate#exchangeGet`, `#doExecute` | `path` NULL, `unresolved` |
>
> The eight are calls a controller makes on `restTemplate` DIRECTLY. The two addressless rows
> are the wrapper, and they are the 64's funnel — which is what this entry said when it was
> written and is still what blocks it. So the eight pathful rows are evidence that `partial`
> works, not that this closed; counting them as the 64 would be reading the row total instead
> of the callers.
>
> *Checked because the remnant's closure made the entry look closable. It is not.*

*A mirror left standing, named rather than quietly widened: `fluent`'s concat arm still
takes only a WHOLE literal (`_url_argument`, `len(settled) == 1`), so a fluent chain whose
assembled address is partly known publishes `path` NULL where `single_call` now publishes
the half it read. It needs `_url_argument` to carry an expression through the `base`
composition, which this spec did not design — `OI-144`.*

*Carried across in passing, since it was the same cross-engine miss in the same file pair:
`interface_implementation` and `single_call` were still calling `value_index` rather than the
shared `cached_value_index` that `fluent` got on 2026-10-17. **Measured, and it buys nothing
worth naming** — 0.05s on `mall-admin`, 0.02s on `apollo-portal`, because one already folded
lazily once per run and the other only fires for catalogs that reach the walk. Kept for
consistency, and recorded as no speed-up rather than claimed as one.*

### OI-142 — a service name five calls back resolves; publishing it as a PEER does not · **CLOSED 2026-10-19**
**Minor · entered 2026-10-17, HALF BUILT the same day · `src/sextant/catalogs/value-models/spring-cloud.yml`, `src/sextant/application/resolve/values.py`, probe `scripts/probes/cp36_discovery_client.md`**

> **The grammar half is built and measured. The publishing half is not, and it needs
> ruling 2's plumbing rather than more identity work.**
>
> **What shipped.** `identified_by` gained a third form, `from_receiver: true` — "my
> result stands for whatever my RECEIVER stands for" — because `arg` could not express
> it: `List.get(int)`'s argument is an index and `ServiceInstance.getUri()` takes nothing
> (CP-36 rows 1 and 3). Three entries declare the chain, and
> `values._through_receiver` resolves it.
>
> **What makes an entry on a JDK accessor safe, measured rather than argued.** The
> user's point of 2026-10-17: every instance of a service IS that service, so element
> access preserves the identity. The gate is the walk's own multiplicity — a
> SINGLE-VALUED identity resolves to one answer and propagates; an ENUMERATING one
> (`all_strings`) resolves to several and is refused, because an element of a collection
> identified as many things is one of them and which one is unknowable. Over the shipped
> table of 23 entries: three are enumerating and all three are topic lists (`List.of`,
> `Arrays.asList`, `Subscriptions.topics`), and of the twenty single-valued ones exactly
> one produces a collection — `Collections.singletonList` at `arg: 0`, where
> `singletonList("x").get(0)` IS `x`. The gate is therefore the exact line between the
> entries that must not propagate and every other entry. Guard
> `values.an-enumerating-identity-is-not-preserved-through-a-receiver` kills on it.
>
> **PROVEN end to end, by a throwaway entry that was measured and reverted.** With one
> more identity — `java.lang.String#valueOf` at `arg: 0`, which javac inserts around a
> non-String concat operand — the chain resolves **five hops**:
>
> ```
> uri(concat "{}/owners")  ->  makeConcatWithConstants  ->  String.valueOf
>   ->  getCustomerServiceUri()  ->  getUri()  ->  get(0)  ->  getInstances("customers-service")
> ```
>
> and answers `customers-service/owners`.
>
> **And that is why it is not shipped.** `customers-service` is a service NAME, not a
> host with a scheme, so joining it into the template produces a string `split_url` reads
> as a relative path: `peer` stays NULL and the path column carries both halves. The row
> would be more informative than today's NULL and still miss the arrow, which is the
> thing the document is for.
>
> **What remains is ruling 2, and it cannot be inferred from the string.** The user
> granted "peer and path from separate evidence" for exactly this case. The engine would
> need to know that the resolved operand MEANS a peer — and no shape test can tell it:
> `basePath + "/orders"` where `basePath = "/api/v1"` has the same shape and `/api/v1` is
> not a peer. `role` is not the hook either: it says WHICH PART of a composite value an
> argument is (`new ProducerRecord(topic, …, payload)`), not what the value means to a
> consumer, and `_identity_matches` skips roled entries by design.
>
> **THE AUTHORITY WORD IS NOW BUILT TOO** (`yields: authority`, 2026-10-17): an identity
> entry declares what KIND of thing it yields, the answer carries it through every hop, and
> a join whose hole yields an authority is written scheme-relative — `//customers-service/owners`,
> RFC 3986 §4.2, a real URI form rather than an invention, with the `//` saying exactly
> where the authority ends. `split_url`'s scheme is now optional so one splitter answers
> both shapes, and the `/api/v1` counter-example is pinned: an identity yielding an
> `address` is joined verbatim, because marking it would publish `api` as a service.
>
> **AND THE CHAIN STILL CANNOT BE CLOSED, for a reason that is worth more than the three
> rows.** javac inserts `String.valueOf` around a non-String concat operand, so the chain
> runs through it — and `String.valueOf` cannot be declared as an identity for this purpose.
> Read off the JDK's own bytecode, `valueOf(Object)` returns `arg.toString()`. An
> `identified_by` entry says what a value STANDS FOR; a join publishes text as an ADDRESS;
> **those are different claims and they part company exactly where it matters.** For a
> `URI` the identity and the rendering coincide. For a messaging destination whose identity
> is `"orders"`, `toString()` is a vendor debug string — so joining the identity would
> publish an address that never existed, at `resolved`, which is the one failure spec §7
> names.
>
> **What keeps the shipped join sound is `fluent._url_argument` passing NO identities** for
> an assembled address, so only text the code literally states is ever joined. That was
> chosen for a different reason (not following undeclared hops) and is load-bearing for
> this one; the comment there now says so.
>
> **Closes** when the walk can distinguish a value's IDENTITY from its textual RENDERING —
> the conflation above — so a join may use the second and a peer the first. That is a
> third property on an answer, not a fourth identity form, and it is design work rather
> than a key. **Falsified by** those three rows publishing peer `customers-service` with
> paths `/owners` and `/owners/{}/pets`.
>
> **CLOSED 2026-10-19 BY ITS OWN FALSIFIER**: those three rows publish peer
> `customers-service` with paths `/owners` and `/owners/{}/pets`, and
> `spring-petclinic-customers-service` serves exactly those. `OI-138` cause 3 carries what was
> built.
>
> **The closure line above predicted the wrong mechanism, which is worth more than the three
> rows.** It asked for a third property on an answer so that *a join may use the rendering and
> a peer the identity*. What the ruling actually needed was not to make the join carry the peer
> at all: the join still gets no identities, and the PEER is asked as its own question of the
> address's first operand, accepting only an answer that yields an authority — "peer and path
> from separate evidence" taken literally rather than as a property threaded through one value.
> The only new key is `preserves: authority` on the one rendering entry, which bounds
> `String.valueOf` to the case this entry's own objection does not reach. That objection was
> right, which is why the gate exists rather than the entry shipping bare.

#### How it was first measured, 2026-10-17 — and the words that were missing then
*This was filed as a second entry under the number `OI-142`, which made every citation of
`OI-142` ambiguous. It is the same defect at an earlier stage, so it is folded in here
rather than left as a rival entry; nothing below is edited, only re-headed. The grammar it
says is missing — "my result stands for whatever my RECEIVER stands for" — SHIPPED on
2026-10-17 as `from_receiver`, with the type gate this block asks for, which is the
"HALF BUILT" above.*

**Minor · entered 2026-10-17, measured at plan `2026-10-17-outgoing-endpoint-addresses.md` Task 4 · `src/sextant/catalogs/value-models/`, `docs/components/D02-catalog-schema.md` §1f**

`spring-petclinic-genai-service` calls `customers-service` three times, and the document
publishes `path` NULL for all three. The code:

```java
private URI getCustomerServiceUri() {
    return discoveryClient.getInstances("customers-service").get(0).getUri();
}
...
.uri(getCustomerServiceUri() + "/owners")
```

**Everything needed is readable.** There is no URL in that class file at all — verified,
zero occurrences of `http://` — because the address is resolved from a registry at run
time. What IS there: the service name as a plain literal, and the path in the concat's
template. `ServiceInstance.createUri` builds from `%s://%s:%s`, so the runtime URI carries
no path and `/owners` is the WHOLE path rather than a suffix of one (measured from
spring-cloud-commons 5.0.0).

**The obstacle is the identity grammar, measured on the facts.** The chain is three call
sites:

```
ord=0  getInstances("customers-service")   result=5
ord=1  get(0)         receiver=5           result=7
ord=2  getUri()       receiver=7           result=9
```

`identified_by` answers *"which ARGUMENT of a call carries the value its result stands
for"* (D02 §1f). `getInstances` fits — argument 0. The other two do not: `get(0)`'s
argument is an int index, and `getUri()` has no arguments at all. What both need to say is
*"my result stands for whatever my RECEIVER stands for"*, and the grammar has no such
entry — `method` and `arg` are required, and `role` names a purpose rather than a source.

**And the obvious widening is a fabrication.** An entry declaring that `List.get`
preserves its receiver's identity is read by every catalog at once, over every list in the
estate. A `List<String>` of topics whose identity is `all_strings` would then answer the
whole list for `get(0)` — one element reported as every element. The type that makes it
safe here (`List<ServiceInstance>`) is not something the entry can name: `arity` and
`descriptor` discriminate overloads, and `List.get(int)` has exactly one.

**What happens today:** three outbound rows carry `path` NULL and `peer` NULL, so the
document says this service calls something over HTTP three times and will not say what.

**Real triggering input:** ordinary for a service-discovery client that resolves addresses
itself rather than through a load-balanced template.

**Verify:** `grep -n "getCustomerServiceUri" -A 2` on `AIDataProvider.java`, then
`grep -c "http://"` on its class file (0).
**Closes** by a receiver-preserving identity entry plus the type gate that keeps it off
every other `List` — Task 8 of the previous plan built `_producer_conforms` for exactly
this class of borrow, so the gate exists and the entry does not. **Falsified by** those
three rows publishing peer `customers-service` with paths `/owners` and `/owners/{}/pets`.

*Ruling 2 (peer and path from separate evidence) was granted for this case and is NOT the
blocker — there is simply no evidence to put in the peer column until the identity above
can be stated.*

### OI-140 — a resolved gateway route renders as three kinds of "unresolved" · **CLOSED 2026-10-17**

> **CLOSED. The verb was the last of the four and the user ruled it: fan out, but only to
> methods that are SUPPORTED, not invalid ones.** Both gateway catalogs now declare
> `all_methods`, so a route declaring no `Method=` is one row per method — the config form
> through a new fan-out in `config_join`, the DSL form through `combinator._fanned`, which
> already had it. `scripts/probes/cp29_gateway_properties.md` Q11 is what makes all eight
> honest: `HttpMethod` appears **zero** times in `RouteDefinitionRouteLocator`, so route
> construction cannot constrain a method it never names. The route that declares
> `Method=GET,POST` is NOT widened, the unresolved routes are NOT fanned (one doubt must
> not read as eight facts), and the outbound forward targets are NOT fanned (one
> destination, not eight rows saying it). `RouterFunctions.resources(...)` is why the router
> catalog still declines `all_methods`: it serves three methods, so a fan-out there would
> publish five routes nobody can call.
>
> `spring-petclinic-api-gateway` now reads `GET /api/vet/**` … `TRACE /api/vet/**` where it
> read `(unresolved) /api/vet/**` — 36 inbound rows where there were 8 this morning and 4
> yesterday.
>
> **Closed earlier the same day: the format and the two symbol columns.** `Format.ANY` now carries "no format
> constraint exists" as a resolved answer (user ruling), and `peer_cell` /
> `handler_fallback` carry "this evidence held no such symbol" instead of printing
> `unresolved` or the literal `None`. **Still open: the VERB.** It renders
> `(unresolved)` and the choice between fanning the route out over `all_methods` and
> rendering one row's absent verb as `any` is unmade — see the bottom of this entry.
>
> **The peer half was far wider than this entry's title.** Measured: EVERY messaging
> outbound row in the estate printed `Peer: unresolved` — `kafka order-events`,
> `jms audit.queue`, `websocket /topic/order-placed`, `soap {…}stubCharge` — while D02 §3
> keeps messaging peers NULL *deliberately*. Nothing in the codebase ever tries and fails
> to read a peer: one appears only when the address was absolute and `split_url` had an
> authority to separate off. So `unresolved` reported a failure that never happened, on
> every such row, and the gateway rows were how it was noticed rather than its extent.
**Major · entered 2026-10-17, found at plan `2026-10-17-outgoing-endpoint-addresses.md` Task 1 · `src/sextant/egress/render/`**

With `OI-139` fixed, `spring-petclinic-api-gateway`'s four routes derive correctly — and the
document renders them like this:

```
| Endpoint                             | Peer       | Caller | Format     | Resolution |
| `(unresolved) lb://vets-service`     | unresolved | `None` | unresolved | resolved   |
```

**Every cell on that row is literally correct and the row as a whole is unreadable.** The
stored row is `{method: None, path: 'lb://vets-service', peer: None, caller: None,
format: None, format_resolution: 'unresolved', resolution: 'resolved'}` — **three deliberate
blanks, one genuine unknown, and one "yes, we worked it out", with the first four printed
using the same word**:

* **the method** is blank BY DESIGN — a gateway route with no `Method=` predicate forwards
  every verb, which is the framework's own catch-all and is recorded as resolved on purpose
  (COVERAGE §5.1). The renderer prints `(unresolved)` in the verb's position, so the
  Endpoint cell reads as a failure while carrying a perfectly good address;
* **the peer** is blank BY DESIGN — D02 §3 keeps a routing destination whole, so
  `lb://vets-service` is the `path` and splitting it would publish an empty path;
* **the caller** is blank BY DESIGN — a route declared in configuration has no handler
  method — and it prints as the bare string `None`, a Python value reaching a published
  document, which is a defect on any reading;
* **the format** is the one HONEST unknown: a gateway forwards whatever body arrives and
  nothing declares a format, so `format_resolution` really is `unresolved`.

*(Corrected 2026-10-17: this paragraph first said "three NULLs" and then listed four cells,
without separating the deliberate blanks from the genuine unknown. The distinction is the
whole fix, so conflating them in the entry that asks for it was worth putting right.)*

A reader concludes the target is unknown. It is the one thing on the row that IS known.

**Pre-existing, not introduced by `OI-139`.** Measured: `fixtures/orders-gateway` renders
`(unresolved) http://ab-service | unresolved | … | unresolved | resolved` and has since
gateway support shipped. `OI-139` only made it visible on a real system, where four of the
module's six outgoing rows are gateway routes.

**On the grade.** Major on the deliverable's own terms (user ruling 2026-10-17: *"the table
isn't the result. it's intermediary"*). No row is wrong, but the document communicates the
opposite of what it derived, which is a worse outcome than a blank — a blank invites a
question, a contradiction invites a wrong conclusion. And `None` in a published cell is a
defect on any reading.

**What happens today:** every Spring Cloud Gateway module's route table reads as unresolved.

**Real triggering input:** ordinary — every gateway module, in either the DSL or the
properties form.

**Verify:** `sed -n '/## Outbound endpoints/,/^---/p'` on any rendered gateway module.
**Closes** by rendering a deliberate blank differently from a failed read — the data already
distinguishes them, since `resolution` is `resolved` while `format_resolution` is
`unresolved` on the very same row — and by never printing `None`. "Not applicable" and
"could not read it" must not share a word. **Moves existing pinned output** (`orders-gateway`'s e2e rows and the
`petclinic-api-gateway` field pin both record today's text verbatim), so it is a task of its
own rather than a fix in passing.

### OI-139 — a chain of imported BOMs is not followed, so a gateway's whole route table derives nothing · **CLOSED 2026-10-19**
**Major · entered 2026-10-17, measured on `spring-petclinic-microservices` · `src/sextant/ingress/detect/` Maven version resolution, `src/sextant/catalogs/spring-cloud-gateway-properties.yml` `detect.coordinates`**

**Measured on Spring's own reference microservice app.** `spring-petclinic-api-gateway`
declares four routes in `application.yml`, and all 24 config entries are read into
`config_entries` — every `uri: lb://…` and every `Path=…` predicate is present in the
workspace:

```
spring.cloud.gateway.server.webflux.routes[0].uri          lb://vets-service
spring.cloud.gateway.server.webflux.routes[0].predicates[0] Path=/api/vet/**
…routes[1] visits-service · routes[2] customers-service · routes[3] genai-service
```

**Nothing derives from any of them, in either direction.** Not the four inbound paths the
gateway serves, not the four outbound targets it forwards to. That is the entire
service-to-service topology of the application — eight rows — and the document shows none of
it. (In the pinned corpus the four `lb://` routes appear only in an LLM *enrichment*
paragraph, which is evidence of the gap rather than cover for it.)

**TWO causes, both small, both PROVEN end to end 2026-10-17 by a throwaway patch that was
measured and reverted: 6 endpoints → 14, every one of the eight missing rows appearing as
`resolved`.** *(This entry first named "one level of BOM import is followed, a chain is not".
That was wrong — inferred from the symptom instead of read from the code. Nested imports,
BOM-scoped properties and a depth cap of 16 are all already implemented and correct.)*

**Cause 1 — `${project.version}` is a Maven BUILT-IN that `_interpolated` does not define.**
`detect/maven.py::_interpolated` substitutes only from a pom's `<properties>` block, so
`${project.version}` never resolves and returns `None`. `_managed_versions` then does this:

```python
settled = _interpolated(managed_raw, bom_properties)
if settled is not None:
    imported.setdefault(managed_coordinate, settled)
```

No `else`. **The managed entry is dropped with no message**, which is why the symptom read as
"the BOM was never opened". Measured: every one of the four dependencies this module reports
unresolved is managed as `version: ${project.version}` — 6 of 8 entries in
`spring-cloud-gateway-dependencies`, 4 of 29 in `spring-cloud-netflix-dependencies`, 4 of 13 in
`spring-cloud-config-dependencies`, 5 of 8 in `spring-cloud-circuitbreaker-dependencies`.
It is the standard way a Spring Cloud component BOM versions its own artifacts.

Injecting `project.version` into the BOM's own property scope (the version the import names)
took `dependencies_not_resolved` from **4 to 0**.

**Cause 2 — the catalog's `detect.coordinates` omits the new starter name.** With the versions
resolved the catalog was still skipped, and `metadata.json` named the reason exactly:

> a build declaration of one of `spring-cloud-gateway-server-webflux`,
> `spring-cloud-starter-gateway`, `spring-cloud-gateway-server` — this module's build declares
> and inherits none of them

The module declares **`spring-cloud-starter-gateway-server-webflux`**, the 5.0.0 starter, which
is none of those three (`spring-cloud-starter-gateway` is the pre-5.0 name). A transitive-only
arrival is deliberately not counted, so the starter must be listed. COVERAGE already carries
this half as `gateway-detect-4x-coordinate`, Minor — the register read it as cosmetic because
nobody had measured what it costs.

Adding the coordinate, on top of cause 1, produced all eight rows:

| direction | derived |
|---|---|
| inbound | `/api/customer/**`, `/api/genai/**`, `/api/vet/**`, `/api/visit/**` |
| outbound | `lb://customers-service`, `lb://genai-service`, `lb://vets-service`, `lb://visits-service` |

**On the grade.** Major, and the grade is about cause 1: a silently dropped managed version makes
every gated catalog miss on any Spring Cloud module that versions through the documented BOM, not
only this one. Cause 2 is one line in one catalog.

**What happens today:** a Spring Cloud module pinning versions the documented way reports four
dependencies unresolved and derives nothing from any catalog gated on them.

**Verify:**
```
.venv/bin/sextant module analyze examples/spring-petclinic-microservices/spring-petclinic-api-gateway
.venv/bin/python -c "import json;print(json.load(open('…/.sextant/metadata.json'))['skipped_catalogs'])"
```
**Closes** by defining Maven's built-in `project.*` properties per pom as the inheritance walk
visits it, by REPORTING a managed entry whose version cannot be interpolated instead of dropping
it, and by listing the 5.0.0 starter in the catalog. The walk itself needs no change: it already
follows `<parent>` links and `<scope>import</scope>` entries to a depth of 16, and this chain is
2. Spec `docs/superpowers/specs/2026-10-17-outgoing-endpoint-addresses-design.md` §5a.

**Falsified by** that module deriving four inbound and four outbound rows for its declared
routes.

> **CLOSED 2026-10-19 — and it closed in the code on 2026-10-17, with nothing written here.**
> Both causes are implemented and carry their own dated comments: `maven.py` defines Maven's
> `project.*` built-ins per pom (`"project.version": version`, with the BOM's own scope getting
> the version the import names), and the catalog lists
> `org.springframework.cloud:spring-cloud-starter-gateway-server-webflux` beside the three it
> had. Re-measured today on the pinned commit:
>
> | | entered 2026-10-17 | 2026-10-19 |
> |---|---|---|
> | `dependencies_not_resolved` | 4 | **0** |
> | `spring-cloud-gateway-properties` skipped | yes | **no** |
> | rows for the four declared routes | 0 | **4 outbound `lb://…`, 32 inbound** |
>
> The inbound count is 32 rather than 4 and that is the shipped rule, not a surprise: a
> `Path=` predicate names no method, so Spring accepts every method and each is its own row
> (8 verbs x 4 routes). The whole service-to-service topology this entry said the document
> showed none of is in the document.
>
> **The register went two days saying a fixed Major was open**, which is the failure its own
> header names — and it mattered: this entry was still being counted against Spring Boot
> while the work it describes was already shipped. Found by re-reading the register's open
> Majors against measurement rather than against itself.

### OI-137 — CI does not read `uv.lock`, so an upstream release breaks a file the branch never touched · **CLOSED 2026-10-18**
**Major · entered 2026-10-17, measured on PR #38 on 2026-10-16 · `.github/workflows/pr.yml:43`, `pyproject.toml:17`, `:40`**

> **CLOSED.** `.github/workflows/pr.yml` installs with `uv sync --frozen --extra dev`,
> so CI and a developer read the same lock. `--frozen` also refuses to re-resolve, which
> turns a `pyproject.toml` edited without `uv lock` into a loud failure rather than a
> silent install of something the lock never saw.
>
> **And closing it surfaced the mirror of the same bug.** The local `.venv` carried ruff
> 0.16.5 while the lock pins 0.16.6, so after the change CI would have run a ruff the
> developer does not — the same divergence, one patch version wide instead of unbounded.
> The local environment was synced to the lock too, and the gate re-run with the locked
> tool versions found nothing new. *Fixing one side of a two-sided problem looks like a
> fix and is half of one; the check that caught it was asking what the lock pins and
> comparing, which took one command and was nearly skipped.*
>
> Verified before committing, in an isolated environment via
> `UV_PROJECT_ENVIRONMENT`: the project imports, `graphql-core` installs at the locked
> 3.2.12 rather than the newest, and all four tools CI invokes are present.

Was: CI installs with `pip install -e ".[dev]"`. That **ignores `uv.lock`** and resolves the
newest release satisfying each floor in `pyproject.toml`, and the floors are loose:
`graphql-core>=3.2.6`, `mypy>=1.10`, `ruff>=0.5`, `import-linter>=2.0`. The local `.venv`
resolves from the lock. **They are therefore not the same environment**, and a green local
gate is not evidence about CI.

**It has already happened once, and the symptom is misleading.** `graphql-core` 3.3.0 made
`EnumTypeDefinitionNode.values` `tuple[...] | None`. CI resolved 3.3.0, this machine had
3.2.12, and mypy failed in `ingress/interpret/graphql_sdl.py` — a file the branch had not
touched, and broken on `main` too, whose last green run was three weeks earlier. The full
local gate had passed: 4088 tests, mypy on 133 files, guards 161/0. The fix that landed
(`de6c3a2b`) corrected the one call site; the cause is untouched.

**On the grade.** Major, because the failure is a wrong RESULT rather than a miss: the gate
reports a branch as broken on the strength of a file it did not change, and the honest signal
— does this branch pass? — is unavailable until someone diagnoses it. It also degrades with
time rather than staying put: every loose floor is a future failure on an unrelated file,
arriving whenever an upstream release lands.

**What happens today:** every PR's gate result depends on what PyPI published that week.

**Real triggering input:** ordinary — an upstream minor release.

**Verify:** `grep -n "pip install" .github/workflows/pr.yml` beside
`grep -n "graphql-core" pyproject.toml`, then compare against the lock's pin.
**Closes** by CI installing the resolved set (`uv sync --frozen`, with the lock as the
single source of truth for both environments). **It is CI configuration, which GUIDELINES
§7 puts out of scope without the user's explicit instruction** — raised 2026-10-16, raised
again here, and entered in the register so it stops living in commit messages. Falsified by
a CI run whose installed `graphql-core` matches `uv.lock`.

### OI-27 — FR-6 says a trace is unbounded and stops only at a terminal; three things stop it earlier · **CLOSED, W31**
**Minor · found 2026-09-06 by 2Q's rendered trace, verifying the walk against
its requirement · `docs/REQUIREMENTS.md` FR-6,
`src/sextant/application/query/trace.py::DEFAULT_MAX_DEPTH`**

FR-6 is two sentences long on this point: *"Traces are not bounded by depth. A
trace stops only at a terminal."* The shipped walk stops at a terminal
(`boundary`) and at **three other places**: a depth bound of 64, a `cycle`, and
a `revisited` method expanded elsewhere in the same trace. None is a terminal.

**Recorded now rather than earlier because rendering is what makes it visible.**
While the walk had no reader the divergence cost nothing; `## Traces` puts all
four stop reasons in front of a person, with a `Complete` column whose only
possible "no" is the depth bound — so a reader comparing the document to FR-6
finds the document right and the requirement stale, or the reverse, and nothing
tells them which.

**Which of the three is actually a defect is not obvious, and that is the
point.** `cycle` and `revisited` are defensible: recursion does not terminate if
followed, and expanding per-route is exponential on an ordinary diamond (D01's
own stated reason for a trace being a walk rather than a table). The depth bound
is a safety limit that fires on nothing measured — 0 of `mall-admin`'s 160, the
deepest being 5 — and it is never silent. So the likely close is an AMENDED
FR-6 rather than changed code, and it is entered here because §5 makes that
amendment a change to `REQUIREMENTS.md` somebody has to decide on, not something
an implementer settles in a docstring.
**Closes by** FR-6 naming the four stop reasons, or by the walk stopping only at
terminals. **Falsified by** a real module deeper than 64 edges, which would make
the depth bound a live under-report rather than a latent one.

**Checked against the trace step budget and UNAFFECTED — deliberately, and
re-checked twice: when §8.4 made that budget `render --brief`'s alone, and when
the flag was deleted and the budget with it.** The budget looked like a fifth
stop and never was one: it bounded the DOCUMENT, never the walk. Every trace was
walked in full, every trace kept its summary row with the depth and step count
that walk found, and a trace the budget did not reach was not drawn rather than
cut short. So FR-6's subject, where a trace stops, was untouched throughout, and
the two claims stay separate columns: `Complete` is the WALK's answer (its only
"no" is still the depth bound) and `Detail` is this document's. A budget that
had truncated a trace's steps would have been a fifth stop reason and a change
to this row; it was rejected for exactly that reason. Removing the budget
altogether raises this row's priority rather than lowers it: `DEFAULT_MAX_DEPTH`
is the ONLY bound left anywhere on the document, which is why GUIDELINES §8.4's
audit list names it and files it as a termination bound rather than a size one.

**CLOSED in W31** (F7 §8.1). The depth bound is gone: `_walk` is an explicit stack, so the
interpreter's own recursion limit is out of the failure modes and nothing needs a counter
to stay finite. `TraceStop.DEPTH_LIMIT`, `Trace.truncated`, the rendered `Complete` column
and the `trace_depth_is_bounded` known gap all retired with it.

**Measured before removing it**, which is what said the bound was safe to lose: the deepest
trace is **9 edges** across `mall-admin` (160 traces), `spring-petclinic-rest` (37) and
`jhipster-sample-app` (38), against a bound of 64, and no trace was ever truncated.

**Two of the three stops stay, and they were never the issue**: `cycle` and `revisited` are
correctness. Without them the walk does not terminate, and expanding a shared subtree once
per route is exponential on an ordinary diamond — which is D01's own reason for a trace
being a walk rather than a stored table. FR-6 asks not to be bounded by DEPTH, and neither
of these is.

### OI-26 — `SEXTANT_VERSION` is declared three times · **CLOSED 2026-10-23**
**Closed** by the first version bump (0.1.0 → 0.2.0, the Spring Boot milestone): both stamping sites import `domain/version.SEXTANT_VERSION`, which reads the package metadata, so moving `pyproject.toml`'s one `version` moved every stamp — the condition this entry said would falsify it did not occur.

**Minor · found 2026-09-06 by 2Q `G4` while verifying OI-24 ·
`src/sextant/domain/version.py:1`, `src/sextant/ingress/read/__init__.py:16`,
`src/sextant/application/stages/analyze.py:67`**

The same constant, `"0.1.0"`, is written literally in three modules. Two of them
stamp it onto every `document` fact (`ingress/read`, `stages/analyze`) and the
third is the one `egress` reads. They must agree or two documents in one
workspace disagree about which version produced them — and nothing makes them.

Pre-existing and found rather than introduced; it is recorded because OI-24's
close condition is a version comparison, and a comparison against a constant
with three definitions would compare one of them. **Cost today is latent**: the
three literals happen to match, and the version-bump gate has not opened, so the
first bump is when they can diverge — silently, in a stamp nothing reads.
**Closes by** the two stamping sites importing `domain/version.SEXTANT_VERSION`.
**Falsified by** a version bump that moves one literal and not the others.


### OI-108 — `@Profile`-conditional twin beans are reported unconditionally · **CLOSED 2026-10-22**
**Minor · logged 2026-09-21, a stated boundary of spec 2026-09-21 §0c B5 (shares
`conditional-controllers`' exposure) · `src/sextant/application/resolve/base/beans.py::declared_beans`,
`src/sextant/application/resolve/engines/fluent.py`**

The bean fold reads `@Bean` and `@Qualifier` and nothing conditional: two `@Bean` methods of one
NAME under different `@Profile`s are `Unresolved(ambiguous)` to every reference (a miss, safe),
but two adapter beans under different profiles each derive their own row, and one channel bean
per profile with distinct names resolves whichever a parameter names. A registration that exists
in one deployment and not another is reported as existing — exactly `conditional-controllers`'
question for `@ConditionalOnProperty`/`@Profile` controllers, one table over.

**What happens today:** no fixture declares `@Profile` on a `@Bean`; nothing wrong on them.

**Real triggering input:** a module with a `@Profile("local")` in-memory adapter beside its
`@Profile("prod")` broker one.

**Verify:** `grep -n "Profile\|Conditional" src/sextant/application/resolve/base/beans.py` — empty.
**Closes** with `conditional-controllers`' mechanism: a row's existence conditional on
configuration, stated on the row rather than decided.

**2026-10-22 — the mechanism exists, this issue stays open.** `conditional-controllers`
shipped (spec `2026-10-21-conditional-controllers-design.md`): the `endpoint_conditions`
table, the `mapping.conditions` catalog block with CP-42/CP-43, and `_holds` in
`resolve/endpoint_conditions.py` evaluate `@Profile` and `@ConditionalOnProperty` per
environment for a CONTROLLER. The bean fold is the next consumer of the same table — 68 of
the 69 conditional classes measured across the cloned corpora are beans, not controllers —
and it is not written: `beans.py` still reads nothing conditional. Closes when a `@Bean`
under `@Profile`/`@ConditionalOnProperty` writes rows stating where it exists.

**2026-10-22 — CLOSED by `cov/conditional-beans`** (spec `2026-10-22-conditional-beans-design.md`).
The bean fold was not the thing to change: the condition is stated on the BEAN, once, in
`bean_conditions`, by one pass for every bean (a scanned class, a `@Bean` method, a `@Bean`
inside a conditional configuration, an interface the framework implements), and everything
derived from a bean finds it by a join — `beans.py` still reads nothing conditional, and does
not need to. The case this entry named — an adapter bean under `@Profile("local")` beside
`@Profile("prod")` — derives its rows as before and now states, on each, where its bean
exists; a call whose candidates are such beans states which exist in each environment. A row
whose code is the `@Bean` method's OWN body — an inline adapter flow it builds and returns —
states the factory's condition too: each conditional `@Bean` method is written as a bean of
its own, `via` itself, the way the lambdas it creates are (`symbol_beans` finds the method
before its configuration class).
Measured on `apollo-portal`, `yudao-module-system`, `yudao-spring-boot-starter-websocket`
and `spring-petclinic-rest` (spec §1, "As built"); the fixture
`orders-service/.../conditional/` pins each shape. The part of this entry that stays true is
the one it stated: nothing is DROPPED — a registration that exists in one deployment is still
reported, with the deployments it exists in.

## CLOSED

### OI-47 — `_is_bridge` guessed structurally when the fact already stated the answer
**CLOSED 2026-09-07 · `src/sextant/application/resolve/rules/effective_annotations.py`**

**This entry's own account of the consequence was wrong, and measuring it is
what found the real defect.** As filed, it said reading `modifiers.synthetic`
would recover the mappings finding I1 loses. It would have recovered nothing: a
probe over the real function showed the bridge excluded either way, and the real
override unable to resolve regardless, because the ancestor lookup joins by name
AND descriptor and a covariant override's descriptor is not its ancestor's.

**The actual cause.** The bridge is the only method that can resolve — and it is
the wrong target, because it names a method nobody wrote. Nothing carried the
mapping across to the real one. Measured, both directions were wrong:

| Bridge differs from the real method in | Structural rule saw it? | Shipped result |
|---|---|---|
| return type (covariant override) | yes | both excluded — **mapping lost** |
| parameter types (generic interface) | **no** | row published **naming the bridge** |

The second was a fabrication, not an under-report: a class implementing
`Api<String>` published its handler as `handle(Object)`, javac's forwarder.

**Fixed** by reading `modifiers.synthetic` (D00 §5a; `ACC_BRIDGE` folded in) and
treating a bridge as EVIDENCE rather than a target — the resolved mapping is
carried to the same-class, same-name, same-ARITY, non-synthetic method it
forwards to. Exactly one, or nothing (§8). The structural rule stays as the
fallback where nothing was reported about a method.

**Proved end to end, on a compiled fixture, because the first attempt was not.**
That attempt added `modifiers` to the `method_declarations` query and stopped
there: `annotation_driven._method_declaration_rows` is the only producer of
these rows and rebuilt them without it, so every real run still fell back to the
structural rule while every assertion about the fix passed — they hand-build
their own rows. The tell was already in the repository: `test_pipeline` asserted
`GET /api/orders/{id}` ABSENT from the fixture, and that assertion did not
budge. It derives now, its handler naming `OrdersApiController#find(sig_95a78dff)`
— the covariant override, never the bridge (`sig_4cb6f523`) — and the fixture's
endpoint count moves 122 to 123 with nothing else changing.

**Two boundaries remain, both measured.** Two ancestors whose mappings DIFFER
still derive nothing (identical ones now derive one row). And a bridge forwarding
to a method its class INHERITS rather than declares resolves nothing: the arity
guard refuses an unrelated same-named sibling there, which is the §8 direction —
`class Sub extends Base implements IGet<String>` carrying an unrelated `get(int)`
would otherwise have taken the mapping.

**What did NOT change: finding I1's outcome.** A class overriding one method
against two mapped ancestors grows two bridges that redirect to one method, and
still derives nothing — now because two ancestors give one method two different
answers and this pass does not read the framework's own annotation search order,
which is the §8 rule, rather than because every bridge was discarded. Closing
that is DR-6 work (mirror the framework's search exactly), not this.

**Lesson recorded (§13.8).** An open-issue entry asserted a consequence nobody
measured, and it was believed for two waves. The entry's `verify:` line proved
the CAUSE and not the EFFECT. A row claiming "fixing X recovers Y" needs a probe
that shows Y actually appearing.

### OI-48 — Spring's spelling of a package-level nullability scope was undeclared
**CLOSED 2026-09-07 · `src/sextant/catalogs/shape-models/json.yml`,
`fixtures/orders-service/src/main/java/com/acme/orders/`**

**As first filed, this entry's premise was wrong, and correcting it is most of the
value.** It said no shipped catalog declares a `nullability` block. They all do —
42 of them name `shape_model: json`, and that model declares the nullable and
not-null annotation lists (JSpecify, Spring, javax, jakarta, JetBrains) and a
`@NullMarked` scope. The mistake was grepping `src/sextant/catalogs/*.yml` for
`nullability:` and concluding from its absence, without looking for the indirection
D02 §1b describes — the same "asserted without measuring" this branch has been
correcting all week.

**What was actually missing: Spring's spelling of the scope.** JSpecify's
`@NullMarked` was declared; `org.springframework.lang.NonNullApi` and
`NonNullFields` were not. Spring is the dominant framework this reads, and it
declares package-level nullability in its own vocabulary — measured on spring-web
6.1.6, **58** `package-info` classes carrying both, and `HttpHeaders` declaring 68
fields of which **zero** carry an annotation of their own, because the entire point
of a scope is that you annotate the exceptions rather than the rule.

**And nothing exercised the rule end to end.** `ScopedRequest` — a fixture built to
demonstrate exactly this, in a package called `scoped` — was referenced by NOTHING,
so no endpoint rooted it, so `derive_shapes` never expanded it and the scope ran
only in a hand-built unit test with an invented catalog. The fixture could not see
the thing it existed for, which is the RUNBOOK entry on fixtures that cannot see
their own defect, reached a third time.

**Fixed** by declaring Spring's two scope annotations, making `ScopedRequest` a
request body (`POST /v1/orders/scoped`), and adding `com/acme/orders/springscoped/`
— a package declaring itself non-null in Spring's spelling, reached through the
payload graph rather than a second endpoint. Measured after:

```
ScopedRequest#code        nullable = False   (JSpecify @NullMarked)
SpringScopedDetail#label  nullable = False   (Spring @NonNullApi/@NonNullFields)
```

Removing the two Spring entries puts `label` back to `nullable = True`, so they are
load-bearing rather than decorative.

**Left open deliberately:** JSpecify's `@NullUnmarked`, which re-enables
nullability inside a marked scope, has no `means:` value to declare —
`_SCOPE_MEANINGS` holds one meaning, `not_null_by_default`. A codebase using it
would read as non-null where it says otherwise. Filed as OI-50.

### OI-64 — a `Subscriber` built and never started derives a live inbound endpoint · **CLOSED**

**Found by** W18, while implementing F2 §3.9's other half.

`google-pubsub-subscriber.yml` derives an inbound row from
`Subscriber.newBuilder(subscription, receiver)`. That call is CONSTRUCTION, and
construction subscribes to nothing: the messages arrive only once something calls
`startAsync()`, or once Spring starts a `Subscriber` returned from a `@Bean` method.
GUIDELINES §8.6 states the rule and names this catalog as the example that breaks it.

**The design's description of the defect does not match the file.** §8.6 and F2 §3.9
both say the catalog "named `.startAsync()` as a required conjunct and never read
it". It names no such conjunct, and its comment states the opposite position
outright — "the registration is the evidence, so this style needs no
execute-terminal". The over-report is real; the mechanism recorded for it is not, and
W18 declined to fix a conjunct that is not there.

**Consequence, and it is not hypothetical — MEASURED after this entry was first
written, which is what it should have opened with.** Our OWN acceptance fixture is an
instance. `fixtures/orders-service/.../raw/RawPubSubSubscribers.java` builds two
`Subscriber`s — `raw-notify` and `raw-notify-lambda` — and starts NEITHER: there is no
`startAsync()` call anywhere in the fixture, and both are plain methods rather than
`@Bean` methods, so no framework rule starts them either. Both are published today as
live inbound `pubsub` endpoints, and `tests/application/test_interface_engine.py`
asserts that they are. **The suite pins the fabrication as correct behaviour**, which
is why nothing has flagged it.

That makes this an over-report rather than an under-report, and this project ranks
those the other way round from most: ARCHITECTURE's "the failure mode is fabrication,
not imprecision", and GUIDELINES §8's *unresolved is an answer, invention is not*. A
missing row is silence; these two rows are a claim that a wire exists. And `protocol`
is the column DR-5 links on, so a fabricated inbound `pubsub` endpoint can merge into
another consumer's graph — the same shape as W16's wrong-protocol RSocket rows.

**Severity: this is a Major, and the first draft of this entry did not say so because
it treated the defect as possible rather than checking whether it had already
happened.** That is §8.1 — measure, never predict — applied to our own output instead
of to a framework.

**CLOSED.** `registration.started_by` (D02 §1b-i) declares the calls that must follow a
registration before it is a boundary; `google-pubsub-subscriber.yml` declares
`Subscriber$Builder.build` then `Subscriber.startAsync`. Because chain reconstruction is
within-method only, there are three outcomes rather than two: started here → a row;
returned to a caller → a `registration_activation` question, since a factory's caller may
start it and answering "no boundary" would swap the fabrication for a silent false
negative; built and dropped → silence, because nothing can start it. The fixture now
models all three and a test pins each, every one verified to fail with the conjunct
removed.

**The `@Bean` half of the planned fix was DROPPED, because it was measured and is false.**
This entry, and GUIDELINES §8.6, both said a `@Bean` method returning a `Subscriber` is
started by Spring and that this was "a measured rule". Nobody had measured it.
`Subscriber` implements no Spring lifecycle interface anywhere in its hierarchy —
`AbstractApiService` implements `ApiService` and nothing else — and spring-cloud-gcp-pubsub
5.1.2 ships no `BeanPostProcessor` that would start one
(`scripts/probes/oi64_subscriber_activation.md`). Spring does not start arbitrary beans.
A `@Bean` returning a `Subscriber` is the same unstarted object as any other, and §8.6's
example is corrected in place. **Falsified by** measuring that
`Subscriber.newBuilder(...)` itself begins delivery, which the probe's section 2 answers
directly: it does not.

### OI-73 — a WebClient URL built in a `uri(Function)` lambda is never read · **CLOSED, W29**

**Found by** W29's query-parameter measurement, and **it is pre-existing** — the fixture
has carried the case since the fluent engine shipped, with a comment stating it.

`webClient.get().uri(b -> b.path("/v2/inventory/search").queryParam("q", term).build())`
derives an endpoint row with `path` NULL and `resolution: unresolved`. Nothing false is
published: the call is recorded and its address is honestly unread. What is lost is the
address itself, and with it every query parameter.

**Why it is not a smaller gap than it looks.** The address IS the row's identity. A
pathless outbound row cannot link (DR-5 matches on the wire contract) and tells a reader
only "this method calls out over HTTP". And `uri(Function)` is the idiomatic way to add a
query parameter in WebClient — a service that uses them loses those addresses, not just
their parameters.

**Measured frequency: zero.** All three `uri(...)` calls across the six repositories in
`examples/` pass a string literal; none passes a lambda. That bounds what can be claimed
about how often it bites, not whether it is real.

**Why it is unread, and why the current answer is the honest one.** Chain reconstruction
is within-method (D00 §5) and a lambda body is its own synthetic method, so the builder
chain is not the client chain — the two are joined by the lambda being an ARGUMENT, not by
a receiver link the walk follows. The engine follows one hop from a captured argument and
stops rather than reaching into the body for a literal it cannot attribute.

**Closes by** following the `lambda`-kind argument to its synthetic method and walking the
builder chain there as a chain of its own, folding its `path`/`queryParam` captures back
into the calling chain. `resolve/engines/fluent.py` already reaches one hop into a lambda
for a different capture (`lambda$reserveAfterLevels$0` derives a row of its own today), so
the fact stream supports it; what is missing is folding the inner chain's captures OUT to
the caller rather than deriving a second row.

**Falsified by** measuring that a corpus's WebClient calls resolve their addresses without
this — which would mean the lambda form is rarer in practice than its idiomatic status
suggests.

**CLOSED in W29, the same session that opened it.** It was first recorded and deferred,
which was wrong twice over: the fixture derives two such rows, so it had live instances in
our own output and was Major by the standing rule, and the rule says a Major is fixed the
moment it is identified rather than filed.

`resolve/engines/fluent._fold_lambda_captures` follows a `lambda`-kind captured argument to
the synthetic method it names, walks that method's own call sites as a chain of its own,
and folds back what the catalog declared steps for. `spring-webclient.yml` now declares
`UriBuilder.path` and `UriBuilder.queryParam`, owner-gated because both names are generic.
Measured on the fixture: `InventoryWebClient#search` went from `path` NULL to
`/v2/inventory/search`, and its `q` parameter is recorded present-and-unresolved;
`#lookup` records `region = eu` resolved beside `sku` unresolved.

Chain reconstruction stays within-method (D00 §5): the lambda body is walked as its own
chain and only its captures return, one hop, never spliced.

### OI-74 — a `single_call` destination built inside a lambda argument is never read · **CLOSED, W57**

**Found by** closing `OI-73`, by asking whether that defect class had siblings.

`sqsTemplate.send(to -> to.queue("shipments-lambda").payload(event))` derives an outbound
SQS row with **no destination** — `path` NULL, `resolution: unresolved`. The queue name is
a string literal in the lambda's own synthetic method, and the fact stream records it
there, keyed by the symbol the `lambda`-kind argument names.

**It is the same defect as `OI-73`, in a different engine.** That one was in `fluent` and
cost a WebClient call its whole URL; this is in `single_call` and costs an SQS send its
whole queue. Both were written down as deliberate — the fixture's own comment here says
"an honest unresolved row, not a fabricated `shipments-lambda` path" — and the framing is
the same mistake: the lambda is ONE argument of ONE call, the fact stream names the method
it compiled to, and reading that method's call sites is reading rather than guessing.

**Live instance:** one, in this repository's own fixture output, on every run.
`EventProducers#sendShipmentViaBuilder`.

**Consequence:** the address IS the row's identity. DR-5 matches on the wire contract, so a
destination-less outbound row links to nothing and tells a reader only that this method
sends to SQS. `SqsTemplate.send(Consumer<SqsSendOptions>)` is the SDK's own fluent
overload, not an exotic shape.

**CLOSED by W57**, by the mechanism `OI-73` built one engine over, and the detail this entry
warned about did cost a cycle in the writing: the lookup is by bare descriptor, because
`call_sites.caller` carries module coordinates a call argument's `symbol` does not.

`single_call` reads declared POSITIONS off named methods rather than walking a chain, so the
vocabulary mirrors that rather than `fluent`'s: `lambda_arg` names the argument that IS the
builder lambda, and `lambda_steps` names the builder methods called inside it with the
positions each carries. One hop, no chain linking, and a lambda inside a lambda is not
followed.

**Measured on the fixture, before and after.** `EventProducers#sendShipmentViaBuilder`:
`path` NULL → `shipments-lambda`, `resolution` unresolved → resolved, `peer` NULL throughout
because a channel is peerless by construction. The PAYLOAD came back with it — `lambda_steps`
names `payload(arg0)` beside `queue(arg0)` — so the row gained its request shape as well as
its address, and moved from the format ladder's unanswerable rung to `narrowed`. No
destination-less SQS row survives anywhere in the fixture, which is the defect's own measure.

**What made it declarable at all was already there.** The catalog's comment said the two
arity-1 overloads were "indistinguishable by name+arity alone", so it declared no position
for either — and that stopped being true when descriptors arrived: `_matching_method` claims
an arity once any candidate row declares a descriptor, and the destination-less `send(T)` is
`(Ljava/lang/Object;)` where the builder form is `(Ljava/util/function/Consumer;)`. The
reason for the silence had expired and nothing re-asked the question.

**The conjunct that keeps this reading rather than guessing is the STEP NAME**, measured by
`single_call.lambda-step-is-the-declared-method` and, since W57's own review, by
`single_call.lambda-step-owner-is-the-declared-type` beside it. `SqsSendOptions` declares
**seven** methods and **four** take a `String` at a top-level parameter position — `queue`,
`header`, `messageGroupId`, `messageDeduplicationId`, measured at spring-cloud-aws-sqs 3.1.1
and 4.1.1 in `scripts/probes/w57_sqs_send_options.md`, which states that definition because
three plausible readings of "takes a string" give 3, 4 and 5. So a reader taking the first
literal in the body has four chances to publish something that is not a queue as one. The
review measured the owner half of that happening: a body touching a metrics recorder with a
`queue` method published `internal-metrics` as this module's SQS queue.

*`single_call` reads its positions off one call site rather than walking a chain, so this
entry predicted the fix "needs a declared way to say `this argument is a builder lambda, and
the destination is at `queue(arg0)` inside it`". That is what shipped, near enough to quote —
`lambda_arg` and `lambda_steps` — and the paragraph is kept for that rather than repeated as
an open question.*

### OI-77 — an outbound `single_call` payload passed as a method PARAMETER carries no contract · **CLOSED, W43**

**Found by** W43, while checking that the new STOMP outbound rows behaved like their twin.
They do — which is the point: the gap is uniform, and it is six catalogs wide.

`_reference_of` (`application/resolve/shapes/payload_rooting.py`) turns a call argument into the
type reference `_payload_descriptor` roots at. It answers for three kinds — a `class`
literal, a scalar literal, and an `instance` — and returns `None` for everything else. Its
own comment enumerates what falls through as *"`unresolved`, `null`, `lambda`"*, and
`parameter` is not in that list, which is what makes this look like an omission rather than
a decision: the kind is simply not handled.

**Measured.** On the fixture, **22 of 25 outbound `single_call` rows carry no request shape**
— `spring-kafka-template`, `spring-jms-template`, `spring-pubsub`, `kafka-clients`,
`spring-kafka-message` and `spring-stomp-template`. The three that do carry one all pass a
`new` expression: `restTemplate.exchange(..., new HttpEntity<>(new OrderRequest()), ...)`
and two `spring-ws-template` calls. `mall-admin`, `spring-petclinic-rest` and
`jhipster-sample-app` derive **no outbound `single_call` row at all**, so every live
instance is in the fixture.

**Why it is a real loss rather than an unknowable.** The value of a parameter does live in
whatever called the method — which is why `parameter` belongs in `_UNREAD_KINDS`, and that
ruling is right for a `channel_arg`, where the DESTINATION is the value. A payload is a
different question: what a contract needs is the TYPE, and the type is stated in the
caller's own descriptor. `announce(OrderView order)` calling
`convertAndSend(dest, order)` names `OrderView` in its own signature, and
`declared_parameters` already indexes exactly that, keyed by the full symbol.

The failure direction is honest — the row ships with a NULL contract rather than a wrong
one — so this is an under-report, not a fabrication.

**Verify:** analyse `fixtures/orders-service` and count outbound rows whose `catalog_id` is a
`single_call` catalog and whose `request_shape` is NULL.

**Falsified by** a ruling that a declared parameter type is too weak a claim to publish —
which would have to explain why the same declared type is published everywhere else a shape
is derived from a signature.

**CLOSED in the same commit that found it.** `CallFacts` carries the caller's own declared
parameters, and `_reference_of` answers a `parameter` argument with the `type` member of the
one it names. Re-measured on the fixture: **3 of 25 outbound `single_call` rows carried a payload, and 19
do.** *Published first as "3 of 27 outbound `single_call` rows", then corrected to "27 across
the `single_call` AND `fluent` engines" — which names no set either: 27 is 25 plus the two
`fluent` catalogs that happened to be in the list, and across both engines the fixture has 44
outbound rows with 24 payloads. Two wrong labels over one right arithmetic; this is the set
that exists (W44's review).* The six that still do not have no body capture at all — a
`send(Message)` whose payload rides inside the message — which is a different question and
not this one.

The DESTINATION half is deliberately unchanged: `parameter` stays in `_UNREAD_KINDS`, so a
`channel_arg` reading one still resolves to `path` NULL at `unresolved`. That ruling was
right and is about the VALUE. This was about the TYPE.

---

### OI-80 — a suspending function's primitive return publishes the BOXED type, its non-suspending twin the primitive · **CLOSED, 2026-09-12**

**Found by** the review of `G-63` (`7716ab3`), measured rather than reasoned.

`suspend fun suspCount(): Int` publishes `symbol: java/lang/Integer#`; `fun plainCount(): Int`
publishes `symbol: int#`. Same for `Boolean` and `Long`. `wire_type` agrees on both
(`integer`), so a consumer reading the wire projection sees no difference — but
`ClassScanner.java` names FOUR consumers that compare parameter and return SYMBOLS across
declarations (an overload dedup key, a bridge-recognition rule, a supertype selector matched
against catalog-declared types, and a payload-type lookup), and those see two spellings of one
declared type.

**The cause is the source, not a bug in the read.** A suspending function's declared return is
recovered from the `Continuation`'s type argument, and a type argument cannot be a primitive —
the class file genuinely says `Ljava/lang/Integer;` there.

**Strictly better than what it replaced**, which was `java/lang/Object#` for every suspending
return, so this is an unfinished improvement rather than a regression. **Closes by** reading
the declared return's classifier from `@kotlin.Metadata` for the primitive cases only, where
the boxed-versus-primitive answer is exactly what `Attributes.isNullable` already supplies.

**CLOSED by** `feat(extractor): a suspend fun returning Int reads as int, not Integer, where
the source declared it non-null (OI-80)`, proved by
`extractor-jvm/src/test/java/dev/sextant/extractor/KotlinSuspendPrimitiveTest.java`.
`KotlinNullability.Decoded` now keeps each function's declared return CLASSIFIER beside its
nullability, and `KOTLIN_PRIMITIVES` names the eight classifiers (`kotlin/Int`, `Long`,
`Boolean`, `Double`, `Float`, `Short`, `Byte`, `Char`) that compile to a JVM primitive when
declared non-null. Where a suspend function's classifier is one of those AND its declared
return is non-null, the recovered reference is the primitive's — `suspCount(): Int` reads
`int#` with the same whole reference as `plainCount(): Int`. `suspMaybeCount(): Int?` keeps
`java/lang/Integer#`, nullable: a nullable `Int` genuinely boxes, so the `Integer` the
signature spelled is the right answer there.

Found and closed in the same change, one position along: a return declared as a bare type
variable (`fun <T> ranked(x: T): T`) read `nullable: false` from metadata, which describes the
variable and not what a caller binds it to (`ranked<String?>(null)` is legal). A bare `T`
now keeps Java's rule on the return, parameter and field projections — the field of a
`val x: T` carries no `ext.kotlin` block at all, so a getter, a constructor parameter and a
field of one declared type do not disagree, which is the intra-class disagreement `G-63`
was opened for; `T?` still reads `true`. A bound that would settle it (`T : Any`) is not
read.

### OI-81 — a `$default` bridge and the function beside it disagree about one declared type · **CLOSED, 2026-09-12**

**Found by** the review of `G-63` (`7716ab3`).

Measured on `KotlinSample`: `copy` returns `nullable: false` and `copy$default` returns
`nullable: true`. The bridge is a compiler synthetic with no entry in `@kotlin.Metadata`'s
function list, so it falls back to Java's rule while its sibling reads the declared type.

**Before this it was uniformly wrong rather than inconsistent** — both said `true` — so the
register records a NEW disagreement, not a new error. Contained by the bridge carrying
`synthetic: true`, which a consumer can already filter on, and by §5.13's `$default` row which
states the bridge is read as a second symbol at all.

**Closes by** the same work that closes `$default` generally: recognising the suffix and the
mask parameter, at which point the bridge stops being published as an independent declaration.

**CLOSED by** `feat(extractor): a Kotlin $default bridge names the function it stands for and
takes its declared types (OI-81)`, proved by
`extractor-jvm/src/test/java/dev/sextant/extractor/KotlinDefaultBridgeTest.java`. Measured
first, on kotlinc 2.2.0: `fun greet(name: String = "x", loud: Boolean = false): String` emits
`greet$default`, flags `ACC_PUBLIC | ACC_STATIC | ACC_SYNTHETIC`, descriptor
`(Ldev/sextant/extractor/KotlinDefaultsSample;Ljava/lang/String;ZILjava/lang/Object;)Ljava/lang/String;`
— the receiver, the function's own slots, one `int` mask per 32 parameters (a 33-parameter
function carries two), an `Object` marker; a `@JvmStatic` function's bridge has no receiver
slot, and a `suspend fun`'s carries its `Continuation` before the mask. `KotlinDefaultBridge`
recognises that shape (the mask count is solved from the slot count, not counted as trailing
`int`s, which a function whose last parameters are `Int` would defeat), derives the sibling's
`name + descriptor` by dropping the receiver and the masks and marker, and settles the
receiver question by which ONE candidate `@kotlin.Metadata` keyed — where it keys both
(review case: an `object`'s `@JvmStatic fun js(a: String, b: Int = 0): String` beside an
arity overload `fun js(b: Int): String`, whose key the receiver-dropped candidate derives),
there is no sibling and the bridge carries only its name, because ambiguity is not a guess.
The bridge is then read under its sibling's key: `greet$default` reads `name: String` as
`nullable: false` and its return `false`, where both read `true`; `maybe$default` borrows
`true` for `note: String?` and `String?`. The receiver, the masks, the marker and a suspend
sibling's `Continuation` are nobody's declaration and keep Java's rule. A suspend sibling's
bridge returns the erased `java/lang/Object#` with the declared nullability over it —
accurate for the erased protocol, not the declared type, which only the sibling's
`Signature` holds.

**Departing from the "closes by" above in one respect, deliberately:** the bridge is still
published as its own symbol, now carrying `bridge_of: "greet"` beside its `synthetic: true`
(D00 §5a). A call site names the bridge by its own descriptor, so a fact for it has to exist
for the call to resolve to anything; `bridge_of` is what lets a consumer follow it back to the
declaration. Every consumer that filters `synthetic: true` (`derive_endpoints.sql`'s
member rule, `shapes/shape_fields.py`, `effective_annotations._is_synthetic`) already excludes
it, so the field is informational until dispatch reuses it. The bridge's parameterized slots
stay erased at the type level — it carries no `Signature`, and a `List<String?>`'s element
is not invented from metadata; only the declared nullability at each level the two agree on
is applied, which for an erased `List` is the top.

### OI-82 — `G-63`'s PARAMETER half: a Kotlin function's and constructor's value parameters still take Java's rule · **CLOSED, 2026-09-12**

**Found by** implementing `G-63`'s return half (`7716ab3`), which closed the half it names and
left this one measurable.

`KotlinOrder#<init>`'s parameters and `copy`'s read `nullable: true, nullable_resolution:
"resolved"` regardless of what the source declared, carrying kotlinc's own `@NotNull` in the
same fact — the identical defect the return half just closed, one position along.

**The mechanism is now in place and unused for this:** `KotlinNullability.Decoded` already
decodes the function list; what is missing is `KmValueParameter`'s type per position and the
alignment from a metadata parameter index to a descriptor slot, which is not the identity
where a synthetic leads or trails.

**Recorded rather than absorbed into the return half's commit**, because a claim that `G-63`
is closed when half of what its row names is still live is the register defect this file
exists against. `docs/java-kotlin-delivery-list.md`:241`'s `G-63` row names both.

**CLOSED by** `feat(extractor): a Kotlin parameter carries the nullability its source
declared, type arguments included (OI-82)`, proved by
`extractor-jvm/src/test/java/dev/sextant/extractor/KotlinParameterNullabilityTest.java`.
`KotlinNullability.Decoded` now keeps each function's and constructor's declared parameter
types (`KmType`, whole — not a boolean), and `TypeRefs.withDeclaredNullability` walks that
tree beside the `Node` tree built from `Signature`, before serialization, applying the
declared nullability at every level where the two trees agree on shape: `List<String?>` and
`List<String>?` now read differently, where one descriptor and one signature spelled them
the same. Where metadata's parameter count differs from the descriptor's declared slots
(an extension function's receiver, an inner class's enclosing instance, an enum's
name/ordinal), nothing is applied and every parameter keeps Java's rule. A `var`
property's SETTER is neither a function nor a constructor in metadata and still takes
Java's rule — the same shape `G-63` closed for getters, one position along; not
re-opened here because no fixture exhibits it (§4.1). `GenericSignatureTest`'s pin on
`batched(List<String>)`'s element moved from `nullable: true` to `false` — the pin was
carrying the defect.

### G-52 — a `throw` is an exit the call graph did not record · **CLOSED, 2026-09-12**

**Found by** the completeness audit of 2026-09-06 (F1 §2.3): every `ATHROW` was dropped by
`extractor-jvm/.../MethodFlow.java`, so a method whose only exit is a throw published a call
to the exception's CONSTRUCTOR and nothing saying the method then left through it — the same
facts as a method that builds an exception to hand somewhere else. A trace that ended in a
throw looked like one that fell off the end. D00 §5 had reserved `invoke_kind: throw` for
exactly this and nothing produced it; the same paragraph also claimed a throw site is "what
gives traces their `throws` terminal", which was false — `terminal_kind` came only from
`rules.of(target)`, which never reads an invoke kind.

**CLOSED by** `feat(extractor): a throw is an exit — every ATHROW is a call-site fact whose
target is the thrown type, and traces stop on it (G-52)`, proved by
`extractor-jvm/src/test/java/dev/sextant/extractor/MethodFlowTest.java`'s
`publishes_a_throw_as_an_exit_naming_the_thrown_type_and_no_method`,
`tests/domain/test_facts.py`'s `test_a_throw_site_round_trips_naming_a_type_and_no_method` and
`test_a_throw_site_may_name_no_type_and_a_dispatching_call_may_not`,
`tests/application/test_terminals.py`'s
`test_a_throw_edge_is_throws_from_its_invoke_kind_and_not_from_a_rule`,
`tests/application/test_call_edges.py`'s
`test_a_throw_site_is_one_resolved_edge_to_the_thrown_type_and_reads_throws`,
`tests/application/test_trace.py`'s `test_a_throw_with_no_target_stays_null_on_its_step`,
`tests/application/test_reachability.py`'s `test_a_throw_whose_type_was_unread_reaches_no_symbol`,
`tests/egress/test_render_traces.py`'s
`test_a_throw_step_is_an_arrow_labelled_throw_into_the_thrown_type` and
`test_a_throw_whose_type_was_unread_is_a_self_arrow_said_in_words`, and the counts pinned in
`tests/e2e/test_vertical_slice.py`. Every `ATHROW` is now a `call_site` fact with
`invoke_kind: "throw"` whose target is the thrown TYPE — read from the value's producer, a
`NEW` or an invoke's declared return type, and NULL for a rethrow whose type lives in the
try-catch table this pass does not read — with no `name` and no `descriptor`, absent rather
than empty; `CallSiteFact` enforces that only a throw omits them. `call_edges` skips dispatch
for it and gives it a row with no candidates, `classify` returns `terminal_kind: throws` from
the invoke kind rather than a catalog rule, and the document renders a type-unread throw in
words rather than as a symbol named `None`: the step's `target` stays NULL from
`query/trace.py` onward, the step table's call cell reads `throws (type unread)`, the
sequence diagram draws a self-arrow on the method that exits labelled `throw (type unread)`
(a lifeline is a type that holds state and receives calls, and a type nobody named is not
one), and `reachability` records no symbol for it — the exit is on the step row, and that
table is what a root REACHES. D00 §5 now states the shape and no longer claims the catalog
path produces `throws`. Measured on the fixture: 39 throw sites, 8 named types, 5 rethrows
unread, call edges 1486 → 1525 and `resolved` 1484 → 1523, both by exactly 39;
`owner_not_scanned` unmoved at 345, because a throw dispatches to no method and records no
lookup.

*Logged, not fixed, because no fixture needs either: `CHECKCAST` is transparent to the
producer walk, so `throw supplier.get()` where the cast names `X` publishes the invoke's
declared `java/lang/Object#` rather than `X`; and ASM's
`Interpreter.newExceptionValue(TryCatchBlockNode, Frame, Type)` would hand the rethrow's
type over at the source, closing the 5 unread. Both are one override away.*

### G-73 — `visibility` was two-valued for a four-valued concept · **CLOSED, 2026-09-12**

**Found by** the completeness audit of 2026-09-06 (F1 §2.3): `ClassScanner.java` wrote
`(access & ACC_PUBLIC) != 0 ? "public" : "other"` on every symbol fact — method, field and
type alike — collapsing `protected`, package-private and `private` into one word that says
nothing about which. JVMS 4.1 states all three of the other access flags in the same class
file `visibility` already reads; there was never a reason to fold them together.

**CLOSED by** `feat(extractor): visibility is the four words the language has, not
public-or-other (G-73)`, proved by
`extractor-jvm/src/test/java/dev/sextant/extractor/AccessFlagTest.java`'s
`visibility_is_the_four_words_the_language_has_not_public_or_other` and the sibling
`MethodModifierScanTest.java`'s pin, `reports_a_private_method_as_private`, corrected rather
than left asserting the two-valued reading. `ClassScanner.visibilityOf` now tests
`ACC_PUBLIC`, `ACC_PROTECTED` and `ACC_PRIVATE` in turn and falls back to `package`, the one
case none of the three is set — the same JVM word every scanner emits for the symbol,
whether method, field or type, since all three share the one `emit`. `AttributeLedger`'s
`ACC_PRIVATE` and `ACC_PROTECTED` entries move from `skipped` to `read("visibility")`,
naming the reader that now exists rather than the reason it did not. `Visibility`
(`src/sextant/domain/closed_sets.py`) is the new closed set (NFR-5) and
`SymbolFact.visibility` (`src/sextant/domain/facts.py`) is typed to it rather than to `str`,
so a fact naming a fifth word fails validation rather than being silently accepted.

**Left exactly where it was: a NESTED type's visibility.** The class file's own word for a
nested type is still the coarse one — a `private` or `protected` nested type is written
package-private or public respectively at that level (`OI-51`, unchanged by this) — so a
nested type's `visibility` fact is its OUTER word until `OI-51` recovers `InnerClasses`'
own source modifier. D00 §5 states this beside the four-valued rule so the two are not read
as one claim.

**`fact_schema_version` is not bumped.** `src/sextant/domain/version.py`'s own ruling (user,
2026-09-07) freezes both schema stamps until release — "a fact-shape change lands WITHOUT an
increment, deliberately" — and this change rides at the same integer every value-level
change since has. The one place that matters: within a single `analyze` run the JVM
extractor's own JSONL output is parsed straight back through `SymbolFact` (`factfile.py`'s
`read_fact_tree`), so a STALE, unrebuilt extractor jar run beside the rebuilt Python would
still emit `"other"` and now fail that validation instead of silently writing it — the
`./gradlew build` this task's own gate runs before `check.sh` is what prevents that in
practice. A previously-analyzed `workspace.duckdb` is unaffected either way: render, enrich
and export read its `visibility` column as a plain string over SQL and never reconstruct a
`SymbolFact` from it, so an old workspace simply keeps answering `other` for anything that
was not `public` until it is re-analyzed.
