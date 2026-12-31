"""The stamps every fact file, workspace and bundle carries, and the ONE
place each is written down.

They were four hand-maintained copies across two languages until Step 0, and
they held two different values for one stamp with nothing asserting otherwise
(`analyze.py`'s own comment stated the invariant it was violating). The cause
was the copying, not the absence of a test, so the copies are gone: every
Python producer imports from here, and the JVM extractor — which cannot see a
Python constant at all — is HANDED the value as a required command-line option.

They are constants of the CODE, not of a workspace. `metadata.json` records
them, so it can never be their source: a build that read its own schema version
back from a file a previous run wrote would let a stale workspace define what
the current build claims, which is the disagreement `api.layout.stale_stamps` exists
to catch.
"""

from importlib.metadata import version

# The tool's own release, and the one stamp that is genuinely package metadata:
# read from the installed distribution so `pyproject.toml` owns it outright
# rather than being shadowed by a literal here that drifts from it.
SEXTANT_VERSION = version("sextant")

# Both schema stamps are single monotonically increasing INTEGERS, not semver
# (Step 0, ruled by the user 2026-09-07). Neither is ever parsed, ordered or
# compared for compatibility anywhere — `api.layout.stale_stamps` compares each for
# EQUALITY and that is all either has ever done — so three dotted numbers were
# carrying one bit of meaning apiece, in a type that let copies of one stamp
# hold different values without anything noticing.
#
# Both start at 2: the second generation, after the semver one. No workspace on
# disk can match an integer, so every workspace written before Step 0 is refused
# by the stamp gate and re-analysed. That is the designed behaviour, not a
# migration — nothing is rewritten in place.
#
# They move independently: a fact-shape change forces re-extraction (D01 §7's
# table calls it the expensive one), while a derived-table change costs only a
# re-derive.
#
# **FROZEN UNTIL RELEASE (ruled by the user 2026-09-07).** *"Sextant is not in a
# usable stage and nothing is released. So no version bump."* A stamp
# discriminates for CONSUMERS of a published bundle, and there are none — so
# every increment buys nothing and costs a full re-analysis of every developer
# workspace, several times per wave. The rule resumes at release; until then a
# fact-shape change lands WITHOUT an increment, deliberately.
#
# The consequence, stated rather than discovered: a workspace stamped 5 may
# hold any of several shapes, so the stamp no longer says which one produced
# it. That is the ambiguity Step 0 removed, accepted back on purpose and only
# while nothing depends on it. Re-analysing is one `sextant module analyze`,
# and the changes riding at 5 are additive or value-level — an older workspace
# still VALIDATES, it simply answers with older facts.
# An integer says WHICH generation and nothing about what changed, so each
# increment is recorded here or the number means nothing to the next reader.
#
#   fact schema
#     (pre-2) semver, and the reason this is now an integer: `1.1.0` was cut for
#             `DeclaredShapeFact` gaining the optional `operation` sub-record,
#             and only ONE of the four producers moved — the one whose shape had
#             NOT changed. A `.proto` or WSDL document on disk today therefore
#             carries `operation` while stamping the version that predates it.
#     2       the integer scheme itself. No shape change: the divergence above
#             is what it settles, by making every workspace written under either
#             old value refuse and re-analyse.
#     3       (Step 1) `scanner_version` is REMOVED from a document. It named a
#             version for facilities that ship inside the wheel and therefore
#             have none of their own, and on the one facility that does run
#             third-party code it held "9.18" — a CAPABILITY number, while the
#             pinned ASM was 9.10.1. The versions that can actually move are the
#             extractor's resolved libraries, now recorded once per workspace in
#             `metadata.json` instead of repeated on every document.
#     4       (Step 1, second half) a document gains `class_major` — the
#             class-file version at JVMS 4.1's fixed offset — and `partial` /
#             `partial_reason` get a producer at last. Both were the literal
#             strings "false" and "null" with no code path able to set either,
#             so `partial_documents` reached the rendered gaps list and a
#             bundle's `coverage.partial` as a number that could only be zero.
#     6       `call_site` gains `dominator` (the nearest call that ran before it on
#             every path), `on_every_exit` (whether it runs on every path to a
#             normal return), `post_dominator` (the nearest call that runs after it
#             on every path to a normal return), `reaches_return` (whether every path
#             from it ends at a normal return) and `loop_group` (the loop it is in), read
#             off the method's control-flow graph (spec 2026-11-02-per-path-truth rule 9:
#             the first two approved by the user 2026-11-02, the last three ruled
#             2026-11-03 while 6 was unshipped).
#             A fact set of the older vintage has none of them, and a reader
#             takes an absent `on_every_exit` as "not computed": it would read every
#             call as undecided rather than as one on a branch or not, so it is
#             refused and re-extracted, never read as "no branches".
#     7       `call_site` may leave `target.owner` out when it is a `virtual` call with a
#             `receiver` (the resolver binds the owner later, from the receiver), and
#             `module` gains `lookup` (`jvm` or `c3`; spec 2026-11-06-python-reader §3a,
#             §3b, approved by the user 2026-11-06). A fact set of the older vintage has
#             no `lookup`, so a reader could not tell which lookup rule a module uses; it
#             is refused and re-extracted. While 7 was unshipped, `module` also gained
#             `entry_points` (the programs a Python build declares; design
#             2026-11-06-reading-decorators §7a, approved by the user 2026-11-06).
#     8       a parameter gains `default` and `annotation_value` (the values its default and
#             its annotation evaluate to, in the call-argument grammar) and the model keeps
#             `declares_default`, which the JVM extractor already wrote (plan
#             2026-11-08-python-fastapi-inbound N1, N2; OI-328; approved by the user
#             2026-11-08). A subscript of a type form is the static call
#             `<form>#__class_getitem__`, and `...` is the field `builtins#Ellipsis.`. A fact
#             set of the older vintage has no parameter values, so a reader would take every
#             Python parameter for one with no default; it is refused and re-extracted.
#     9       no shape change: a Python call on a name a construction or a written `type[X]`
#             fixes is written with its `target.owner` (plan 2026-11-08-python-fastapi-inbound
#             Task 4b, ruling R17), a call of a name holding a class object is a `virtual
#             <init>` of that class, and a library class that a static call names gets a type
#             header. A fact set of the older vintage leaves those owners to the resolver,
#             which reads none of them on a library class it has no header for; it is refused
#             and re-extracted.
#     10      `method_return.yielded` (plan 2026-11-08-python-fastapi-inbound N10): a Python
#             generator writes one `method_return` per `yield`, marked `yielded`, numbered
#             before the generator object's own `unresolved` return. A fact set of the older
#             vintage has no yields, so a reader would take a generator for one that yields
#             nothing it can read; it is refused and re-extracted.
#     11      a Python class-body field gains the value of its annotation where that is not a
#             plain type (`signature.annotation_value`, a parameter's word since 8: pydantic's
#             `Annotated[T, Field(...)]`), and `modifiers.not_required` where the typing
#             specification lets a `TypedDict` key be left out (plan 2026-11-08 task 9 review
#             M1, M6). A fact set of the older vintage holds neither, so a reader would take an
#             `Annotated` field for one with no metadata and every `TypedDict` key for a
#             required one; it is refused and re-extracted.
#     12      a Python `type_header` whose class body was read carries `methods` (each function
#             and its return type) and `keywords`, and the body itself is written as the header
#             document's own field, `<clinit>`, field-write and call-site facts, by the module's
#             reader; a class `symbol` carries its class-statement `keywords`; a class body's
#             `if TYPE_CHECKING:` declares nothing (plan 2026-11-08 task 9c and its review). A
#             fact set of the older vintage reads every library class as one whose fields nobody
#             can see, so every model extending one stays open; it is refused and re-extracted.
#     13      a Python `call_site` gains `guards`: the tests the call runs under within its own
#             body that the scanner does not decide (`{test, holds, reads}`, OI-368, approved by
#             the user 2026-11-09). A fact set of the older vintage has none, so a reader would
#             take every registration for one made wherever the module runs; it is refused and
#             re-extracted.
#     14      a Python call on a variable of a library module (`os.environ.get(...)`,
#             `os.environ[...]`) carries the owner that module's header writes for the variable
#             (`os/_Environ#`), where it carried none (plan 3 ruling R16). A fact set of the older
#             vintage leaves the owner to a resolver that cannot name it; it is refused and
#             re-extracted.
#     15      a Python attribute read on a value of a known class (`s.url` with `s: Service`,
#             `settings.url` with `settings = Settings()` in another file of the module) is a
#             `field` argument naming the field the class declares, where it was `unresolved`
#             (plan 3 ruling R23). A fact set of the older vintage gives the settings rung no
#             field to read; it is refused and re-extracted.
#     16      a Python `call_site.guards` entry gains `fields`: each read of its test the scanner
#             can type, to the field symbol a call argument would name for it (plan 3 ruling
#             R27). A fact set of the older vintage gives a guard no field to link to a
#             configuration key; it is refused and re-extracted.
#     17      a Python module variable written once from a call of a scanned `def` that declares
#             `-> X` (`settings = get_settings()`, also under a bare `functools.cache` or
#             `lru_cache`) holds X, so its attribute reads are `field` facts where they were
#             `unresolved` (OI-444, OI-445). A fact set of the older vintage leaves them
#             untyped; it is refused and re-extracted.
#     18      a Python read of a property or attribute on a value of a known LIBRARY class
#             (`request.args` with `request: Request` in the library's own file) is a call site
#             named for the attribute on the class that defines it, giving the type its file
#             writes, where it was a bare receiver field with no owner (plan 5, Task 4). A fact
#             set of the older vintage leaves the calls made on it ownerless; it is refused and
#             re-extracted.
#     19      a Python `a + b` with no text in it, where one operand is known to be a list, is
#             the `array` it makes: a written list's elements in place, every other operand an
#             element marked `keyword: "*"`, unpacked there (plan 6, Task 3), where it was
#             `unresolved`. `x += [...]` is the same sum, and a list display's `*x` element is
#             written the same way. A fact set of the older vintage holds
#             no element of such a list; it is refused and re-extracted.
#     20      a Python nested function or `lambda` that reads names of an enclosing function
#             captures them (D00 §5 `captures`, spec 2026-11-23 §2 item 14): a `dynamic` call
#             `types/FunctionType#<init>` takes their values where the function is made, the
#             `lambda` entry counts them and carries that call's `source`, and the body reads
#             each as its parameter after the written ones, where it read `unresolved`. A
#             fact set of the older vintage holds no capture; it is refused and re-extracted.
#     21      a Python read of an attribute on a PARAMETER whose class is not known
#             (`request.method`, spec 2026-11-23-python-django-redesign §2 item 13) is the call
#             site a known class's read is (version 18), named for the attribute on that
#             parameter, with no owner and no arguments; so is one whose written class does not
#             declare the attribute nor type it. The value read stays `unresolved`. A
#             fact set of the older vintage holds no such call; it is refused and re-extracted.
#     22      a Python library class a module class's lookup order holds has its functions'
#             bodies read into the header document as a module method's are (the method
#             `symbol`, its call sites, returns and field writes; ruling 2026-11-23, option B),
#             and `type_header.methods` loses `calls_super`, which that read replaces. A fact
#             set of the older vintage holds no such body; it is refused and re-extracted.
#     23      a Python `field_write` gains `guards`: the tests the write runs under within its
#             own body that the scanner does not decide, in the format and by the rules of
#             `call_site.guards` (ruling R1 of 2026-11-25, OI-508, OI-509); and a list another
#             name holds, added to a module name under a test, stays a read of that name where
#             it was one unread member. A fact set of the older vintage has none, so a reader
#             would take a route list or a root written under a test for one written wherever
#             the module runs; it is refused and re-extracted.
#     24      a Python `method_return` gains `guards`, the tests the return runs under within
#             its own body, in the format and by the rules of `call_site.guards` (ruling R5 of
#             2026-11-25, OI-532); and a guard gains `value` and `when` where its test is one
#             value, its negation or its comparison with `None` (ruling R2 of 2026-11-25): the
#             value the test reads and what of it makes the test true. A fact set of the older
#             vintage has neither, so a reader would take every return of a function for one
#             that may run and decide no test; it is refused and re-extracted.
#     25      a Python `field_write` gains `replaceable`: a star import of the written name's
#             module can replace the name (ruling R10 of 2026-11-25); and a module-level
#             `from m import *` of a file of the module writes one `field_write` per variable
#             it takes (R3, written since c3afab36 with no increment). A fact set of the older
#             vintage has neither, so a reader would decide a test on a value a deployment's
#             own file may replace; it is refused and re-extracted.
#     26      a Python `call_site` gains `compared_with`: on a read of an attribute whose
#             value is used only as the left side of `==`, `!=`, `in` or `not in` against written
#             texts (`request.method == "POST"`), those texts (approved by the user
#             2026-12-01). A fact set of the older vintage has none, so a reader would take
#             every read of the request's method for one whose use is not known; it is refused
#             and re-extracted.
#     27      a guard gains `compares` and `member`: where its test is one comparison of a
#             read with written texts (`compared_with`) or its negation, the read's call site
#             and whether the test is true where the value is one of the texts (approved by
#             the user 2026-12-01). A fact set of the older vintage has neither, so a reader
#             could not tell which methods a wrapper's test lets through; it is refused and
#             re-extracted.
#     28      a Python `call_site` gains `compared_to`: on a read compared with one value that
#             is no written text (`request.method in methods`), that value in the argument
#             grammar; a guard names such a read in `compares` as it names a read with
#             `compared_with`; and a guard whose test holds a comparison of either kind as one
#             part of several carries `compares` with no `member` (approved by the user
#             2026-12-01, decision 3 of the method test). A fact set of the older vintage has
#             none, so a reader would take a test of two parts for one that reads no method;
#             it is refused and re-extracted.
#     29      the written-types plan of 2026-12-03 (spec 2026-12-03-python-written-types):
#             D1, a candidate of a Python `merge` gains `guards`, the tests the candidate is
#             the value under (`a or b`, `a and b`, `x if c else y`, a name set in both arms of
#             an `if`), and a field write or a return of such a value is one fact per arm;
#             D2, an `unresolved` argument gains `attribute`, and a read `r.m` of a member of a module
#             class (a `def`, a class-body write) is a `field` entry of the defining class; A11, a `TYPE_OF[X]` type is kept
#             where it was dropped; D3, the reuse key gains the import prefix of the module;
#             U6 (ruled 2026-12-07), a call site gains `narrowed`, the classes an `isinstance`
#             test narrows its receiver to where they are several; U7 (ruled 2026-12-07),
#             beside it `narrowed_exact`, the classes an exact-type test ruled out; U1 (ruled
#             2026-12-07), a Python `type_header` gains `type_parameters`, `supertype` and
#             `generic_interfaces` (a module class's keys), and a class a header method's
#             written return names gets a header; each `methods[].parameters` entry is a
#             module method's `Parameter` (name, kind, `declares_default`, type), not its
#             type alone, so a keyword argument binds to the parameter it names; U4 (ruled
#             2026-12-07), a decorated name's `field` symbol carries in `signature.returns`
#             the type its decorators' written signatures give it (`_lru_cache_wrapper[X]`);
#             U8 (ruled 2026-12-08), a Python call site gains `awaited`, true where the code
#             reads the call's result through `await`; U9 (ruled 2026-12-08), a Python
#             `async def` symbol's `modifiers` gain `async: true`.
#             A fact set of the older vintage has none, so a reader would take a value that
#             one test chose among several for one nothing chose between; it is refused and
#             re-extracted.
#
#   graph schema
#     (pre-2) 1.0.0, then 1.1.0 when the derived set gained `roots` and
#             `call_edges` and `## Traces` began rendering from them, then 1.2.0
#             when `roots` gained `protocol`/`method`/`path` and its row grain
#             moved from (handler, kind) to (handler, kind, address) — not
#             additive: a query against the older rows fails rather than
#             answering empty, which is what comparing a stamp is for.
#     2       the integer scheme. No table change.
#     3       `endpoint_conditions` (spec 2026-10-21-conditional-controllers): a derived
#             table the system tier federates, so a workspace without it cannot be read
#             by this build's `system analyze` — refused by name, never a bare
#             `Catalog Error`.
#     4       `bean_conditions` (spec 2026-10-22-conditional-beans): the conditions every
#             bean carries, a new derived table; `endpoint_conditions` stops being a table
#             and becomes a VIEW joining endpoint rows to it, gaining `caller`, `via`,
#             `bean_kind` and `bean`; the view `bean_presence` folds it into where each
#             bean exists; the view `symbol_beans`
#             is the one rule mapping code to its bean, and `candidate_presence` states
#             which candidates of a narrowed call exist per environment; `interface_beans`
#             names every interface the framework implements at run time (CP-46), whose
#             implementation `candidate_presence` lists as a candidate. A workspace
#             holding the old table is refused by name by `system analyze` and rebuilt by
#             `module analyze`.
#     5       no table change: what `endpoints.peer` may HOLD changed. Before 2026-10-23
#             `split_url` kept a URL's userinfo in the peer (`svc:s3cret@billing.internal`),
#             a shape no exit's `scheme://` rule could see, so a workspace of that vintage
#             puts a password into every document and bundle made from it. Bumped so every
#             reader refuses one rather than guessing at it (user ruling, 2026-10-23): in
#             text that shape cannot be told from a Spring-WS `mailto:ops@billing` peer.
#     6       no table change: condition verdicts a deployment can change are no longer
#             decided (spec 2026-10-23-deployment-set-conditions). A `profile` or
#             `property` condition is `unresolved` unless the environment's own name
#             decides it, the module's own reading kept as evidence, so a workspace of the
#             older vintage holds decided verdicts this build says the repository cannot
#             give — bumped so it is refused and re-analysed, never read beside new ones
#             (user ruling, 2026-10-23, §6).
#     7       `resolved_schedules`: a scheduled job's placeholder expression per
#             environment (spec 2026-10-23-configured-schedules), a new derived table
#             beside `scheduled_work`, which keeps one row per job.
#     8       `rpc_hops`: where a gRPC client stub's call to an RPC this module serves
#             lands, its handler named (spec 2026-10-25-quarkus-mutiny-grpc §3d), a new
#             derived table beside `call_edges`, which is untouched.
#     9       `scheduled_work` gains `name` (the trigger's own name) and
#             `expression_source` (where a walk to the expression stopped, set only when
#             `expression` is NULL); `handler`, `trigger` and `expression` may be NULL; and
#             `resolution` may be `partial` or `narrowed` (spec 2026-10-28-quartz §3e).
#             `resolved_schedules` carries `name`. A workspace of the older vintage has
#             neither column, so it is refused and re-analysed.
#     10      `scheduled_work` gains `untied`: the parts of a row that are NULL because the
#             paths to the trigger disagree on them, not because the code states none. And
#             an `@Scheduled` row's `name` is EMPTY, not NULL: the framework gives no name,
#             which is known, where NULL says the code's name is not (spec 2026-10-28-quartz,
#             "Empty cells", ruled 2026-10-29). A workspace of the older vintage reads every
#             such NULL as unknown, so it is refused and re-analysed.
#     11      `endpoints` gains `row_id` and `endpoint_metadata` gains `row_id`: every
#             endpoint row is numbered when it is written, and an entry attached to a row
#             is bound to that number when IT is written, then follows the row through
#             every pass that moves it — the path prefix, a protocol reclassification —
#             where it used to be matched by an address the prefix had already changed
#             (spec 2026-10-30-object-identity, ruling 7). The id names nothing outside
#             one resolve and the export leaves it out, so the bundle's columns are
#             unchanged; a workspace of the older vintage has rows with no id, which no
#             pass could find again, so it is refused and re-analysed.
#     12      `endpoints` gains `served_by`: the class that serves a row — the type its
#             prefix and gate were composed with, which for a mapping a controller
#             inherits without overriding (and an inherited exposed member) is the
#             subclass, not the base declaring the handler. `endpoint_conditions` and the
#             documents read the row's bean there, because Spring reads a bean's
#             conditions off the class it registers and `@Conditional` is not
#             `@Inherited` (spec 2026-10-30-object-identity, ruling 8). The export carries
#             the column — it names a class, which means something outside the run. A
#             workspace of the older vintage has no serving class, and would read every
#             inherited row's conditions off the base, so it is refused and re-analysed.
#     13      `endpoints` gains `path_kind` (`pattern` where the path is a regular
#             expression, not an address) and `method_kind` (`any` where the row serves
#             every HTTP method), spec 2026-10-30-vertx-web §3a. The linker never links a
#             pattern path and links any verb to an any-method row; a NULL `method` without
#             the marker still means no verb was read. The export carries both columns. A
#             workspace of the older vintage has no marker, so a pattern would be read as
#             an address, and it is refused and re-analysed.
#     14      `scheduled_work` gains `refused`: why the framework refuses the call that
#             schedules a job, read from what the catalog states the call does (spec
#             2026-11-02-per-path-truth rule 7, the column ruled by the user 2026-11-02),
#             NULL where it accepts it. A refused row's handler is not a root. A workspace
#             of the older vintage would read every refused schedule as one that runs, so it
#             is refused and re-analysed.
#     15      `dispatch_registrations`, a new table: every in-process dispatch registration,
#             each group's in the order it is tried, under its catalog's match rule (spec
#             2026-11-05 §3; built as `message_handlers` by spec 2026-11-04 §3b and renamed,
#             with `rpc_hops` → `hops`, before 15 was released). A workspace of the older
#             vintage has no such table, so a reader of the registrations would find none, and
#             it is refused and re-analysed.
#     16      `resolved_config` and `resolved_schedules` gain `unresolved_detail` (text for a
#             person), and their `unresolved_reason` takes only the general reason list
#             (`external`, `cycle`, `not_readable`, ...) in place of `missing_key`,
#             `environment`, `remote_source`, `placeholder_cycle` and `multi_placeholder`
#             (spec 2026-11-05-one-reason-list §3a, §4; approved by the user 2026-11-05).
#             `method_resolution` follows the same rule: `reason` is NULL for a found body
#             and `external` or `not_readable` otherwise, with a new `detail` column in place of
#             `declared_here`, `inherited`, `ancestor_not_scanned`, `owner_not_scanned` and
#             `no_declaration_found`. The `resolved_peers` answer and the D01 `boundary-property`
#             attributes follow.
#             A workspace of the older vintage has no detail column and says the old words,
#             so it is refused and re-analysed.
#     17      `bound_receivers`, a new derived table: the owner bound to each call whose facts
#             leave it to the resolver (a `virtual` call with a `receiver` and no owner), one
#             row per path of the value walk (spec 2026-11-06-python-reader §3b), and
#             `call_edges` draws one edge per bound owner, or one row with a NULL `target` at
#             `unresolved` where nothing was bound. A workspace of the older vintage has no
#             such table and draws such a call to a target named after no owner, so it is
#             refused and re-analysed.
#     18      `endpoint_existence`, a new derived table: where each registered row exists when
#             the calls registering it run only under tests the analysis does not decide, one
#             row per (endpoint row, alternative, test, environment), kind `test`, `holds`
#             `unresolved` (OI-368, approved by the user 2026-11-09). A workspace of the older
#             vintage has no such table, so a reader would take every such row for one served
#             wherever the module runs; it is refused and re-analysed.
#     19      `resolved_config` gains `resolution` (`resolved`, `partial`, `unresolved`): a
#             `partial` row holds a `value` with a named hole beside its reason, where a row
#             had a value or a reason and never both. `config_existence`, a new derived
#             table: where a config row exists when the write its value was read through runs
#             under a test not decided (ruled by the user 2026-11-27, the role of
#             `endpoint_existence`). A workspace of the older vintage has neither, so a
#             reader would take a value with a hole, or one written under a test, for a
#             plain one; it is refused and re-analysed.
#
#   boundary vocabulary
#     1       the first generation (spec 2026-10-22-boundary-vocabulary-and-diff, FR-21):
#             seven kinds — `module`, `endpoint`, `dependency`, `data-contract`,
#             `boundary-property`, `schedule`, `error-handler` — each with the columns that
#             IDENTIFY an entry, the ones that are its ATTRIBUTES and the ones that are
#             EVIDENCE. It moves on its own, because adding a kind or moving a column
#             between those three sets changes what a diff or an observability map means
#             without changing a single table or fact: a consumer comparing two bundles
#             reads this stamp to know whether the same words were used on both sides.
#     2       `dependency` gains `conditions`; `conditions` is the declared
#             `{kind, expression}` set (spec 2026-10-23, rulings 2 and 3).
#     3       `schedule`'s identity gains `name`: `(handler, trigger, name)` (spec
#             2026-10-28-quartz, ruling 5). Two Quartz triggers of one kind on one job, told
#             apart only by their own names, are two entries rather than one with two
#             disagreeing expressions.
#     4       `schedule`'s attributes gain `refused`: why the framework refuses the call that
#             schedules the job, NULL where it accepts it (spec 2026-11-02-per-path-truth
#             rule 7, the `scheduled_work.refused` column ruled by the user 2026-11-02). A
#             consumer reading a schedule without it would take a refused one for work that
#             runs.
#     5       `boundary-property`'s attributes gain `unresolved_detail`, and its
#             `unresolved_reason` takes only the general reason list (spec
#             2026-11-05-one-reason-list §3a, §4; the bump ruled by the user 2026-11-05). A
#             consumer comparing two bundles would otherwise read a change of wording as a
#             change of the value.
# 30        — a call argument that states a number is `kind: number`, whole or decimal, in place of
#             `int` and `long`; the Python scanner reads a decimal one (ruled 2026-12-22 by
#             the user). Every module's facts are read again once.
# 31        — a dict literal written to a module-level Python name is `kind: map`, one element per
#             entry, and a new entry stored in it later is a write of the name (ruled
#             2026-12-22 by the user), where the value was `unresolved` and the store a
#             `__setitem__` call. Every module's facts are read again once.
#     32      a Python call site gains `read` (approved by the user 2026-12-23): true where the
#             site is an attribute read (`hub.reg`), absent on a call (`hub.reg()`), which had
#             the same fact. A read is written on every value the facts name, where it was
#             written on a parameter alone, and a read of a property on the method's own object
#             is a site of its getter. In the same version a Python callable's type lists its
#             parameters before its result, and a `lambda` has the parameter types of its place.
#             A Python call whose object is one of several values names them in
#             `receiver_value` (approved by the user 2026-12-26).
#     33      a guard gains `classes` (approved by the user 2026-12-26): where its test is one
#             `isinstance` of a name or its negation, the classes the test names, with the
#             value it reads in `value`; and `when` gains `one_of` and `not_one_of`. Five keys
#             that repeated another go (approved by the user 2026-12-26): a call site's
#             `narrowed` is `receiver_value`, its
#             `compared_with` is a text or an array in `compared_to`; a guard's `compares` and
#             `member` are `value` and `when`; an argument's `attribute` is the name of the
#             call site its `source` gives. A library module's header lists the functions the
#             code calls (approved by the user 2026-12-26), and a library class's facts hold the
#             names its functions set on the object. A fact set of the older vintage has the old keys,
#             so a reader would call the method of a class a test ruled out; it is refused and
#             re-extracted.
#     34      an attribute stored on another object is the call of its setter in Python,
#             `x.a = v` as `x.a=(v)`; no key is new. A read of a typed attribute names its field
#             and the object that holds it. A fact set of the older vintage lacks both, so a
#             reader would give an object a value another write replaced; it is re-extracted.
#     35      a type reference gains `literals` (approved by the user 2026-12-28): the values
#             a Python type written as values alone lists (`Literal["a", "b"]`), absent on every
#             other type. A fact set of the older vintage names the type alone, so a reader
#             could not say which overload a call given `"a"` runs; it is re-extracted.
#     36      no key is new: `type_parameters[].bounds` of a Python class holds the limit its
#             file writes as `T = TypeVar("T", bound=Item)`, as it held that of `class Box[T:
#             Item]` (spec 2026-12-30-written-type-first §3 d), and a library class's header
#             has both. A fact set of the older vintage names such a variable with no limit, so
#             a reader could not say what `self.item` is; it is re-extracted.
FACT_SCHEMA_VERSION = 36
GRAPH_SCHEMA_VERSION = 19
BOUNDARY_VOCABULARY_VERSION = 5
