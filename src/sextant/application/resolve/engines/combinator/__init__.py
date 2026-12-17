"""`combinator` engine for endpoint derivation (D02 §2's `combinator` style).

Neither one call (`single_call`) nor one chain (`fluent`) carries the
declaration here: a router is a **tree** of calls, and every edge of that tree
is already in the facts (D00 §5) — a predicate argument links to its producing
call through `source`, a chain links through `result` → `receiver`, and a
subtree or a nested body arrives as one more linked argument. The derivation
is therefore a fold over that tree rather than a walk along a line.

`matches` declares three things and nothing about any framework:

- `entries` — where trees start, in two shapes. An **argument-rooted** entry
  (`{owner, methods: [...], handler_arg}`) is a call that takes a predicate and
  a handler. A **body-linked** entry (`{owner, method, body_arg}`) is a call
  whose `body_arg` names, as a `lambda`-kind argument, the method holding the
  routes: the walk roots ONLY at that call and jumps to the named method,
  recursing again through a prefix rule's own `body_arg`. Body methods are
  never rooted on their own — rooting every method that merely *contains* a
  vocabulary call double-derives every nested route, once prefixed and once
  bare (2E checkpoint F4) — and the root scan enforces that by skipping every
  method some linking call names as its body (`linked_bodies`), not by
  trusting bodies to hold only vocabulary calls: a Supplier body holds a
  whole chain, and its `build()` would root (A1 final review, I-1). The entry
  owner and the vocabulary owner are routinely two different types, so the
  catalog declares both. A body-linked entry takes `arity` and `arg_types`
  exactly as a verb rule does (spec §3, A2 Task 7): two overloads of one name
  may link their body at different positions, and the one rule kind matched on
  owner and name alone claimed both calls for whichever entry came first.
- `vocabulary` — owner+method to role: `verbs` (a verb plus whichever of a
  literal-path `path_arg`, a `path` the rule states itself — the empty string,
  for an overload that serves exactly the prefix it sits under — a
  `predicate_arg` whose producing call's constraints fold in, and a
  `handler_arg` the overload carries), `prefixes` (a path
  contribution, plus optionally the `subtree_arg`/`body_arg` holding the
  routes it prefixes), `media` (which of `consumes`/`produces` the call fills),
  `media_values` (an enum type's member names to their wire values), and
  `composers` (`and` merges constraints, `or` duplicates the route per branch).
  A verb rule may read its verb off the call instead — `verb_arg`, an enum
  member's name, a string literal as written, or an array of those, one
  branch per element — and any path position may hold an array of string
  literals, likewise one branch per element (spec §12 words 4–5). A verb rule
  may also name the `protocol` its rows carry, where the framework registers
  another protocol through the same tree (spec 2026-10-26 §3b: a WebSocket or
  SSE route under the HTTP prefixes), and `verb: none` for a route whose rows
  carry no verb: a VERBLESS route never takes the verb of the scope it sits in
  and is never expanded through `all_methods`. Where the framework registers it
  under a verb all the same — Ktor wraps a WebSocket route that has a path in
  `route(path, HttpMethod.Get)` — `registered_verb` names that verb, and the
  route then AGREES or DISAGREES with a scope's verb exactly as a route of that
  verb would (a disagreeing scope drops it, A2), while its rows still carry
  none; without `registered_verb` it is never dropped. A PREFIX may set
  more than a path (spec 2026-09-19 §4b): `verb_arg` sets the verb of every route
  beneath it — a route beneath carrying a DIFFERENT verb is a node the framework
  registers and never dispatches, and derives NOTHING (A2) — `media_arg` + `fills`
  sets a media column, and `request_requirement` `{kind, name_arg, value_arg?,
  requirement}` a header/query/cookie demand every route beneath carries to
  `endpoint_metadata`; a prefix declaring none of these is a pure scope. Both value
  tables take a `getters:` form beside the member-name one — `"<owner>#<method>":
  value` — for a constant that reaches a call site as the RESULT of a getter call,
  looked up through the argument's `source`.
  `verbs` and `prefixes` are scanned lists, so one name may carry several
  rules: `arity` and `arg_types` (position to dotted type, compared against the
  call's own erased descriptor) tell same-name overloads apart, a call the
  vocabulary names but no rule accepts is one unresolved row, and two rules
  that could both accept one call are refused at load (spec §3).
- `request_requirement` — predicate factories that contribute a requirement and
  nothing else (spec 2026-09-19 §5c), verb-rule shaped so `arity`/`arg_types` tell
  `queryParam(String, String)` from `queryParam(String, Predicate)`; folded where a
  predicate argument or an `and` reaches them, as `media` is.
- `all_methods` (top level, spec 2026-09-19 §4c) — the framework's default-methods
  list: a RESOLVED route that read no verb at all — a verb-less `terminal` under no
  verb-setting scope — is one row per member. Without it such a route keeps `method`
  NULL, resolved, the builder's `route(predicate, handler)` reading.
- `continuations` — the calls that merge route sets along `result` →
  `receiver`. A plain method name is owner-free, exactly like `fluent`'s
  steps; a mapping declares the same name with an `owner` that narrows it to
  one type, and — for the nest-shaped continuation — a `path_arg` and a
  `subtree_arg`, which make it fold its argument's whole router under its own
  prefix rather than reading a handler it does not have. A mapping declaring
  `pass_through: true` carries the chain on and reads NO argument: a filter, an
  attribute, an error handler is never a route (spec §4b) — unless it also declares
  a `request_requirement`, in which case it reads that one thing: a header/query/
  cookie predicate that narrows who is served, carried onto every branch of the chain
  it is folded into (spec 2026-09-19 §5c).
- `origins` — the calls a builder chain STARTS at, `{owner, method}` plus the
  same `arity`/`arg_types` a verb rule takes, because the argument-less
  builder factory shares its name with the two-argument route it is not: a
  receiver produced by an origin contributes zero routes and poisons nothing,
  which is the difference between "the chain starts here" and "I could not
  read the receiver" — a distinction nothing needed until a builder made every
  chain start somewhere (spec §4b).
- `path_join` — how the framework joins the segments its prefixes and verbs
  are handed, applied to every literal path the fold reads. Absent, segments
  concatenate verbatim, exactly as written. `leading_slash` is the join a
  framework that normalises each segment itself performs — a `/` is put in
  front of a segment unless it already starts with one, is empty, or is the
  bare `*` — so `path("api", …)` over `get("x", h)` reads `/api/x`, the
  address that framework serves, never `apix`. A catalog declares it because
  the join is the framework's rule, measured from its own prefix code, not
  this engine's guess (A2 Task 3 fix round 1).

**The builder chain (spec §4).** `route().GET("/a", h).POST("/b", h).build()`
is a chain whose every verb both declares its own route AND carries the chain
onward. A verb or prefix rule declaring `extends_receiver: true` folds the
routes of the call producing its receiver in front of its own, exactly as a
continuation does; `build()` is a declared continuation and, being consumed by
nothing, is where the walk roots. A verb rule declaring `handler: none` in
place of `handler_arg` is a route served with no handler method — a static
resource (spec §6).

**The chain form (spec §12 words 3–4).** A route may instead be a RECEIVER
chain of predicate calls on the body's parameter, composed by the
zero-argument `and()`/`or()` and emitted by the chain's last call:
`r.path("/a").and().method(GET).filters(f).uri(x)`. `chain_composers` names
those composers, `negators` the calls (`not(fn)`, `negate()`) whose presence
anywhere in the chain makes the route unreadable, and `terminal: true` on a
verb rule marks the emitting call, whose routes are the chain folded as
constraints — one branch per `or()`, merged with the terminal's own — and
which serves `/**` when no path was read, exactly as a catch-all does
(`chained_constraints`, `_terminal_routes`).

**Rooting.** A candidate — an entry call, or a continuation call whose catalog
entry declares an `owner` that the call site matches — is a root unless its own
`result` is consumed elsewhere in the same method: handed to another routing
call as an argument, or taken as a composer's or continuation's receiver. A
consumed routing value belongs to the tree that consumed it, so rooting at the
outermost unconsumed call derives each route exactly once. This is what tells
`route(...).and(...)` (rooted at the `and`, which nothing consumes) apart from
`nest(prefix, route(...).andRoute(...))` (rooted at the `nest` alone).

An owner-FREE continuation extends a walk that some real root reaches, but
never roots one on its own (`fluent`'s own steps discipline: an owner-free step
matches any owner, which is useful for reaching a step and reckless for
deciding a chain belongs to this catalog at all). A bare `and` matches a method
name half the libraries on a classpath declare, and rooting at every one of
them invents a router out of any two-argument call that happens to be named
that. The cost is stated rather than hidden: a chain whose OUTERMOST call is an
owner-free continuation is not rooted, so a catalog declares an `owner` on
every continuation that can end a chain.

**`caller`.** Every row of one tree carries the containing method of the tree's
ROOT call, never the body method a nested route was folded from. This matches
`fluent`, whose `caller` is likewise the method the walk started in, and it is
the honest provenance: the bodies of a body-linked entry are compiler-generated
containers for a block written inside the entry's own method, so naming one of
them would report a synthetic artifact as the declarer. One router, one
declarer.

**Helper following (spec 2026-09-19 §4a).** A call inside a body that no catalog
word claims, whose target is a module-local method with a body of its own, is
FOLLOWED when the body's origin flows into it as an argument: the parameter that
received it is the callee's origin, and the same walk runs there under the
caller's accumulated prefix — `route("/api") { helpers() }` gives `/api/<route>`,
which is how a routing tree is split across a file's extension functions. A body
with no origin follows module-local calls only where its linking rule declares
`follow_calls: all`: a builder that keeps the current prefix in a thread-local and
throws outside its block can only ever be reached from inside it, so a helper
that reaches a verb was called from there; a body handing back a value (a
`Supplier` of routers) may call helpers whose routers nobody returns, and
following those would attach routes the framework never registered (A1). Two
guards and no semantics: a visited set keyed on `(callee, origin index)`, and a
depth bound of `HELPER_DEPTH` calls, whose exhaustion files one `routing_depth`
open question and NO endpoint row — a row there would claim an address nobody
read (A2). Stated boundaries: a member call ON the origin (the origin as the
callee's receiver rather than an argument) is not followed — no receiver→`this`
mapping is guessed; a callee with no body (an interface or abstract method) is
not followed either, since following "an implementation" is dispatch (A10); a
block held in a local and invoked later is a function-object `invoke`, not a
module-local call.

**Honesty (spec §1c).** An unreadable part poisons exactly its own column: an
unreadable path leaves `path` NULL and the row unresolved; an unreadable media
constant leaves only that media column NULL, since the verb and path — the wire
identity — are intact; a second verb inside one `and` chain poisons the verb; a
routing expression the walk cannot read at all (a router composed from another
method's return, which the per-method walk does not follow) derives ONE
unresolved row rather than a silent absence. `request_shape`/`response_shape`
are always NULL: a functional handler's payloads live inside its body, not in
its signature.
"""

from sextant.application.resolve.engines.combinator.engine import ENGINE, run

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "run"]
