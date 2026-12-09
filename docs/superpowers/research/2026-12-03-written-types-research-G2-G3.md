# G2-G3: A9/A10 (tests in `or` / `and` / `if-else`), B1 (several owners), OI-590, OI-591

Read-only. HEAD `9396ac9a` (main + one docs commit; PR #139 is in). Pins: the 12 Python
workspaces `examples/py-*/.sextant/workspace.duckdb` (dated 2026-12-03 ~09:30, NOT rebuilt by me).
"Measured" = a probe run at HEAD (throwaway test, deleted) or a SQL count on a pin.
"Proxy" = a SQL count of the code shape, not of wrong or missing rows.

## Probe at HEAD (requests catalog, `single_call`; rows = method, peer, path, caller, tier)

| case | code | rows today |
|---|---|---|
| ifexp_lits | `url = 'https://a.example/p' if c else 'https://b.example/q'; requests.get(url)` | ONE `GET None None unresolved` |
| local_or | `url = u or 'https://d.example/p'`, callers `go()` and `go('https://e.example/q')` | ONE `unresolved` |
| if_arms_local | `if c: url = A` / `else: url = B`; `requests.get(url)` | ONE `unresolved` |
| or_param_literal_callers | `requests.get(u or DEFAULT)`, callers `go(None)`, `go('https://e…')` | ONE `unresolved` |
| field_or | `self.url = u or 'https://d.example/p'` in `__init__`; `C().go()`, `C('https://e…').go()` | ONE `unresolved` |
| owner_or | `self.s = s or requests.Session()`; `C().go()` | `GET a.example /p resolved` (PR #139 None-drop) |
| two_owners | `self.s = requests.Session() if c else httpx.Client()` | NO row (bound_receivers: 2 rows `narrowed`) |
| two_owners_param | `go(requests.Session())`, `go(httpx.Client())` | NO row (2 rows `narrowed`) |
| owner_plus_open | `go(requests.Session())` and `def h(x): go(x)` (h has no caller) | NO row (`partial` + `unresolved external`) |
| oi590 | `requests.request(self.verb, self.build_url())`, `build_url` returns `self.url`, `Base`/`B(Base)` class attrs | 4 rows `resolved`: `GET a/p`, `GET b/q`, `POST a/p`, `POST b/q` (2 are lies) |
| oi591 | `configure(self, url): self.url = url`; `Base().configure(a/p)`, `B().configure(b/q)` | same 4 rows `resolved` (2 are lies) |

Finding not in the audit (ifexp_lits): the walk itself answers both literals `narrowed`
(`resolve_site` gives two bindings), but `single_call.py:853-871` walks a url argument only when
its kind is `concat`, `field`, or `unresolved` with a `source` (`assembled_kinds`). A `merge`
argument is never walked, so "Two literals on two branches | both, each `narrowed`" (TV:3361)
does not reach a `requests` row when the merge is the argument itself (a local inlined by the
scanner). Every A9 fix for locals needs `merge` added there.

---

## A9 / A10: `a or b`, `a and b`, `x if c else y`, a name set in both arms of an `if`

### (1) Today

Scanner (`ingress/extract/python/calls.py`):
- `ast.IfExp` (`:2369-2381`): the arms are read under `scope.guards` + the arm's guard
  (`_guard(node.test, holds)`), so a CALL inside an arm gets the guard; the VALUE is
  `_merge([chosen, other])` (`:3315`), an unordered `merge` with no test.
- `ast.BoolOp` (`:2383-2390`): `_merge(values)`, no test, no guard even for calls in the
  second operand.
- A local set in both arms of an `if`: `_join` -> `_one_of` (`:3328-3344`): `merge` of the arm
  values, or `_UNKNOWN` where one arm is not followed. No test.
- A field written from such an expression: ONE `field_write` whose `value` is the `merge`
  (probe field_or: `C#url.` value `merge[parameter 0, "https://d.example/p"]`, `guards` None).

Walk (`application/resolve/values.py`):
- `_merged` (`:4887`): root -> root `inexact`; no root and `_declared_types` (type reader) ->
  `_typed_candidates` (`:4950-4962`): each candidate on its own path, and the PR #139 shortcut
  "A candidate that is `None` is not the value where another candidate gives one"; no root,
  value reader -> `_passed_through`, then `_branched` (`:4964`): all literals -> each
  `narrowed`; anything else -> ONE `non_enumerable`.
- `_binding_writes` (`:8318`, merge arm `:8418`): a merge written to a binding is read only by
  the type reader; for values it falls to the last `else` (`not_readable`).

Receiver binding (A10, `receiver_binding.py:565-578`): a path ending at `None` is a
`not_readable` row "receiver of X is None on this path"; `_tier` (`:784`) -> `partial`.

### (2) Java/Kotlin role, scenario rows

- Role: Kotlin `a ?: b` (elvis) and Java `c ? a : b` / a local set on two branches. javac and
  kotlinc compile all of them to a branch; the JVM scanner writes the frame slot as an unordered
  `merge` (D00 §5). The JVM facts carry no guards (`CallGuard`: "Python only"; "absent ... on
  every JVM write (OI-552)"). So the JVM has the SAME unordered merge, and no test form.
- Looked up: "A value comes through ... a branch" -> "Branches":
  - "Two literals on two branches | both, each `narrowed` | TV:3361"
  - "A literal and a non-literal | ONE `non_enumerable` | TV:3444"
  - "A registration under a test a deployment decides | ... A write to a name under a test
    carries the same record as a call (`field_write.guards`, ruled 2026-11-25): a value read
    through that write is read on a path that names it (`Path.written_under`)."
  - "A test on a value the code fixes ... | decided (ruled 2026-11-25, R2), per path: where the
    test is one name (`if x:`), `not x`, `x is None` or `x is not None` (`guards[].value`,
    `when`), and the walk gives the name exactly ONE written literal on the path ..."
  - "A name written with no test, then again under a test in the same method (`prefix = ''`,
    `if T: prefix = p`) | the value of the plain write is read where the test goes the other
    way ..." (this is the A10 lazy-init shape within ONE method).
  - `a or b` / `a and b` as a test: searched "Branches", "Helpers", "Fields ...", "Cases with no
    rule today": no row.

### (3) Smallest fix

The guard form CAN carry a test on an expression: `CallGuard` is `{test, holds, reads, fields,
value, when, ...}`; `test` is any `ast.unparse` text and `value`/`when` are filled by
`_tested` for `x`, `not x`, `x is None`, `x is not None` with `x` a name or dotted name, which
is the common `a` of `a or b`. The language's rule, written as guards:

| expression | arm 1 | arm 2 |
|---|---|---|
| `a or b` | value `a`, guard `{test: a, holds: true}` | value `b`, guard `{test: a, holds: false}` |
| `a and b` | value `a`, guard `{test: a, holds: false}` | value `b`, guard `{test: a, holds: true}` |
| `x if c else y` | value `x`, guard `{test: c, holds: true}` | value `y`, guard `{test: c, holds: false}` |
| `if c: n = x` / `else: n = y` | write `x` under `c` true | write `y` under `c` false |

`a or b or c` chains (`b` under `a` false, then `b` true/false). The guard of each arm is built
by the existing `_guard(test, holds, scope)` (it already does this for IfExp arms).

(a) FIELD (and module name): existing form, no new concept. The scanner writes ONE
`field_write` per arm, each with `guards = outer guards + the arm's guard` (as the `if` arm
writes already do, R1). The walk reads it with the existing chain: `_binding_writes` ->
`_ran` / `_tested` / `_decided` (R2 per caller path) -> `_under` (`_WRITTEN_UNDER`, the row's
condition where not decided).
  Two gaps in that chain for this use:
  - `_ran` (`:8285-8299`) does NOT decide a write's test on a non-empty trail (OI-563, the
    weblate cost): an instance field (`self.url = u or D`) would come out as two writes, both
    "not evaluated", and the `u` arm on the `C()` path reads `None`. Fix inside R2, no new rule:
    where the guard's `value` IS the written value (`a` arm of `a or b`, `a and b`), decide it on
    the ANSWER the walk already got for that arm (`_truth(answer)`; `None`, `""`, `0`, `False`,
    empty written list are false). No second walk, so no OI-563 cost. A test on another value
    (`c` of `x if c else y`) stays as today (decided on the shared upward path, else
    "not evaluated").
  - `_binding_writes`' merge arm (`:8418`) is type-reader only; with one write per arm it is no
    longer needed for these shapes (it stays for unguarded merges).

(b) LOCAL (inlined into a call argument): the guard form CANNOT carry it today. A local has no
fact; its value is copied into the argument as a `merge`, and `CallArgument` has no `guards`.
Smallest new thing (a FORMAT change, needs the user): `guards` on each candidate of a `merge`
argument, the same `CallGuard` list and rules as `field_write.guards`. Why the existing forms
fail: guards sit on facts (call, write, return), and the call is ONE fact for both arms; writing
the call twice would claim two calls. The walk reads a guarded merge in `_merged` exactly as
`_binding_writes` reads guarded writes: per candidate `_tested` (R2 per caller path) + the
self-decide rule above, then `_under`-style naming of the undecided test. Each candidate is read
on its own path; a non-literal arm is followed (parameter to callers, etc.), so a literal beside
a parameter is no longer ONE `non_enumerable` (ruling 7 stays for UNGUARDED merges: JVM, and
Python merges with no test: `try`/`except`, loop joins).
Also needed: `single_call` must walk a `merge` url/channel argument (add it to
`assembled_kinds`, `single_call.py:853`); fluent's slot reader to be checked the same way.

What replaces the PR #139 None-drop (`_typed_candidates`): the `a` arm of `a or b` is read only
where `a` is true; `None` is false by `_truth`, so the `None` side drops by R2, per path, for
the value reader and the type reader alike. Where `a` is not decided (an object of a type, an
undecided parameter), both arms stay, each on its path (the owner is still read; B1 then
decides whether rows are minted). `x if c else None` keeps its `None` arm under `c` false:
that is a real path (A10 remains for that shape).

A10 (lazy init `if self.p is None: self.p = P()` in `send`, `self.p = p` in `__init__`): the
"written with no test, then again under a test in the same method" row covers it only when both
writes are in ONE method. Across `__init__` and `send` it needs the flow fact that the read
after the `if` is under `not (self.p is None)` for the plain write; not covered by this group's
fix. Dependency, not solved here.

Values (URLs, topics) after the fix, examples:
- local_or: `go()` -> `u` arm false on that path (default `None`) -> `GET d.example /p`
  `resolved`; `go('https://e…')` -> `u` arm true, `d` arm false -> `GET e.example /q`.
  Two rows, each exact, each on its caller path (rule 1).
- ifexp_lits with `c` a parameter no caller fixes: two rows, each with the condition "`c` is
  true/false", "not evaluated".
Owners: two_owners (`requests.Session() if c else httpx.Client()`) -> two bound rows, each
under its arm's test -> B1.

### (4) How it could give a wrong `resolved`, and the guard

- An arm read on a path where its test is false: prevented by R2 + the self-decide rule; an
  undecided arm is never plain: its path names the test (`_WRITTEN_UNDER`), and the row has the
  condition.
- Cross pairing: two reads of one local in one call (`f(url, url)`) must take the same arm.
  Each arm's `_WRITTEN_UNDER` context differs (different guards), so `_combine` would NOT stop
  `(a-arm, b-arm)`. Keep the `_BRANCH_OF` choice step (context = method + candidates) on each
  arm as `_branched` does today; with it the pairing is refused.
- A truth the walk cannot know (an object with `__bool__`/`__len__`): `_truth` already returns
  None for any non-literal -> undecided -> condition, never dropped, never decided.
- `a or b` where `a` is a list the code changes later (`escapes`): `_truth` refuses `inexact`,
  `narrowed`, `declared` answers -> undecided.

### (5) Counts

- Measured (probe): 5 of 5 value shapes give ONE `unresolved` row today; owner_or is `resolved`
  only through the None-drop.
- Proxy (pins, project files): field writes whose value is a `merge`: 1,294 (home-assistant
  917, weblate 106, zulip 59, redash 52, ctfd 34, mealie 31, radio-transcription 24, bookwyrm
  19, tecken 19, healthchecks 15, dispatch 10, socorro 8). Call sites with a `merge` argument in
  a method that has an outbound row: 87 (home-assistant 28, radio-transcription 17, tecken 14,
  ctfd 11, redash 9, zulip 5, socorro 2, bookwyrm 1). Outbound rows not `resolved`: 300 in all.
  How many of these change is NOT measured (needs the build).
- Named in the audit: radio-transcription `normalization/processor.py:496`, `:545`.

### (6) Dependencies

- `single_call` walking a `merge` argument (independent, small; also fixes TV:3361's shape for
  Python locals).
- B1 (two owners from two arms give no row until B1).
- The merge-candidate `guards` (format change) is the user's decision; fields need none.
- A10 across methods: separate.

---

## B1: several known owners give one row each; an open path stays unknown

### (1) Today

`effective_calls.py:428-468` `bound_positions`: a site counts only where EVERY
`bound_receivers` row has an owner AND `resolution == 'resolved'` AND there is one owner.
`_tier` (`receiver_binding.py:784`) makes every row of a site with 2+ owners `narrowed` and every
row of a site with an open path `partial`. So both are dropped. Probe: two_owners,
two_owners_param, owner_plus_open give NO row. The written-union rule (`_members`, "one row
each, `narrowed`") is dropped by the same gate.

Readers of `bound_positions` (all take ONE owner per site):
- `engines/single_call.py:481` (`bound_owner = {position: owner}`),
- `engines/fluent.py:2805` `_bound_owners` -> `dict[site, owner]` (`:2725` mounts, `:5122`
  router object),
- `shapes/arguments.py:1513` `bound_call_site_index` (`owned[position] = {... "owner": owner}`),
- `values.py:1970` `ValueIndex.bound_owners` (`_identity_matches`, `:7098`).
`call_edges.py:171` has its OWN `_bound_owners` and already gives one edge per owner with the
binding's tier: the call graph is multi-owner today; only the catalog engines gate.

### (2) Role, rows

- Role: a JVM virtual call whose static type has several implementations: the call graph gives
  one edge per candidate (CHA, `call_edges`), and a catalog matches the declared owner or a type
  that inherits the method (`Dispatch.heirs`). The JVM never needs a bound owner (its facts name
  every owner; `bound_positions` is empty on JVM).
- Looked up: "Branches": "Two literals on two branches | both, each `narrowed` | TV:3361";
  rule 3 "Enumerable is exact. Members that are written constants give one path each. A set that
  cannot be listed gives ONE `unresolved`"; `receiver_binding.py` docstring: "A receiver that is
  a parameter whose written type is a union is each member of the union, one row each,
  `narrowed`". Owners in catalog rows: searched "Role -> existing catalog word(s)",
  "Which handler answers": no row.

### (3) Smallest fix (existing mechanisms)

`bound_positions`: keep the map `owner -> positions`, but take every row with an owner, at any
tier; a position may be listed under several owners. Keep with it the site's tier
(`call_edges._bound_owners` already reads it the same way). Each engine:
- single_call: `bound_owner` becomes `position -> tuple of owners`; the loop visits a bound site
  once per owner that is in this catalog's `owners` (or their heirs). The row's resolution is
  the lower of the address tier and the binding tier: `narrowed` where the site has 2+ owners or
  functions (`_narrowed_if`, the existing call), and for a site with an open path see (4).
- fluent: `_bound_owners` -> `site -> tuple`; `:2729` `owned` once per owner; `:5122` any owner.
- `bound_call_site_index`: index the site under each owner (a site in two `positions_by_owner`
  lists).
- `ValueIndex.bound_owners`: `site -> tuple`; `_identity_matches` matches if ANY owner matches.
Row identity with two owners: no new identity. Outbound rows are identified by (protocol,
direction, method, path, caller, peer) and the insert guard (`derive_call_endpoints.sql:139`,
`insert_endpoints.sql`) refuses a second row with the same identity (earlier catalog wins). Two
owners in two catalogs (`requests.Session` / `httpx.Client`, same address) -> ONE row (same wire
identity; the call is one call to one address); two owners of different protocols
(Redis vs Pub/Sub) -> two rows, one per catalog. Two owners in one catalog -> one row.

### (4) Wrong `resolved` risk

- A known owner is real on its path; a row for it is never false about that path. The risk is
  the TIER: a row minted `resolved` while another path gives another owner or none would say
  "this call always goes here". Prevent: the row takes the binding tier, as `call_edges` does
  for edges (precedent, not new): 2+ owners -> `narrowed`; an open path -> NOT `resolved`.
  Which tier for "known owner + open path" (`narrowed` or `partial`) is a truth-rule choice:
  `partial` on a single_call row today means a hole in the address. This is the one decision
  for the user; the rest is existing mechanism.
- Dead paths: a `None` path (A10) is owner None, so it never mints a row; a path that does not
  run but names a class still gives a row at `narrowed`/`partial`, never `resolved`.
- Library code sites (aiohttp `test_utils.TestClient`) are in `bound_receivers` too; rows must
  stay project-only as today.

### (5) Counts (measured on pins, SQL on `bound_receivers` x catalog (owner, method) pairs)

- Sites with 2+ known owners (`narrowed`) whose owner+method a catalog names: 0 on all 12 pins.
- Sites with an open path AND a catalog owner (`partial`): 13 = home-assistant 12 (aiohttp
  `ClientSession` get/post/put/request/ws_connect; open paths: 11 `escapes` through
  `Entity#add_to_platform...` callers, 1 `not_readable`; about 3 of the 12 are in aiohttp's own
  `test_utils`), radio-transcription 1 (`RemoteTextEvaluator#_fetch_rules`, `httpx.Client.get`,
  open path `external`). So about 10 new rows, all non-`resolved`.
- All sites gated (any owner): narrowed 2,245 / partial-with-owner 14,267 sites (most are not
  catalog calls).

### (6) Dependencies

None to build. A9 (two arms with two owners) and A1-A16 feed it. The tier for an open path
needs the user.

---

## OI-590: own-object reads through a helper on `self` pair across classes

### (1) Today

`_own_read` (`values.py:8580`): reads are grouped per `key = (reader, _frame_of(frames,
reader))` and the per-class step is `_Step((_OBJECT_OF, *key, ("self",)), named)`. `self.verb`
in `Base.go` and `self.url` in `Base.build_url` have different `reader`s -> different keys ->
not grouped (`_together`), different step contexts -> `_combine` does not hold them to one
class. Probe oi590: 4 `resolved` rows, `GET b/q` and `POST a/p` are calls no object makes.
Facts: `self.build_url()` is `virtual`, owner `app/main/Base#`, no `receiver`,
`receiver_parameter` or `receiver_field` (`calls.py:1675-1676`).

### (2) Role, rows

- Role: Java `this.getUrl()` called inside `go()`: the getter's `this` is the caller's `this`.
  The JVM's own-object read is the same `_own_object` / follow-the-object ruling 1 ("Two reads
  on one receiver are one object"); on the JVM `invokevirtual` on `aload_0`.
- Looked up: "Fields, builders, callables, inheritance" -> rule 6 "A field is read per object
  and per write (TV:4428, TV:4441)"; rule 1 "The unit is the path, not the position ... Never
  the cross product". `_built_as` already treats "a `special` call with no receiver ... is made
  on the caller's own object" (the JVM `super`/private-on-`this` role).

### (3) Smallest fix (existing mechanism)

Carry the object key through a call on `self`: the own-object key of a method entered by a call
whose site is `virtual` with no receiver / receiver_parameter / receiver_field and whose owner
is the caller's class or an ancestor (the `self.m()` shape; `special` with no receiver for
`super().m()`) is the CALLER's key, recursively (`_object_key(reader, frames)`). Use it in
`_own_read` for both `_own_reads` (so `read_together` groups `verb` and `url` under
`Base.go`'s execution) and the `_OBJECT_OF` step context. Class groups: computed over the OUTER
key's own classes, and each inner read resolves `(_BINDING, symbol, classes & own(inner
reader))`; an empty intersection gives nothing on that class (an override in that class runs
instead, and the dispatch walks that override on its own path). No new step kind, no fact.

### (4) Wrong-row risk

- A `self.m()` dispatched to an override in a subclass: the override's own classes are a subset;
  the intersection keeps one class per path, never two.
- A nested function closing over `self` already maps to its outer method (`_own_classes`); the
  key must do the same (else it splits again; that gives the old pairing, never a new lie).
- More classes than `PATH_CAP`: `non_enumerable` as today.

### (5) Counts

Proxy (pins): methods with an outbound row that pass a value from a `self.m()` result beside an
own-field read in one call: 4 (home-assistant 1, mealie 1, radio-transcription 2). Not checked
whether their classes have 2+ subclasses writing the fields (a wrong row needs that). Estimated
wrong rows on pins: 0-4.

### (6) Dependencies

Shares `_own_read` with OI-591; do them in one change.

---

## OI-591: a field written by a non-constructor method, objects of two subclasses

### (1) Today

`self.url` in `Base.go` is an own-object read; per class, `_own_kept` / `_class_values` /
`_shadowed` take class attributes and constructor writes per class, but a write in a setter
(`configure`) is every object's: `_binding_writes(own_classes=...)` filters by `_built_as`,
which follows the crossing into `configure` (`b.configure(...)`, a `virtual` call with a
receiver value) and answers "Anything else is not told apart: True" (`values.py:8033`). Probe
oi591: 4 `resolved` rows, 2 lies.

### (2) Role, rows

- Role: Java `Row a = new Row(); a.setCron("A")` -> JVM getter walk `_object_writes`
  (`values.py:8739`): "what each CALL of another writing method writes, where that call was made
  on `C`: a setter's parameter is the argument at that call. A call made on an object the walk
  cannot place may be made on any object, so it stays for every `C`, INEXACT."
- Looked up: rule 6 "A field is read per object and per write"; follow-the-object ruling 1 (memory
  "Follow-the-object rulings"). Searched "Fields, builders, callables, inheritance" for setters on
  Python own objects: no row.

### (3) Smallest fix (existing mechanism)

In `_built_as`, for a `virtual` call with a receiver (value id, field, parameter), follow the
receiver to its constructions with the object walk `_object_writes` already uses (`_objects`),
and answer `classes & {class of each construction (special) / class and below (virtual <init>)}`.
That is the `_object_writes` role reused for the Python own read. An end that is not a
construction (an object from outside, a parameter nothing binds): keep the write for every class
but mark the answer `inexact` (the JVM rule), so the row is `partial`, never `resolved`.
Probe expectation: `GET a/p` on Base, `POST b/q` on B.

### (4) Wrong-row risk

- Today's `True` for an unplaced receiver is itself the lie source (same pairing); the fix
  replaces it with `inexact` (lower tier), which can only lower tiers.
- A setter called on `self` inside another method of the class (`self.configure(x)`): the
  receiver is the own object -> use the OI-590 key (the call's class set), not `_objects`.
- Cost: one object walk per setter call crossed (GUIDELINES §8.7): bound it as `_object_writes`
  does (`self._index.constructed` check: skip when nothing builds the type); measure on
  weblate/home-assistant before merging.

### (5) Counts

Proxy (pins): fields written from a parameter by a non-constructor method AND passed directly as
an argument in a method with an outbound row: 0 on all 12 pins (misses reads through a local or
a helper). Estimated wrong rows on pins: 0 or near 0. The fix matters for correctness, not yield.

### (6) Dependencies

OI-590 (the self-call key, for the `self.configure()` case); `_objects` from the JVM getter walk.
