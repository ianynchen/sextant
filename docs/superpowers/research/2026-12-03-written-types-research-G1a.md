# G1a: A3, A4, A5, A16 (read-only research, 2026-12-03)

Code read at `fix/python-written-types` = main `d27a9021` (PR #139 merged) + one docs commit.
Nothing in the repository was changed or run. Scripts and raw output are in this folder:
`scan_g1a.py` (AST scan of `examples/py-*`, test code and migrations skipped), `scan.json`,
`ws_a3.py` + `ws_a3.json` (workspace query), `classify.py` (joins the workspace rows with the
decorators in the source).

Workspaces: the 12 `examples/py-*/.sextant/workspace.duckdb`, built 2026-12-03 09:26-09:51 (at or
very near the PR #139 head; radio-transcription shows the #139 `fork_checked` fix as `resolved`).
py-netbox, py-polar, py-saleor, py-zentral, py-rag-playground have no workspace: AST counts only.

**Measured query (A3/A4)**, `ws_a3.py`: a site S with no owner in the facts whose receiver is the
result of a call T of a decorated module function (the method has a field twin `X#name.`, which
is how the scanner marks a decorated name) whose written return names a class; S is a "gap"
when `bound_receivers` does not give one owner at `resolved` on every path (B1's gate). The
decorator forms come from the source (`classify.py`).

Total gap sites: 518 (home-assistant 406, dispatch 37, zulip 7, mealie 9, weblate 6,
bookwyrm 3, radio-transcription 2), by decorator form:

| Decorator form | Gap sites | Item |
|---|---|---|
| HA `@callback` (written `(func: _CallableT) -> _CallableT`, the #139 form) | 237 | NOT A3: other causes (see A3 §1) |
| `@singleton(KEY)` (HA project factory, written overloads `-> Callable[[_FuncType[_T]], _FuncType[_T]]`), alone or with `@callback` | 99 | A3 project factory + A5 |
| `@lru_cache(maxsize=..)` / `@lru_cache(None)` (typeshed: `-> Callable[[Callable[..., _T]], _lru_cache_wrapper[_T]]`) | 72 | A3 library factory |
| tenacity `@retry(stop=..)` (written `-> Callable[[Callable[P, R]], _RetryDecorated[P, R]]`) | 29 | A3 library factory |
| bare `@cache` / `@lru_cache` | 15 | A3 (CALL_THROUGH exists in the scanner; residual cause not checked) |
| `@contextmanager` on a def written `-> Session` (wrongly; should be `Iterator[Session]`) | 8 | must stay unread (see A3 §4) |
| `tracer.start_as_current_span(..)` 3, django `cached_property` 3, `transaction.atomic` 1, `cache_with_key(..)` 1, `router.get(..)` 1, `fork_checked` 1 | 10 | untyped library / other |
| project untyped wrapper that returns `f(*a, **k)` (A4) | 0 | A4 |

---

## A3. A decorated function loses its written return (beyond `(func: F) -> F`)

### 1. What the code does today

- Resolver: `values.py:6764` `_declared_answers`; at `:6799-6803` a decorated name
  (`owner#name.` in `static_fields`) gives no declared answer unless `_keeps_type` (`:6831`)
  holds. `_keeping_call` (`:6842-6866`) accepts only: the producer of the name is a call with
  exactly ONE argument, every callee's written return is a type variable `F` and its parameter 0
  is written `F`, and the argument is the function (or another such call). So it covers
  `@d` with `def d[F](f: F) -> F` and nothing else: not a factory (`@d(x)`, the producer is a
  `__call__` on `d(x)`'s result), not `Callable[P, R] -> Callable[P, R]`, not a decorator whose
  written return is another generic (`_lru_cache_wrapper[_T]`, `_RetryDecorated[P, R]`).
- Scanner: `imports.py:827` `CALL_THROUGH` = bare `functools.cache` / `functools.lru_cache`, used
  by `calls_through` (`imports.py:900`) and `structure.py:1130` (module level only,
  `path is None`). `structure.py:1086`: "a decorated one has none" (no declared return in the
  header for a decorated def).
- Scanner, library call typing: `libraries.py:714` `_choose` (overload choice), `:778` `_filled`,
  `:812` `_solve` (a function's OWN type variables from argument types), `:833` `_match`.
  `_solve` matches only `TypeRef` argument types; a function value has no `TypeRef`, so a
  parameter written `Callable[..., _T]` or `Callable[P, R]` is never filled from a function
  argument.

Example measured in zulip (`zerver/tornado/django_api.py:71`):

```python
@lru_cache(None)
def requests_client() -> requests.Session: ...
resp = requests_client().post(tornado_url + "/api/v1/events/internal", data=req)
```

Facts: the `__call__` site has owner `functools/_lru_cache_wrapper#` (the scanner read typeshed
`lru_cache`), edge to `functools/_lru_cache_wrapper#__call__` with no body; the `post` site has no
owner; `bound_receivers`: `unresolved`, `external` ("receiver of post comes from code outside
the scanned module"). No row. Same for HA `get_instance` (`@functools.lru_cache(maxsize=1)`,
`-> Recorder`, 62 sites), dispatch `make_call` (tenacity `@retry(stop=.., retry=.., wait=..)`,
`-> SlackResponse`, 29 sites), HA `_get_manager` (`@singleton(DATA_MANAGER)`, 34 sites).

Note against the audit: the audit says `@lru_cache(maxsize=...)` is "NOT stated: stdlib
`functools.py` writes no types". Sextant reads the standard library from its typeshed copy
(`resources/typeshed/stdlib/functools.pyi:87-93`, `libraries.py:5-14`), which writes
`lru_cache(maxsize: int | None = 128, ...) -> Callable[[Callable[..., _T]], _lru_cache_wrapper[_T]]`
and `_lru_cache_wrapper.__call__(...) -> _T_co` (`:75`). So the factory form IS stated.

The 237 `@callback` gaps are not A3 (the #139 rule applies there). By reason: 96 sites have
the owner at `partial` beside an `escapes` path (the registries' `async_get`); 40 are
`async_add_executor_job` (A5, see below); many others have a written return that is a re-export
path (`aioesphomeapi/APIClient#`, `uiprotect/ProtectApiClient#`, `roombapy/RoombaDiscovery#`),
which `_declared_classes` (`values.py:3824`) refuses ("a re-export path is no answer"). Those
belong to other groups.

### 2. Java/Kotlin construct with the same role

Role: a call through a value that a generic wrapper made, whose type the wrapper's generic
signature carries. Java: `Supplier<Client> s = Suppliers.memoize(this::makeClient);
s.get().publish(...)` (Guava; the role of `lru_cache`), `RetryTemplate.execute(ctx -> make())`
(the role of tenacity), Spring `@Cacheable` / `@Retryable` on a bean method (the role of a
decorator that keeps the type). On the JVM, javac infers `T` and writes the owner into the
invoke instruction (`INVOKEVIRTUAL Client.publish`, after a `CHECKCAST` that
`extractor-jvm/.../MethodFlow.java:1100-1164` looks through): the owner is in the facts,
evidence `compiler`. For an annotation on a method (`@Cacheable`) the method's descriptor keeps
its return type. The Python scanner plays javac's role through `libraries.call_returns` /
`_solve` (typing specification's solving of a call's type variables).

Looked up: "a decorator keeps / changes the return" → row
`value-reading-scenarios.md:185`: "The owner of a call ... on what a method with a written return
gives (`-> PublisherClient`, also under a decorator written `(f: F) -> F` ...) | the written type is
the type (ruled 2026-12-02; the role of a Java field's declared type) ...". And row `:186`:
"The owner of a call on what a library method gives, no body of it read ... | the return the
library's type header writes is the result's type (ruled 2026-12-02, a written return is the
type) ... Overloads that return different types give none". Searched "decorator factory",
"lru_cache", "Callable[[F], F]", "ParamSpec": no row for a decorator whose written return is a
generic other than the bare `F`.

### 3. Smallest fix with existing mechanisms

Two parts, by where the decorator is written. Both apply the typing specification to the
decorator call `name = dec(...)(name)`, using the function's own written signature as the type
of the argument. No new catalog word, fact kind or truth rule; it is row 186's rule ("the return
the type header writes is the result's type") applied to the decorator call.

(a) Library decorator (typeshed or typed library: `lru_cache(maxsize)`, tenacity `retry(...)`,
`contextmanager`): in the scanner, `_solve`/`_match` (`libraries.py:812-860`) also match a
parameter written `Callable[..., T]` / `Callable[P, R]` (or a bare type variable bound to a
callable) against a function argument, by that function's written return. The decorated name is
then typed `_lru_cache_wrapper[Session]` / `_RetryDecorated[P, SlackResponse]`, and the existing
class-type-argument mapping (`parameter_mapping` on `_lru_cache_wrapper.__call__ -> _T_co`)
gives the call's result. The owner is then written in the FACTS (evidence `compiler`), so B1
does not gate it. Check before building: whether the header gives other files the decorated
name's type with its arguments (HA `get_instance` is called from many files);
`structure.py:1086` "a decorated one has none" says the header holds no return for it today.

(b) Project decorator (HA `singleton`, any `def d(...) -> Callable[[F], F]`): in the resolver,
widen `_keeping_call` (`values.py:6842`) from "callee written `F -> F`" to "the decorator's
written return, its type variables filled from the function's written signature; the result of
a call of the name is the callable's return". The producer may be a `__call__` on a factory
call's result (`singleton(KEY)(f)`); the factory's written return is `Callable[[X], Y]`. This
needs the same function-type-variable solver as A5 (the resolver has only class mapping,
`_mapped` `:7625` / `_mapping` `:7639`, and `_substituted` `:3794`). HA `singleton` adds two more
steps: a PEP 695 alias (`type _FuncType[_T] = Callable[[HomeAssistant], _T]`) and overloads that
differ by whether the function is a coroutine. If the solver is built once (A5), (b) reuses it.

The rule "a call that names the method takes its declaration" stays: the written return of the
function is used only through the decorator's written signature, never directly.

### 4. Ways to a wrong `resolved` row, and the guard

- A decorator that changes the return, with the def's written return used directly. Measured:
  dispatch `@contextmanager def get_session() -> Session` (the def is written wrong; the call
  gives a `_GeneratorContextManager`). Taking `-> Session` for `get_session()` would bind
  `get_session().query` to `Session` falsely. Guard: never use the def's return alone under a
  decorator; only the decorator's written signature (typeshed `contextmanager` wants
  `Callable[_P, Iterator[_T_co]]`; `Session` does not match `Iterator[...]`, so `_T_co` is not
  filled and nothing is given: correct).
- An untyped decorator (`def d(f): ... return wrapper`, Django's `transaction.atomic`,
  `tracer.start_as_current_span`): no written signature, no answer (as today).
- Overloads that the arguments do not decide (HA `singleton` sync vs async): `_choose` already
  returns the closed list; give one answer only where every chosen overload gives the same
  class (row 186: "Overloads that return different types give none").
- A union written return: one `narrowed` row per class, as today.

### 5. Counts

Measured (workspace query, gap sites = calls on the result with no single `resolved` owner):
library factory `lru_cache(..)` 72 (HA 65, zulip 3, mealie 2, weblate 2); tenacity `retry(..)` 29
(dispatch); project factory `singleton(..)` 99 (HA); bare `cache`/`lru_cache` 15 (residual, cause
not checked). Total in reach of the fix: about 200 sites (library 101, project 99).

Endpoint rows plausibly added (estimate): zulip 3 outbound `requests` `post` rows (the
Django-to-Tornado internal call; by the self-call ruling they may be hops, not outbound). The
other sites give call-graph edges, not endpoint rows: HA `Recorder` methods (62), bluetooth
manager methods (34+), dispatch `SlackResponse.__getitem__` (27 of 29 are `[...]` syntax, which
R37 keeps `not_readable` on a declared value, so about 2 edges).

AST (all 17 corpora, not test code): decorated defs with a class-like written return: HA 995,
polar 377, zulip 53, weblate 47, mealie 38, radio 32, saleor 19, netbox 20, dispatch 13. Most are
the #139 `F -> F` form (HA 830) or route decorators (`router.post(..)`, the handler itself).

### 6. Dependencies

- B1 (`effective_calls.py:429` `bound_positions`): part (a) does not depend on it (the owner is
  written in the facts). Part (b) does: the answer must be one class on every path.
- A5: part (b) needs the function-type-variable solver.
- Re-export paths in written returns (`aioesphomeapi/APIClient#`) block many `@callback`
  sites; a separate item (not in this group).

---

## A4. A function reached through `__call__` on a value takes no written return

### 1. What the code does today

`values.py:6598` `_bound_returns`. The R29 branch (`:6618-6648`): where the receiver's value is a
function (`called_function`), the call returns what that body returns (`_ran` + `_entry`), with
NO `_typed_returns`. The method-call branch (`:6667-6680`) wraps the same reads in
`_typed_returns`. `_typed_returns` (`:6728`) says why (`:6739-6741`): "Only a call that names the
method takes its declaration: a `__call__` that reaches a function's body through a value (a
wrapper a decorator made, ruling R29) gives what the wrapper returns, which the function does
not declare."

```python
def logged(f):
    @functools.wraps(f)
    def inner(*a, **k):
        return f(*a, **k)            # __call__ on the captured f
    return inner

@logged
def get_publisher() -> pubsub_v1.PublisherClient:
    return make_publisher()          # library call, return not read

get_publisher().publish(TOPIC, b"x")
```

`get_publisher()` reads the name's value: `inner` (R29). `inner` returns `f(*a, **k)`, a
`__call__` on the captured `f`, whose value is `get_publisher`'s def body; that body returns
`make_publisher()`: `external`. `-> PublisherClient` is not read. No owner.

### 2. Java/Kotlin construct with the same role

A call on a functional interface whose lambda the walk names: `Supplier<Client> s =
this::makeClient; s.get().publish()`. R29 already says "the rule a JVM call on a lambda's
functional interface reaches the lambda's body by (`call_edges._edge`'s `dynamic` lookup)"
(`M04-resolver.md:160-165`). On the JVM the result type comes from javac (`Supplier<Client>.get()`
→ `CHECKCAST Client`), so the owner is in the facts. The Python equivalent: the function value is
exactly one `def`, and its written return describes what calling it gives.

Looked up: "a nested function / a wrapper hands the call on" →
`value-reading-scenarios.md:193`: "A Python nested function or `lambda` reads a name of its
enclosing function | the captured value, as for a Java lambda ..."; `:195`: "A wrapper that hands
the request on (`@wraps(f) def inner(request, *a, **k): return f(request, *a, **k)`) | stands for
the function it wraps: the handler is `f`, never `inner` ...". Row 185 (written return is the
type). No row for "the written return of a function reached through `__call__` on a value".

### 3. Smallest fix with existing mechanisms

In the R29 branch, pass each body's reads through the same written-return replacement
`_typed_returns` does, keyed on the BODY reached (`callee`), not on the site's name: the value
called IS that `def`'s function object, so its written return describes that call. This is row
185's rule ("a written return replaces every path the body leaves with no type") on a path that
reaches the body through a value. The `:6739` sentence is right for a decorated NAME (whose value
is the wrapper, and then the wrapper's own written return applies, which this fix also reads)
and is kept by the guard below. No new word or rule.

### 4. Ways to a wrong `resolved` row, and the guard

- `result_calls` value models make the call reader answer the decorated function's body for a
  call of the decorator's result: `functools.cache`, `lru_cache`, `contextmanager`,
  `asynccontextmanager`, tenacity `retry`, Django `require_POST`... (`value-models/
  python-wrappers.yml:19-23`, `django.yml`). For `contextmanager` the call runs the body but
  returns a `_GeneratorContextManager`, so the body's written return would be a LIE. Guard: take
  the written return only where the function value reached is the def itself (an answer the walk
  read from the `def`, a capture, a `b = a` binding), never where it stands for a decorator's
  result through `result_calls`. The type of such a call is A3 (a)'s job, from the decorator's
  written signature.
- `async def f() -> X`: calling gives a coroutine; `await f()` gives `X`. Check how the facts
  write `await` before building (they appear transparent: HA `(await hass.async_add_executor_job
  (...))[k]` has its `__getitem__` receiver on the call result). The same question exists today
  for `_typed_returns` on named calls, so the fix adds no new exposure if it follows it.
- A body reached on one path and a wrapper on another: per path, as today (M-1).

### 5. Counts

Measured: 0 gap sites in the 12 workspaces where a call is made on the result of a function
whose decorator is a project untyped wrapper (dispatch `@timer`, `decorators.py:136`, is the
one real wrapper of that kind; its results, ORM objects, take no calls in the workspace). The
audit's form is real code but has no measured reach today. The other form of A4, a field or a
parameter holding a function (`self.factory = make_client; self.factory().publish()`), was not
measured.

AST: project decorators with an untyped wrapper that returns `f(...)`: saleor 2 defs, dispatch
`timer` (and 6 other untyped project decorators). Rows added: estimated 0 on these corpora.

### 6. Dependencies

B1 (the answer must be one owner at `resolved` on every path). The guard depends on A3 (a) for
the `result_calls` decorators, which it leaves unread.

---

## A5. A function's own type variable is never filled (beyond the decorator form)

### 1. What the code does today

`values.py:6764` `_declared_answers` maps a written return through `_mapped` (`:7625`), which
fills only `Self` and the type variables of the DECLARING CLASS through the receiver's written
parents (`_mapping`, `:7639`). A function's own type variable (`def get[T](self, kind: type[T])
-> T`, or a module `T = TypeVar("T")` used in the method's parameters) stays a bare variable,
and `_declared_classes` (`:3824`) drops it ("a type variable"). The #139 `_keeps_type` reads one
function-type-variable form only, `(f: F) -> F` (`:6842-6866`).

The scanner solves a function's own type variables for LIBRARY calls (`libraries.py:812`
`_solve`, by argument types). For a call of a module (project) function or method it does not:
`calls.py` `_declared_result` fills only the receiver's class type arguments.

```python
class Container:
    def get(self, kind: type[T]) -> T: ...
container.get(pubsub_v1.PublisherClient).publish(TOPIC, b"x")
```

The receiver of `publish`: no declared answer for `T`, unresolved.

Measured in HA: `HomeAssistant.async_add_executor_job[*_Ts, _T](self, target: Callable[[*_Ts],
_T], *args) -> asyncio.Future[_T]` (under `@callback`): 40 gap sites, all
`not_readable`; the calls on the result are `[...]` 25, `__iter__` 15, `.get` 9.

### 2. Java/Kotlin construct with the same role

A generic method: `<T> T getBean(Class<T> type)` (Spring `ApplicationContext.getBean(Client.class)`),
`<T> T execute(Callable<T> c)`. javac infers `T` and writes the owner of the next call into
the invoke (evidence `compiler`). Python's role-holder for javac's inference is the scanner's
`_solve` (`libraries.py:812`), which today runs for library calls only.

Looked up: "a type variable" → M04 (`M04-resolver.md:240-245`): "A type variable of the class
that declares the method is filled through the receiver's class ... (`_Walk._mapping`)"; row
`value-reading-scenarios.md:186` (library written return; overloads). Searched "type variable",
"TypeVar", "generic method", "type[T]": no row for a function's own type variable.

### 3. Smallest fix with existing mechanisms

Reuse the typing specification's solving that `_solve`/`_match` already implement, for module
functions:
- `type[T]` parameter given a class object: `T` is that class. The walk already answers a class
  object (`Answer.class_object`, R37), so the resolver can fill `T` from the argument's answer.
- `T` parameter given a value: `T` is the value's type (the receiver reader's own answer for the
  argument).
- `Callable[..., T]` given a function: `T` is that function's written return (same matching as
  A3 (a)).

Where: in the scanner for a call whose argument types the file knows (extend `_declared_result`
to call `_solve` on a module function's written signature: the owner then lands in the facts),
and in the resolver `_declared_answers` for arguments known only from the walk. Either way the
solving code exists (scanner); the resolver copy would be new code with the same rule. This is
not a new concept (the class-variable mapping is the existing rule; the function variable is
the same typing-spec rule one level down), but it is a new reading in the resolver: say so to the
user.

### 4. Ways to a wrong `resolved` row, and the guard

- Two arguments fill `T` differently: `_solve` already leaves `T` unfilled (`clashes`); keep that.
- A bound or constrained `T` (`T: Base`) given a subclass: `T` is the argument's class, which is
  right for the call (the typing specification's answer).
- An argument whose answer is several classes (`narrowed`): `T` takes each, one row each
  (enumerable is exact); B1 then gates it.
- `T` filled from an argument's DECLARED type where callers pass a subclass: same as R40's case,
  already ruled ("for the owner of a call the written type is the type").
- Syntax calls on the result (`[...]`, `for`): R37 keeps them `not_readable` on a declared
  value; filling `T` adds no row there (the 40 HA sites stay as they are).

### 5. Counts

AST (not test code), defs with an own type variable in a parameter and the return:
`type[T] -> T` 38 (HA 17, mealie 6, polar 5, saleor 4, zulip 3, others 3);
`Callable[..., T] -> T` 151 (HA 124, radio 9, zulip 7, polar 6, others 5);
other forms (`x: T -> T`, `QuerySetT`) 105.
Calls whose result is directly a call receiver (name-matched, estimate): HA 54
(`run_callback_threadsafe` 35, its return `concurrent.futures.Future[_T]` names its class without
`T`; `_metric` 19, `type[T] -> T` on prometheus metric classes), zulip 40 (`tame`, validators),
polar 2, weblate 2.
Measured gap sites: HA `async_add_executor_job` 40, all syntax calls or dict methods.
Endpoint rows plausibly added: about 0 on these corpora. Call-graph edges: HA `_metric` 19.
The real value of the solver is A3 (b): HA `singleton`, 99 sites.

### 6. Dependencies

B1. A3 (b) depends on this item. Overloads (`_choose`) for project functions are a further step,
not needed for the measured cases except HA `singleton`.

---

## A16. An overloaded `__get__` gives nothing (R2-1)

### 1. What the code does today

`values.py:2045-2073` `_descriptor_tables`: a `__get__` written more than once with different
returns marks its class `conflicting`; `descriptors[owner]` is then `None`
(`:2112-2115`), and `_through_descriptors` (`:7709`) gives `not_readable` for a class attribute
whose object is of that class. The scanner chooses the overload on its direct read
(`calls.py:2125` `_read_through`, `[receiver, None]` → the overload for an instance).

```python
class Member(Generic[T]):
    @overload
    def __get__(self, obj: None, owner) -> Self: ...
    @overload
    def __get__(self, obj: object, owner) -> T: ...
class Entity:
    attr = Member[Client]()        # written in the class body
self.attr.publish(...)             # read on an instance: T = Client
```

Today: `not_readable`.

### 2. Java/Kotlin construct with the same role

Kotlin's delegated property (`val client: Client by lazy { ... }`, `operator fun getValue(
thisRef: Any?, property: KProperty<*>): T`): the property's declared type is what the read gives,
written by the compiler into the getter's descriptor. Java has no descriptor; the field's
declared type is the role (row 185, "the role of a Java field's declared type").

Looked up: "a class attribute read through `__get__`" → `M04-resolver.md:275-287` (task 9c N1,
R2-1, R2-2); no row in `value-reading-scenarios.md` (searched "descriptor", "`__get__`",
"overload").

### 3. Smallest fix with existing mechanisms

Keep each `__get__` overload with its `obj` parameter's written type, and choose by the read: an
instance read takes the overload whose `obj` is not `None`; a class read (`Cls.attr`, an answer
with `class_object`, R37) takes the one written `None`. This is the scanner's choice
(`_read_through`) moved to the resolver, so no new concept, but it REVERSES ruling R2-1: a
question for the user, not a local decision.

### 4. Ways to a wrong `resolved` row, and the guard

- The read's kind is not known (a value that may be the class or an instance): give nothing, as
  today.
- Overloads that differ by something other than `obj` (`owner`, the instance's class): give one
  answer only where every overload the read can choose names the same class (row 186's rule).
- An object installed at run time by `setattr` (HA `migrate_deprecated_entity_members`): R2-2
  already refuses it (class body writes only); keep that.

### 5. Counts

AST: overloaded `__get__` in project code: 1 class (HA `helpers/deprecation.py:528`
`_DeprecatedEntityMember`), installed only by `setattr` at run time (0 class-body writes), so R2-2
already sets it aside: 0 reads in reach. Library classes with overloaded `__get__` (typeshed
`functools.cached_property`, SQLAlchemy `Mapped`): `cached_property` is read as a method kind
(`imports.py:818`), and an annotated `Mapped[T]` field goes through the scanner's
`_read_through`, which already chooses the overload. Measured gap sites: 0 in the A3 query
(weblate's 3 `cached_property` gaps are Django's untyped `cached_property`, not an overload).
Rows added: 0 measured. Recommend: log, do not build now.

### 6. Dependencies

None (B1 for any row it would give).

---

## Summary for the plan

| Item | Fix with existing mechanism | New concept | Measured reach |
|---|---|---|---|
| A3 (a) library decorator factory (`lru_cache(maxsize)`, tenacity `retry(..)`) | yes: scanner `_solve`/`_match` match a `Callable[...]` parameter against a function's written signature; owner lands in facts | none | 101 gap sites; ~3 endpoint rows (zulip `requests_client().post`) |
| A3 (b) project decorator factory (HA `singleton`) | needs A5's solver in the resolver | none (same typing rule), new resolver code | 99 gap sites, call-graph edges |
| A4 | yes: `_typed_returns` in the R29 branch, keyed on the body reached; guard `result_calls` | none | 0 measured |
| A5 | partly: scanner `_solve` exists for library calls; extend to module functions; resolver copy is new code | none (tell the user: a new reading in the resolver) | 40 measured (syntax calls, stay unread); about 0 rows |
| A16 | yes in mechanism (scanner's overload choice), but reverses R2-1 | user ruling on R2-1 | 0 |
