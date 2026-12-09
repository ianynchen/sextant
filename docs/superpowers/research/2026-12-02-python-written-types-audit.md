# Audit: places where the code states the answer and Sextant does not give it

Date 2026-12-02. Read-only. Code read at HEAD `e85ef0df` (`git show HEAD:` for `values.py`,
`receiver_binding.py`, `effective_calls.py`; the working tree for `ingress/extract/python/*`,
which has no change against HEAD). Docs read from the working tree (the Task 7 worker changes
`M04-resolver.md` and `value-reading-scenarios.md`; that diff is noted where it matters).
Nothing was run.

Rule used to count a place: the WHOLE chain is in code Sextant reads, and the type or value is
written there. A place where the answer depends on run-time input, on code that is not scanned,
or on a library body that is not read is NOT counted (section "Checked and not counted").

"Task 7" = the fix in progress on `cov/python-pubsub` (USER RULING 2026-12-02 in `progress.md`):
trust a written parameter type, a written return (also through `(func: F) -> F`), a field written
from either, and `a or b`.

## Summary

23 places. 17 are about the TYPE (the owner of a call), 6 about a VALUE.

| # | Place | HEAD location | Task 7 covers it? |
|---|---|---|---|
| A1 | written parameter type stands BESIDE an open caller path (R40) | `values.py:7448-7473` (`_open_filled`) | yes |
| A2 | written return stands beside a body path that ends `external` | `values.py:6609`; `calls.py:2216-2229`, `:3366` | yes |
| A3 | a decorated function loses its written return | `values.py:6565`, `:6640`; `structure.py:1126-1140`; `imports.py:827`, `:889` | only `(func: F) -> F` |
| A4 | a function reached through `__call__` on a value takes no written return | `values.py:6475-6500`, `:6596` | no |
| A5 | a function's own type variable is never filled | `values.py:7400-7446` (`_mapped`, class parameters only), `:3708` | only the decorator form |
| A6 | a class-body attribute annotation of a library class gives nothing; an `external` write stays beside a project one | `values.py:7605-7640`, `:7385-7395` | no |
| A7 | `self.x: T = v` in a method: the annotation is dropped | `structure.py:436-447`, `:1115-1123`; `calls.py:544-548` | no |
| A8 | object from outside: a field written from a typed constructor parameter has no type | `values.py:7714-7748` (`_from_outside`, OI-222) | only a getter's written return |
| A9 | a merge with no root (`a or b`, `x if c else y`, two branches) | `values.py:4816-4864` (`_branched`), `:8018` | type reader only |
| A10 | a `None` path to a receiver blocks the owner | `receiver_binding.py:565-578`, `:784-790` | only the `None` side of `a or b` |
| A11 | a syntax call (`x()`, `x[k]`, `for v in x`) on a declared value (R37) | `receiver_binding.py:533-547`; `typing_rules.py:385` | no |
| A12 | type arguments (`list[Client]`, `dict[str, Client]`) are not carried by the walk | `values.py:520-612` (`Answer`), `:3733` (`bound_owner`) | no |
| A13 | `typing.cast(Client, v)` gives no type | `calls.py:165-170` | no |
| A14 | `isinstance` narrowing only on a local in an `if` body | `calls.py:1201-1255` | no |
| A15 | a member module that imports its own files by the full package path | `imports.py:296-300` (`owns`) | no (shape 5, open) |
| A16 | an overloaded `__get__` gives nothing (R2-1) | `values.py:1978`, `:7476-7520` | no |
| B1 | the engines take a bound owner only at `resolved` with one owner | `effective_calls.py:448-456` (`bound_positions`, R9) | no |
| C1 | an untyped parameter that holds a string literal `escapes` when handed to a call | OI-497 (the window rule) | no |
| C2 | a held list handed to a module helper that appends known values `escapes` | OI-559 | no |
| C3 | a helper entered twice on one path: the inner value is `not_readable` | OI-558; rule 1 of `value-reading-scenarios.md` | no |
| C4a | a registration in a loop over a WRITTEN list | ruled not supported 2026-11-23 | no |
| C4b | a dict lookup by a CONSTANT key | ruled not supported 2026-11-23 (OI-504) | no |
| C4c | the keywords of a `**kwargs` parameter | ruled not supported 2026-11-23 (OI-503) | no |

Of these, C4a-c are the user's own "not supported" rulings, and A3/A5/A8/A9/A10 are covered only
in part by Task 7. Every A place ends in `partial` or `unresolved` binding rows, and B1 turns
any of those into NO catalog row: one cause of a missing row can be any of A1-A16.

## A. The written type is set aside

### A1. Written parameter type stands beside an open path (R40)

- `values.py:7448-7473` `_open_filled`; the test at `:7466`. Ruling R40 (`M04-resolver.md`):
  "The written type is the code's own statement and replaces nothing; it holds on every path into
  the parameter".
- Example:
  ```python
  class Events:
      def __init__(self, publisher: pubsub_v1.PublisherClient):
          self.publisher = publisher          # nothing in the module calls Events(...)
      def send(self, data):
          self.publisher.publish(TOPIC, data)
  ```
- Sextant: `external` + `PublisherClient` (`declared`) -> `partial` -> B1 gives no row. A direct
  `publisher.publish(...)` in `__init__` is `resolved` (the scanner owns it, `calls.py:2236`).
- Stated: yes, the annotation.
- Affects: radio-transcription `transcription/processor.py:292`, `evaluation/processor.py:164`
  (`task-6-report.md` table; `task-7-report.md` shapes 1 and 3).

### A2. Written return beside an `external` body path

- `values.py:6609`: "A path the body answers from code not scanned (`return Mock()`) is an answer
  of its own: it stays beside the declaration, which may not hold for it." The scanner leaves the
  owner open for any project function's written return: `calls.py:2216-2229` ("it names no owner
  (the body's returns run, and the resolver follows them)"), `_hinted` at `:3366`.
- Example:
  ```python
  def get_publisher() -> pubsub_v1.PublisherClient:
      return pubsub_v1.PublisherClient.from_service_account_file(PATH)   # return not read
  get_publisher().publish(TOPIC, b"x")
  ```
- Sextant: `external` + `declared` -> `partial` -> no row.
- Stated: yes. Note: the ruling's own example, `return Mock()`, is test code, which Sextant never
  reads (ruling "test code is skipped").
- Affects: radio-transcription `common/gcp_helper.py:470` through OI-222 (`task-7-report.md`
  shape 4).

### A3. A decorated function loses its written return

- `values.py:6640` (`_declared_answers`) and `:6565` (`_self_answers`): "A decorated name holds
  what its decorators made (`f = dec(f)`) ... its call is that value's, which the function's own
  declaration does not describe." Scanner side: `structure.py:1126-1140` ("a decorated one has
  none"), with only BARE `functools.cache`/`lru_cache` at module level kept (`imports.py:827`,
  `CALL_THROUGH`). OI-459 (tenacity `retry`), OI-461 (`@lru_cache` called in its own file).
- Example:
  ```python
  def fork_checked[F](func: F) -> F: ...          # project decorator, written to keep the type
  @fork_checked
  def get_publisher(self) -> pubsub_v1.PublisherClient: ...
  self.get_publisher().publish(TOPIC, b"x")

  @retry(stop=stop_after_attempt(3))              # tenacity: written Callable[[WrappedFn], WrappedFn]
  def get_client() -> storage.Client: ...
  ```
- Sextant: `not_readable` + `escapes` beside the typed paths -> `partial` (`task-7-report.md`,
  table row `@fork_checked`).
- Stated: yes where the decorator's written signature keeps the type (`(f: F) -> F`, a factory
  returning `Callable[[F], F]`). NOT stated for `@lru_cache(maxsize=1)`: stdlib `functools.py`
  writes no types, and the probe states only the bare form.
- Affects: radio-transcription shapes 1 and 3 (`task-7-report.md`).

### A4. A function reached through `__call__` on a value takes no written return

- `values.py:6475-6500` (`_bound_returns`, the `bodies` branch reads returns with no
  `_typed_returns`) and `:6596` ("Only a call that names the method takes its declaration: a
  `__call__` that reaches a function's body through a value ... gives what the wrapper returns").
- Example (the wrapper's call of the CAPTURED function, whose result is that function's own):
  ```python
  def logged(f):
      @functools.wraps(f)
      def inner(*a, **k):
          return f(*a, **k)                       # __call__ on the captured f
      return inner
  @logged
  def get_publisher() -> pubsub_v1.PublisherClient:
      return make_publisher()                     # library call, return not read
  get_publisher().publish(TOPIC, b"x")
  ```
- Sextant: `external` from `f`'s body; `-> PublisherClient` not read -> no owner.
- Stated: yes. The rule is right for the wrapper's own result, but here the value called IS `f`.
- Affects: not measured.

### A5. A function's own type variable is never filled

- `values.py:7400-7446` `_mapped` / `_mapping`: only a CLASS's type parameters, through the
  owner's written parents. `_declared_classes` (`:3708`) then drops the unfilled variable ("a type
  variable"). `task-7-report.md`: "The walk does not read function type variables today".
- Example:
  ```python
  class Container:
      def get(self, kind: type[T]) -> T: ...
  container.get(pubsub_v1.PublisherClient).publish(TOPIC, b"x")   # T is the argument
  ```
- Sextant: no declared answer for `T` -> the receiver path is unresolved.
- Stated: yes (the written signature and the argument). The scanner's direct read of a LIBRARY
  method may fill it through `libraries.call_returns(argument_types=...)` (`calls.py:2031`); not
  checked.
- Affects: not measured.

### A6. Class-body attribute annotation of a library class

- `values.py:7605-7618` `_plain_attribute`: "a library class's methods are not read here, so it
  may be [a descriptor]" -> `_declared_field` (`:7633`) returns nothing when the declared class is
  not scanned. And `:7385-7395`: an `external` write answer stays beside the declared type.
- Example:
  ```python
  class Events:
      publisher: pubsub_v1.PublisherClient        # PEP 526, instance variable
      def __init__(self, publisher):              # untyped, nothing calls Events(...)
          self.publisher = publisher
      def send(self, data):
          self.publisher.publish(TOPIC, data)
  ```
- Sextant: `external` only (no declared row at all) -> `unresolved`.
- Stated: yes. `__get__` runs only for an object found ON the class (the walk's own review R2-2,
  `_class_body_only`); an instance variable with no class-level object of that class is never a
  descriptor read, so the reason does not apply here.
- Affects: not measured. A1's fix does not reach it (the parameter is untyped).

### A7. `self.x: T = v` in a method: the annotation is dropped

- `structure.py:446-447`: an `Attribute` target goes to `_store` and the computed `written` type
  is not kept; `declared_types` (`structure.py:1115-1123`) reads only class-body `Name` targets;
  `calls.py:544-548` keeps local `x: T` only.
- Example:
  ```python
  def __init__(self, settings):
      self.publisher: pubsub_v1.PublisherClient = build_publisher(settings)   # library call
  def send(self, data):
      self.publisher.publish(TOPIC, data)
  ```
- Sextant: the write's value is `external`; no declared field -> `unresolved`.
- Stated: yes (PEP 526 allows the annotation on `self.x` in a method).
- Affects: not measured.

### A8. Object from outside: a field written from a typed parameter

- `values.py:7714-7748` `_from_outside` (OI-222): "A write a setter or a constructor's PARAMETER
  makes is a value for the object that call was made on, and nothing ties that object to this
  one". The write is dropped for EVERY reader, the type reader too.
- Example:
  ```python
  class AppContext:
      def __init__(self, publisher: pubsub_v1.PublisherClient, topic: str):
          self.publisher = publisher
  def handle(event, ctx: AppContext):             # called by the framework
      ctx.publisher.publish(ctx.topic, event.data)
  ```
- Sextant: `external` -> no owner.
- Stated: the TYPE yes (every `AppContext` gets `publisher` from a parameter written
  `PublisherClient`); the VALUE no (OI-222 is right for `ctx.topic`).
- Affects: radio-transcription `gcp_helper.py:470` for the lazy getter form (`task-7-report.md`
  shape 4); Task 7 covers that form only through the getter's written return.

### A9. A merge with no root

- `values.py:4816-4864` `_branched` (ruling 7): "Any other merge with no root is
  `non_enumerable`"; a field or local written from a merge: `values.py:8018` (the last `else` of
  `_binding_writes`, `not_readable`).
- Example:
  ```python
  self.publisher = publisher or pubsub_v1.PublisherClient()
  topic = topic or settings.DEFAULT_TOPIC         # value reader
  ```
- Sextant: one `not_readable` / `non_enumerable` row.
- Stated: yes, each candidate is a closed list member ("enumerable is exact"). Task 7 fixes the
  TYPE reader only ("a value is read as before", doc diff); the VALUE side stays.
- Affects: radio-transcription `normalization/processor.py:496`, `:545` (`task-6-report.md`).

### A10. A `None` path to a receiver blocks the owner

- `receiver_binding.py:565-578`: an `absent` end is a `not_readable` row "receiver of X is None on
  this path"; `_tier` (`:784-790`) then makes the site `partial`. Compare `_members`
  (`:607-615`): a written union LEAVES `None` OUT ("None has no {name}, so it is left out").
- Example:
  ```python
  def __init__(self, publisher: pubsub_v1.PublisherClient | None = None):
      self.publisher = publisher
  def send(self, data):
      if self.publisher is None:
          self.publisher = pubsub_v1.PublisherClient()
      self.publisher.publish(TOPIC, data)
  Events()                                        # a caller that leaves the default
  ```
- Sextant: `PublisherClient` + "None on this path" -> `partial` -> no row.
- Stated: yes. A method call on `None` raises, so the `None` path is code that does not run
  (memory "code that does not run is low value"); the other paths name the type.
- Affects: radio-transcription shape 2 (`task-7-report.md`, rule (ii)); Task 7 covers only the
  `None` side of `a or b`.

### A11. Syntax call on a declared value (R37)

- `receiver_binding.py:533-547`: "A declared type does not say whether the value is the class or
  an instance of it (the facts write `type[X]` as `X`)". The facts lose it at
  `typing_rules.py:385` (`type[X]` read as `X`), though the scanner knows it
  (`typing_rules.is_class_object`, `calls.py:3342-3363` keeps `TYPE_OF` for its own use).
- Example:
  ```python
  def __init__(self, handler: Handler):           # Handler defines __call__
      self.handler = handler
  def on_message(self, m):
      self.handler(m)                             # __call__ on a declared value
  ```
- Sextant: `not_readable` with the R37 detail.
- Stated: yes; the annotation is `Handler`, not `type[Handler]`.
- Affects: not measured. A1's fix makes more answers `declared`, so this place gets more hits.

### A12. Type arguments are not carried by the walk

- `values.py:520-612` `Answer` has no type arguments; `bound_owner` (`:3733`) is a symbol. A
  `__getitem__` / `__next__` return written `_VT` / `_T` is filled only from the owner's written
  parents (`_mapped`), never from the receiver's own `dict[str, Client]`.
- Example:
  ```python
  def __init__(self, clients: dict[str, pubsub_v1.PublisherClient]):
      self.clients = clients
  def send(self, name, data):
      self.clients[name].publish(TOPIC, data)
  ```
- Sextant: no owner (R37 first; without R37 the `_VT` has no answer; A6 also drops `dict` itself
  for a class-body annotation, since `builtins/dict#` is a header).
- Stated: yes; the element type is written, whatever the key is. The scanner reads the same
  type on a direct read (`calls.py:2326`, `_returns_on`).
- Affects: not measured.

### A13. `typing.cast(Client, v)`

- `calls.py:165-170`: `cast`'s argument 0 is read as a type form ("The arguments the language
  reads as a type expression"), but its result gets no type: stdlib `typing.py:2308` is
  `def cast(typ, val):` with no annotation, and no value model states it.
- Example: `cast(pubsub_v1.PublisherClient, registry["pub"]).publish(TOPIC, b"x")`.
- Sextant: the receiver is a library call with no read return -> `external`.
- Stated: yes, argument 0 is the user's written type.
- Affects: not measured.

### A14. `isinstance` narrowing

- `calls.py:1201-1255`: "A class the file does not name, a name that is not a local, or anything
  else narrows nothing" - only an `if` test on a LOCAL, in that `if`'s bodies.
- Example:
  ```python
  assert isinstance(self.publisher, pubsub_v1.PublisherClient)
  self.publisher.publish(TOPIC, data)
  # also: if not isinstance(p, PublisherClient): raise TypeError ... ; p.publish(...)
  ```
- Sextant: no narrowing; the owner comes from the writes (A1-A10 apply).
- Stated: yes.
- Affects: not measured. Low.

### A15. A member module that imports its own files by the full package path

- `imports.py:296-300` `owns`: the path is matched against the member module's own root, so
  `from backend.pipeline.transcription.processor import X` inside the member
  `backend/pipeline/transcription` is not the module's file, and an annotation through it names
  no class the workspace knows.
- Example: radio-transcription `common/gcp_helper.py`:
  `from backend.pipeline.common.clients.pubsub_client import PubSubClient`.
- Sextant: one `external`, no type at all (`task-7-report.md`, last table row; the parameter
  has no caller because no edge reaches `<init>`).
- Stated: yes; the import runs, so the file it names is the one scanned.
- Affects: radio-transcription member pins, shapes 1, 3, 4 (`task-7-report.md` §3; "Shape 5
  still open" in `progress.md`).

### A16. An overloaded `__get__` gives nothing (R2-1)

- `values.py:1978`: "which one a read runs is not read here, so none is taken";
  `_through_descriptors` `:7476-7520`. The scanner picks the overload on its direct read
  (`calls.py:2120-2135`, `_read_through` with `[receiver, None]`).
- Example: a class attribute whose descriptor writes `@overload def __get__(self, obj: None,
  owner) -> Self` and `@overload def __get__(self, obj: Model, owner) -> T`; a read on an
  instance.
- Sextant: `not_readable`.
- Stated: yes (the overloads and the instance read). Low; not measured.

## B. The engines

### B1. A bound owner only at `resolved`, one owner

- `effective_calls.py:448-456` `bound_positions` (R9): "only where EVERY path the binding read
  names one and the same owner, at `resolved`". `single_call.py:481` and, through
  `_bound_owners`, `fluent.py:2805-2813` read this map.
- Example:
  ```python
  self.publisher = RedisPublisher() if settings.REDIS else PubSubPublisher()   # or a param
  self.publisher.publish(TOPIC, data)          # written `RedisPublisher | PubSubPublisher`
  ```
- Sextant: two `narrowed` rows in `bound_receivers`, no catalog row for either owner.
- Stated: yes, a closed list ("enumerable is exact": one row each). Also the gate that turns
  every `partial` of A1-A16 into a missing row ("Any `partial` binding gives no catalog row",
  `task-7-report.md`).
- Affects: every A row above.

## C. A value chain in the code is set aside

### C1. A string literal held by an untyped parameter `escapes`

- OI-497: "an untyped value handed to a call before its use answers `escapes`, though an
  immutable value (a string) cannot be changed by the call" (the window rule).
- Example: `def send(topic): log.info(topic); client.publish(topic, b"x")`, called
  `send("orders")`.
- Sextant: `escapes`. Stated: yes; `str` is immutable by the language, not by a library model.

### C2. A held list handed to a module helper that appends known values

- OI-559: "a held list handed to a module helper that changes it answers `escapes` ..., where the
  helper's `append`/`extend` of known values could be read as a builder's helper calls are".
- Example: `routes = [a]; add_admin(routes)` with `def add_admin(r): r.append(b)`.
- Sextant: `escapes`. Stated: yes, the helper is module code.

### C3. A helper entered twice on one path

- OI-558, rule 1 of `value-reading-scenarios.md`: "a value read through that helper on that path
  is `not_readable`".
- Example: `f(1)(f(2)(v))` reading a value inside `f`.
- Sextant: `not_readable`. Stated: yes, both calls and their arguments are written.

### C4. Ruled not supported 2026-11-23 (the user's rulings; listed for the count only)

- C4a, a registration in a loop over a WRITTEN list: `for r in REDIRECTS: urls += [path(...)]`.
  `value-reading-scenarios.md` "Cases with no rule": 6 places over written values (zulip 4,
  redash 1, home-assistant 1); zulip: 22 rows with no path stand for 149 Django patterns.
- C4b, a dict lookup by key, where the key is a constant (`HANDLERS["orders"]`): OI-504; zulip
  `rest_dispatch`, 295 routes, 829 (method, route) pairs (there the key is the request method,
  so that measured case is run-time input; only the constant-key form is stated).
- C4c, the keywords of a `**kwargs` parameter (`rest_path("realm", GET=f, PATCH=g)`): OI-503;
  zulip, the same 295 routes, one any-method row each, `partial`.

## Checked and not counted

- OI-422 ("fluent or combinator chain on such a field is still unowned", also the sentence in
  `M04-resolver.md` "`fluent` and `combinator` ... do not see this map"): stale. `fluent.py`
  reads `bound_positions` (`_bound_owners`, `:2725`, `:5122`; `shapes/arguments.py:1513`), and
  every `style: combinator` catalog is a JVM one (javalin, ktor, spring), whose facts name every
  owner. Only B1's gate remains.
- `PATH_CAP` 256, the 8 binding rounds, `WALK_BUDGET`, depth 80: work bounds (rule 10), not set
  aside.
- `_namespace` `beyond` (`values.py:7665-7700`): a parent class not read may write the
  attribute; that code is absent.
- `= None` default with no caller passing a value (R16): the code states `None`; no row is right.
- A union holding `Any` or `object`, a `TypeVar` with no binding, two parents giving one class two
  type arguments (`_mapping` conflict): the code does not state one closed list.
- `@lru_cache(maxsize=...)`: stdlib writes no types (A3 note).
- OI-512 (`x.index(v)` makes a list `escapes`) and OI-514 (`d[k] = obj` hands on): whether the
  library method changes the value is library semantics (rule 4), not code read.
- `_from_outside` for VALUES (OI-222): the value of a field on an object from outside is run-time
  data.
