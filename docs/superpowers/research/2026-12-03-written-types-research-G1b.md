# G1b: A6, A7, A8, A11, A12, A13, A14 at current main

Read at `9396ac9a` (main + one docs commit; `values.py`, `receiver_binding.py`, `effective_calls.py` as after PR #139).
Nothing in the repo was changed.

**How "today" was checked.** Each example below was run through the real pipeline, with the shipped catalogs and the
`orders-pubsub` locked libraries, by a probe in the scratchpad (`wt-research/probe/test_probe.py`,
`test_probe2.py`; they import `tests/application/test_python_pubsub._rows`). "Rows" = the `google-cloud-pubsub`
endpoint rows. No repo test was run.

**How counts were made.** The 12 pinned workspaces that exist (`examples/py-*/.sextant/workspace.duckdb`: bookwyrm,
ctfd, dispatch, healthchecks, home-assistant, mealie, radio-transcription, redash, socorro, tecken, weblate, zulip).
Scripts: `wt-research/a67.py` (A6/A7, ast of the non-test sources joined to `call_sites` + `bound_receivers`),
`a6b.py` (A6 by the declared class's origin), `a8.py` (A8), `g.sh` (greps over all 17 `examples/py-*`, test
paths, migrations, `.venv` left out). A "site" is one `call_sites` row of project code with `owner IS NULL`.
"Open" = the site's `bound_receivers` rows are not all `resolved`. **Measured** = counted from those queries.
**Estimated** = my reading, marked as such.

**Main finding about catalog rows.** On the pinned projects, none of the seven items alone adds a catalog
(endpoint) row that I could find. The catalog owners for Python outbound calls are requests, httpx, aiohttp,
google-cloud-pubsub and apache-beam. Their real shapes are lazy `self._x: T | None = None` fields (A10), or
written returns (PR #139 already covers these). What the items add is call-graph edges (bound owners) on many
sites: about 6,300 R37 sites, about 1,100 A6 sites, and about 90 A8 sites. Shapes in the probes that are
written the way a real program would write them (a client in a dict, a cast, an assert) give NO row today.

---

## A6. A class-body annotation of a library class gives nothing; an `external` write stays beside it

### 1. Today
- `values.py:7838-7851` `_plain_attribute`: `declared not in dispatch.scanned` → False. A class known by a type
  header (or library source not "scanned") is never taken. `_declared_field` (`:7853-7873`) returns `()` when any
  member fails it.
- `values.py:7612-7620`: where a declared type exists, an `unresolved` write is replaced by it, BUT an `EXTERNAL`
  write is kept beside it (`+ ([(path, answer)] if answer.reason == EXTERNAL else [])`), so the site is `partial`.
  This dates from `bf9414a0` (2026-11-07, "round 1 item 6"). The same rule for RETURNS was reversed on 2026-12-02
  (M04: "until 2026-12-02 it stood beside them, `partial`"). The field side was not reversed.
- Probe `A6_classbody_lib`:
  ```python
  class Events:
      publisher: pubsub_v1.PublisherClient
      def __init__(self, publisher):          # untyped, nobody calls Events(...)
          self.publisher = publisher
      def send(self, data):
          self.publisher.publish(TOPIC, data)
  ```
  → `[]` (no row). Same with `self.publisher = pickle.loads(blob)` (`external` write): `[]`.
- Control: probe `A8_outside_classbody_annot_project` (the same library annotation, read as `ctx.publisher` on a
  parameter `ctx: AppContext`) → `resolved`. The SCANNER reads the library class there
  (`calls.py:2093-2153`, `_declared_field_on` → `_read_through` → `_is_descriptor`, through the type headers).
  The scanner leaves only `self.x` to the walk (`calls.py:2224-2230`, `hinted`, R33), and there the walk refuses.

### 2. Java/Kotlin role
- A Java field's declared type: `private final Publisher publisher;` gives `invokevirtual Publisher.publish` in the
  bytecode, whatever class `Publisher` is (library or project). The facts name the owner. No descriptor exists on
  the JVM.
- Looked up: "The owner of a call on a field assigned from a typed parameter … the written type is the type (ruled
  2026-12-02; the role of a Java field's declared type)". Value-reading-scenarios, "Fields, builders, callables,
  inheritance". That row covers the parameter write, not a class-body annotation of a library class. Searched
  "declared", "PEP 526", "annotation": there is no row for a class-body annotation. M04 (OI-324 part 2) states it:
  "take the declarations of that attribute … (`client: HttpClient`, PEP 526)", and "An attribute's declaration
  answers only where its class is one of the module whose lookup order is read and defines no `__get__`".

### 3. Smallest fix with existing mechanisms: yes
- In `_plain_attribute`, use the scanner's rule (`calls.py:_is_descriptor`) in place of "scanned only". A
  declared class whose lookup order, read through the headers (`dispatch.order_through_headers`), ends at no
  unread type, and where no type in that order declares `__get__` (`self._descriptor_of`, which already reads
  `ValueIndex.descriptors` for module classes and header-read library classes), answers. This is the same rule
  the scanner uses on a direct read. No new word.
- At `values.py:7618`, remove the `EXTERNAL` keep-beside. The declared type replaces an `external` write, as the
  2026-12-02 ruling did for a written return and for R40's open caller path. The M04 sentence "a write by code not
  scanned … take the declarations" is already in the text.
- M04 needs a doc update (the sentence "only where its class is one of the module").

### 4. Ways to a wrong `resolved` and how to stop them
- A descriptor declared without a value. SQLAlchemy 2.0 `name: Mapped[str]` (a metaclass makes it a class
  attribute) reads as `str`, not `Mapped`. The `__get__` check on the declared class's order stops it.
  `sqlalchemy/orm/base/Mapped#` declares `__get__` in its header, and the scanner already refuses it for the same
  reason. Measured: 25 (HA) + 2 (mealie) open sites declared `Mapped`. They must stay out, and the check keeps
  them out.
- A declared class whose order leaves the headers (a parent that was not read may define `__get__`): it gives
  nothing, as the scanner does.
- An `external` write of another class (for example, a library factory that gives a subclass): the owner is the
  declared class. A method on a subclass that overrides it is a structural difference that the annotation
  forbids. This is the 2026-12-02 ruling ("trust the written type").

### 5. Counts
- Measured (`a6b.py`), open project sites on `self.x` where the class body declares `x` with a class that is
  NOT a project class and not builtins/typing: home-assistant 1006, mealie 38, weblate 28, radio-transcription 8,
  zulip 6, healthchecks 2, others 0. Total **1,088**. Top types: `datetime/datetime#`, `sqlalchemy/orm/base/Mapped#`
  (stays out), `_asyncio/Task#`, `sqlalchemy/orm/session/Session#` (mealie 27), `synology_dsm/SynologyDSM#`.
- Measured: another 1,190 open sites have a declared builtins/typing class (`dict`, `list`, …). Those need A11/A12
  to become useful.
- Catalog rows: **0 measured candidates**. No open site of this shape on the pins calls a catalog method on a
  client type (filtered for get/post/request/publish/… on Session/Client/ClientSession/Publisher).
- Estimated: about 1,000 of the 1,088 sites become `resolved`/`declared` edges. The others stay open because
  another write gives another type, or because of `escapes`/`None` paths.

### 6. Dependencies
- B1 (`effective_calls.py:429-460`, one owner at `resolved`): the `external` keep-beside is exactly what makes
  these sites `partial`, so both halves of the fix are needed.
- A7 depends on this item for library types.
- A10: a `= None` default beside the declaration still makes the site `partial`.

---

## A7. `self.x: T = v` in a method: the annotation is dropped

### 1. Today
- `structure.py:424-447` `_assignment`: `written = written_type(node.annotation, …)` is computed, but for an
  `ast.Attribute` target the value goes to `_store` (`calls.py:1394-1430` → `_write_field`, a `FieldWriteFact`
  only) and `written` is lost. No FIELD symbol is made for `self.x`, so the type has nowhere to live.
- `structure.py:1080-1123` `declared_types` reads only class-body `AnnAssign` with a `Name` target
  (`:1115-1119`). The index reads declared field types only from FIELD symbols' `signature.returns`
  (`values.py:1899-1907`, `workspace.query("fields")`).
- `calls.py:544-548` keeps a local `x: T` only.
- Probe `A7_self_annot`, `self.publisher: pubsub_v1.PublisherClient = pickle.loads(blob)` → `[]`.

### 2. Java/Kotlin role
- The same as A6: a Java field's declared type. Kotlin `private val publisher: Publisher = build()` writes the
  declared field type in the class file.
- Looked up: the same row as A6 ("the role of a Java field's declared type"). PEP 526 puts `self.x: T` in a
  method on the same footing as a class-body `x: T` (both declare an instance variable). Searched "self.x:",
  "annotation in a method": no row.

### 3. Smallest fix with existing mechanisms: yes
- In `declared_types` (`structure.py:1080+`), also walk each method body of a class, nested blocks too, for
  `AnnAssign` whose target is `<first parameter>.<attr>`, and record `fields[f"{owner}{attr}."]` with the same
  conflict rule (two different declarations give `None`). Also emit the FIELD symbol, non-static, with
  `signature.returns`, the same fact a class-body `x: T` makes (`structure.py:466-490`). Then
  `_declared_field` reads it with no change in the resolver. Existing fact shape; no new word.
- Needed for real code (measured below): the write in most real cases is `= {}`, `= []` or `= None`. In the
  type reader, an `absent` empty collection ("an empty collection on this path, of a type the facts do not
  write", `receiver_binding.py:565-578`) should take the declared type. The annotation writes the type that the
  facts do not have. This is a small extension of the declared merge at `values.py:7612-7620` (today it replaces
  `UNRESOLVED` answers only). The `None` side is A10, not this item.

### 4. Ways to a wrong `resolved`
- A method annotation that disagrees with a class-body one, or with another method's: the existing conflict rule
  gives no declared type. Keep it.
- An annotation inside a method of a NESTED function (`def inner(other): other.x: T = …`): only the method's own
  first parameter counts. This is the same rule as `_is_self`.
- A subclass that writes the attribute with another type: R33 (namespace by object) already reads the writes per
  object. The declaration is read per declaring class.

### 5. Counts
- Measured (grep, 17 projects, non-test): `self.x: T = v` 4,074 (HA), 188 (weblate), 104 (polar), 95 (zulip),
  53 (radio), 30 (saleor), 19 (mealie), less elsewhere. `self.x: T` with no value: 155 in total.
- Measured (`a67.py`, 12 workspaces), call sites on such fields that are open: HA 4,833, weblate 252, zulip 69,
  radio 44, mealie 9, healthchecks 5, tecken 1. Total **5,213**. Already resolved by their writes: 688.
- The examples show most open ones are `= {}` / `= []` (`dict`/`list` → `__getitem__`, `values`, `append`; they
  also need A11/A12) or `= None` (A10).
- Catalog rows: **0 measured**. The only catalog-method sites are radio `GcsClient#_session`,
  `CollectorRuntime#_http_session` (`aiohttp.ClientSession | None = None`, calls `close`) and HA
  `RestData#_session.request` (`aiohttp.ClientSession | None = None`): all are A10 (`None` path), and the later
  write already names the type.
- Estimated: alone, a few hundred sites. With A10 + A11 + A12, most of the 5,213.

### 6. Dependencies
- A6 (a library declared class), A10 (`= None`), A11/A12 (`= {}` → `dict[...]`), B1.

---

## A8. Object from outside: a field written from a typed constructor parameter

### 1. Today
- `values.py:8117-8149` `_from_outside` (OI-222). Every write that a constructor PARAMETER or a setter makes is
  dropped. An `external` is added where anything was dropped. It is called from `values.py:7885` (`unseen`) and
  `:8838` (one path from outside among placed ones). It is the same for the type reader and the value reader.
- PR #139 (`be0ac24b`) covered the lazy GETTER form (a written return replaces an `external` path). A plain field
  read does not go through a return.
- Probe `A8_outside`:
  ```python
  class AppContext:
      def __init__(self, publisher: pubsub_v1.PublisherClient, topic: str):
          self.publisher = publisher
  def handle(event, ctx: AppContext):           # framework-called, no caller
      ctx.publisher.publish(TOPIC, event)
  ```
  → `[]`. With a class-body `publisher: pubsub_v1.PublisherClient` added → `resolved` (the scanner reads that
  annotation, see A6).

### 2. Java/Kotlin role
- A Java field's declared type. On the JVM, `ctx.getPublisher().publish()` / `ctx.publisher.publish()` names
  `Publisher` in the bytecode, whichever object `ctx` is. OI-222 (DolphinScheduler's `CronUtils`) is about the
  VALUE, and stays right for values.
- Looked up: "Field read on an object from outside | `external`; never another object's value | `TV:3792`", and
  the 2026-12-02 row "The owner of a call on a field assigned from a typed parameter … also a lazy getter on an
  object from outside | the written type is the type … Only the type reader (receiver binding) reads it; a value
  is read as before."

### 3. Smallest fix with existing mechanisms: yes
- In `_from_outside`, and only where `self._declared_types` (the type reader): each dropped write that is a
  parameter write (`writers` (method, index)) answers the parameter's written classes
  (`self._index.declared_parameters[(method, index)]` → `declared_classes_of`, the same data `_open_filled`
  uses), `declared=True`. Add the `external` only where some dropped write gives no written class.
- Reason, the same as the ruling: a type written on the parameter holds for every object that the constructor
  builds, so "nothing ties that object to this one" does not apply to the type. Values are unchanged (OI-222
  stays).

### 4. Ways to a wrong `resolved`
- A constructor parameter typed `Base`, but another write gives a different value type (a setter with an untyped
  value, a `produced` write): those writes are still dropped from outside. Read them as the plain binding does
  for the type reader, or keep the `external` beside them. Recommendation: keep the `external` unless EVERY
  dropped write has a written type. Then a mixed field stays `partial` (no wrong row).
- A parameter typed with a type variable or `Any`: `declared_classes_of` gives nothing. That is already safe.

### 5. Counts
- Measured (`a8.py`), project sites on a field read NOT on `self`, with no owner in the facts, where every
  parameter write of the field has a written type, and the site is open: home-assistant 85, radio 3, weblate 3,
  zulip 2. Total **93**. Already resolved: 70 (HA).
- Examples: `Recorder#hass` (`HomeAssistant`, `add_job`), `ProtectData#api` (`uiprotect/ProtectApiClient#`,
  `subscribe_websocket`), `IcecastTimelineManager#stream_anchor_time` (`datetime`), `AutoTranslate#translation`.
- Catalog rows: **0 measured** on the pins. The radio-transcription case is the getter form, which PR #139 already
  fixed.
- Estimated: about 70 of the 93 become resolved edges (the others have `narrowed`, a type variable, or other
  writes).

### 6. Dependencies
- B1. A6 applies when the parameter type is a library class (the same `declared_classes_of` → needs the header
  class to be known; `_declared_classes` already accepts `dispatch.headers`, so A8 does not need A6's
  `_plain_attribute` change).

---

## A11. A call that syntax makes (`x()`, `x[k]`, `for v in x`) on a declared value (R37)

### 1. Today
- `receiver_binding.py:533-547`: for `__call__`, `__getitem__`, `__iter__`, `__next__`, `__aiter__`, `__anext__`
  (`_SYNTAX`, `:95-96`) on a `declared` answer → `not_readable`, "receiver of X is declared Y, which does not say
  whether it is the class or an instance of it".
- Cause: `typing_rules.py:384-385` (`_subscript`): `type[X]` is read as `X` in the facts. The scanner itself keeps
  `TYPE_OF` internally (`calls.py:2231-2237`).
- Probe (on `self.handler(m)` with `handler: Handler`, where `Handler` defines `__call__`): no call edge from
  `Events#on_message` (callee `None`).
- Probe `A12_dict` (`self.clients[name].publish`): `[]`. R37 is the first stop.

### 2. Java/Kotlin role
- Java has `Class<X>` as a type distinct from `X`, so a declared `X` is always an instance. There is no JVM
  syntax call. The nearest role is "a handler that is an object: a call of an object runs its class's
  `__call__`" (value-reading-scenarios, "Fields, builders, callables, inheritance", row "A handler that is an
  object (`path('rss', Feed())`)"). That row covers a constructed object, not a declared one.
- Looked up: M04 R37 ("the facts write `type[X]` as `X` and a class and an instance differ there"); M04 row
  "Virtual constructor (Python only: `cls()`, `c()` with `c: type[X]`)". Searched "type[X]", "R37" in
  value-reading-scenarios: no row.

### 3. Smallest fix: no new concept; one fact data change (a format change the call graph needs, approved in principle)
- Remove the cause (memory "removing the cause beats detecting it"). Write `type[X]` in the facts as the TypeRef
  the scanner already uses, `builtins/type#` (`TYPE_OF`) with argument `X`, in place of `X`
  (`typing_rules.py:384-385`). On the resolver side, `_declared_classes` (`values.py:3824`) reads `TYPE_OF[X]` as
  `X` with `class_object=True`. A declared plain `X` is then an instance for certain, and the R37 branch at
  `receiver_binding.py:533` is deleted. The R37 class-object branch (`:514-532`, `:548-556`) handles `type[X]`.
- What must be checked before the change: every consumer of a parameter/field/return `type` fact that may now see
  `builtins/type#[X]`. These are `wire_projected` (route schemas: a FastAPI parameter is never `type[X]` in real
  code), `shapes/arguments.py`, `_union_members`/`_declared_unions` (`receiver_binding.py:619+`), and the
  header reader (`libraries.py`, which already writes `-> type[X]` as `_TYPE_OF[X]`, `:796-798`).
- This changes ruling R37's premise, so it is a QUESTION for the user: "R37 says a declaration does not tell class
  from instance because the facts erase `type[...]`. May the facts keep `type[X]` (the scanner's own `TYPE_OF`
  form), so a declared `X` is an instance and its `__call__`/`__getitem__`/`__iter__` are followed?"

### 4. Ways to a wrong `resolved`
- Code that passes the class where the annotation says an instance (`handler: Handler = Handler`): a type checker
  refuses this. The 2026-12-02 ruling says to trust the written type.
- `Callable[..., T]` declared → `typing/Callable#.__call__`: there is no body. The existing rule for "a function
  reached through `__call__` on a value" applies, and no wrong owner results.
- `__getitem__`/`__iter__` on `dict`/`list` give owner `builtins/dict#` (correct), but their RESULT needs A12. With
  A11 alone, the result is an unfilled `_VT` → no answer, so nothing wrong.

### 5. Counts
- Measured (`bound_receivers` with the R37 detail, distinct sites): home-assistant 4,542, weblate 799, zulip 516,
  dispatch 148, radio 105, mealie 97, tecken 59, bookwyrm 39, healthchecks 13, redash 13, ctfd 8, socorro 0.
  Total **6,339**.
- By name: `__getitem__` ≈ 3,240, `__iter__` ≈ 2,256, `__call__` **815** (HA 750:
  `AddConfigEntryEntitiesCallback` 673; tecken 51: `everett ConfigManager`), `__next__`/`__anext__` ≈ 25.
- By declared type: `builtins/dict#` + `builtins/list#` ≈ 4,200 (these need A12 to give a useful result).
- Catalog rows: **0 measured** (no catalog owner is in these lists). Estimated: about 815 `__call__` edges at
  once (HA's `async_add_entities(...)` callback protocol, tecken's config callable). The `__getitem__`/`__iter__`
  sites give edges into `dict`/`list` only, with value only through A12.

### 6. Dependencies
- A12 needs this item (R37 stops `self.clients[name]` first). B1.

---

## A12. Type arguments (`list[Client]`, `dict[str, Client]`) are not carried by the walk

### 1. Today
- The facts carry the arguments. `typing_rules._subscript` keeps `arguments` (`typing_rules.py:388-400`, all or
  none).
- The walk does not: `Answer` (`values.py:524+`) has `value` = one class symbol and no arguments. `bound_owner`
  (`:3849`) is a symbol. `_mapped`/`_mapping` (`values.py:7625-7671`) fill a method's type variables only from
  the owner class's WRITTEN PARENTS (`generic_bases`), never from the receiver's own `dict[str, Client]`.
- The scanner does it on a direct read: `_returns_on` (`calls.py:1998-2045`) calls
  `libraries.call_returns(..., receiver=instance)` with `parameter_mapping(receiver, shape)`.
- Probes: `A12_local_dict` (`clients['a'].publish`, a typed parameter, a local read) → `resolved`;
  `A12_local_dict_values` → `resolved`; `A12_list_iter` (`for c in clients`, a local) → `resolved`.
  `A12_dict` (`self.clients[name].publish`) → `[]`; `A12_field_list_iter` (`for c in self.clients`) → `[]`.
  So the gap is a field read (the walk) only.

### 2. Java/Kotlin role
- Java `Map<String, Client> clients; clients.get(k).send()`: javac writes `checkcast Client` +
  `invokevirtual Client.send`. The compiler resolves the generic, and the facts name the owner. Python has no
  compiler, so the scanner does it on a direct read, and the walk must do it on a field path.
- Looked up: M04 "A type variable of the class that declares the method is filled through the receiver's class:
  its written parents' type arguments … (`_Walk._mapping`)". Searched value-reading-scenarios "generic",
  "type argument", "element type": no row.

### 3. Smallest fix with existing mechanisms: yes (no fact format change)
- Format: **no fact or table change.** `bound_receivers.owner` stays a symbol. What changes is in memory: one
  field on the walk's `Answer`, `arguments: tuple[Mapping, ...] = ()` (the declared TypeRef's arguments).
  `_open_filled`, `_declared_field` and `_declared_answers` set it from the written TypeRef they already hold.
- Fill: in `_declared_answers` (`values.py:6764+`), `_mapped(written, owner, declaring)` adds the receiver
  answer's own arguments by `class_parameters[owner]` (the same zip as `_mapping`, `:7656-7664`). Then
  `__getitem__ -> _VT` becomes `Client`. The result answer carries the filled return's arguments, so
  `__iter__ -> Iterator[_T]` gives `Iterator[Client]`, and `__next__` on it gives `Client` (the chain a `for`
  makes: `__iter__` then `__next__` sites).
- `_mapping`'s memo is per owner. The receiver's arguments must go in a key next to it, or be merged after the
  memo is read. This is the typing spec's rule, which the scanner applies (`parameter_mapping`). No new word.

### 4. Ways to a wrong `resolved`
- `list[Base]` holding subclasses: owner `Base`, the same as a Java `List<Base>`. A method overridden in a
  subclass is a dispatch question that the engines already ask for declared owners.
- A held list changed after it was made (`escapes`, OI-512/OI-514): `_open_filled` keeps an `escapes` path as it
  is (it does not gain the declared type). Keep that rule, so a list handed to unread code is not typed.
- An annotation `dict[str, Any]`, `list[object]`: `declared_classes_of` refuses `Any`/root, so the element gives
  nothing.
- Two arguments that disagree through a written parent and the receiver (the same class twice): the `_mapping`
  conflict rule gives none. Apply it to the merged mapping too.

### 5. Counts
- Measured: R37 sites declared `builtins/dict#`/`builtins/list#` ≈ **4,200** (A11 table). These are the sites that
  A11 + A12 together turn into a typed RESULT.
- Measured (grep, collections of a client type): 10 lines in total. HA `octoprint config_flow.py:73`
  `list[aiohttp.ClientSession]`, `mcp_server/session.py:37` `dict[str, Session]`; radio
  `gemini.py:240 dict[str, genai.Client]`; zulip `Client` = a Django model. None is a catalog method call
  through the walk.
- Catalog rows: **0 measured**. Estimated: about 1,000–2,000 result types (element types of declared fields)
  become known. This is call-graph value, not catalog rows, on the pins.

### 6. Dependencies
- **A11 first** (R37 stops the `__getitem__`/`__iter__` site). A7 (`self.x: dict[...] = {}` is the common
  declaration; the `{}` write also needs the empty-collection rule in A7 §3). A6 (`builtins/dict#` is a header,
  so a class-body `x: dict[str, C]` is refused by `_plain_attribute` today). B1.

---

## A13. `typing.cast(Client, v)` gives no type

### 1. Today
- `calls.py:166-171` `_TYPE_ARGUMENTS`: argument 0 of `typing.cast` is read as a type form
  (`calls.py:1565-1569`, `positional.append(self._type_form(...))`), but its `types` entry is `None`.
- Sextant reads the stdlib from the typeshed stubs it ships (`src/sextant/resources/typeshed/stdlib/typing.pyi:1026-1031`):
  `@overload def cast(typ: type[_T], val: Any) -> _T`. The audit's "stdlib `typing.py` has no annotation" is
  not the source the scanner reads. With `None` as the type of argument 0, no overload is chosen and `_T` is not
  filled (`libraries.py:470-510` `call_returns` → `_choose` → `_filled`/`_solve`, `:778-860`).
- Probes `A13_cast` (`cast(PublisherClient, registry['pub']).publish(...)`) and `A13_cast_local` (assigned
  first) → `[]`.

### 2. Java/Kotlin role
- A Java cast `(Client) x` → `checkcast Client`, and the next `invokevirtual Client.m` names the owner in the facts.
- Looked up: value-reading-scenarios "The owner of a call on what a library method gives, no body of it read …
  the return the library's type header writes is the result's type (ruled 2026-12-02)". `cast` is that case: its
  header writes `-> _T`.

### 3. Smallest fix with existing mechanisms: yes
- At `calls.py:1566-1568`, give the type-form argument its type, the class object `TYPE_OF[C]`, in `types` (in
  place of `None`), where the form names a class. Then the existing overload choice and function type-variable
  fill (`_solve` → `_match`) give `_T = C`.
- `_match` (`libraries.py:833+`) matches a written `type[_T]` against an actual `type[C]` only through the
  class's lookup order and type parameters. `builtins.type` in typeshed is not generic in that way, so check if a
  small rule is needed: a written `type[V]` against an actual `type[C]` gives `V = C` (the typing spec). This is
  part of the same type-variable fill, not a new concept, and it also serves `def get(cls: type[_T]) -> _T`
  patterns.
- This is not "one parser per method" (ruling 2026-10-21): no model of `cast`; the signature states it.

### 4. Ways to a wrong `resolved`
- `cast("Client", v)` (a string form) → overload 2 (`-> Any`) → nothing. That is safe.
- A cast that lies (the value is not a `Client`): the code's own statement. The rule is "trust the written type".
- A union `cast(A | B, v)`: `_T` = the union → narrowed rows (B1 gives no single owner). That is safe.

### 5. Counts
- Measured (grep, non-test, 17 projects): `cast(` 2,675 lines. With a capitalised class first: HA 499,
  weblate 192, polar 100, saleor 60, mealie 27, radio 16, zulip 12, healthchecks 5, dispatch 1.
- Measured: casts to a client/session type: 7 lines (HA `html5/notify.py:175,177` `ClientResponse`,
  `google_generative_ai_conversation/config_flow.py:222 genai.Client`; polar `OAuth2Client` ×2; zulip
  `SessionEngine`; HA pytest plugin, which is test support).
- Catalog rows: **0 measured**. Estimated: a few hundred receiver owners where the cast's result is called
  directly.

### 6. Dependencies
- None for the direct form (the scanner names the owner, and B1 is not involved). The `_match` `type[...]` rule.

---

## A14. `isinstance` narrowing only on a local, in an `if` body

### 1. Today
- `calls.py:1205-1260` `_narrowing` / `_isinstance_test`: only `isinstance(<local name>, C)` in an `if` test.
  The narrowing holds in the chosen body and past the `if` where the other body ends (`calls.py:1175-1203`).
- Probes: `A14_if_local` → `resolved`; **`A14_ifnot_raise`** (`if not isinstance(p, C): raise …; p.publish`) →
  `resolved` (already handled: the body that raises does not reach the join).
  **`A14_assert`** (`assert isinstance(p, C); p.publish`) → `[]`. **`A14_if_field`**
  (`if isinstance(self.p, C): self.p.publish`) → `[]`.

### 2. Java/Kotlin role
- Java `if (x instanceof Client c)` / Kotlin smart cast `if (x is Client) x.send()`: the compiler writes
  `checkcast`, and the facts name the owner. Kotlin smart-casts a `val` property as well (a stable value), but
  not a `var`.
- Looked up: "Branches" rows (decided tests) do not cover a type test. Searched "isinstance", "instanceof",
  "narrow" in value-reading-scenarios: no row (only the word `narrowed` for answers).

### 3. Smallest fix with existing mechanisms: yes, for `assert`. The field form is a question.
- `assert t` is `if not t: raise AssertionError`. Route `ast.Assert` through the same branch call with
  `narrows = self._narrowing(test)` and an implicit body that raises. This is the existing mechanism; no new word.
- `self.p` in the test: today the narrowing lives in `frame.values` (locals). Narrowing a field read needs a
  rule for when it ends (a write to `self.p`, or a call that may write it). Kotlin's answer is "only a stable
  `val`". That is a design choice → a question for the user. Low value (see the counts).

### 4. Ways to a wrong `resolved`
- `python -O` removes `assert`s. The value's class is the same either way; only the check goes away. A program
  that depends on the assert to be true is the code's own statement.
- A field narrowed, then changed by a call in between (`self.reset(); self.p.publish()`): this is why the field
  form is a question, not a fix.

### 5. Counts
- Measured (grep, non-test): `assert isinstance(` 580 (zulip 248, HA 250, polar 41, healthchecks 27);
  `if not isinstance(` 1,363 (most already handled when the body raises); `isinstance(self.…` in `if`/`assert`:
  232.
- Measured: on a client/session type, 4 lines, all zulip (`stripe.checkout.Session`, `bmemcached.Client`,
  billing sessions). None is a catalog owner.
- Catalog rows: **0 measured**. Estimated: tens of owners from `assert`. Low.

### 6. Dependencies
- None (scanner-side, the facts name the owner). Not gated by B1.

---

## Summary table

| Item | Fix with existing mechanism | New concept | Measured shape count (12 workspaces / 17 repos) | Catalog rows on pins |
|---|---|---|---|---|
| A6 | yes: the scanner's `__get__`-by-order rule in `_plain_attribute`; remove the `EXTERNAL` keep-beside | none | 1,088 open sites, library class declared | 0 |
| A7 | yes: `declared_types` reads `self.x: T`, emits the FIELD symbol (existing fact); empty collection takes the declared type | none | 5,213 open sites (4,074 HA decls) | 0 (the real client cases are A10) |
| A8 | yes: `_from_outside` gives a parameter write's written classes, type reader only | none | 93 open sites | 0 |
| A11 | one fact data change (`type[X]` kept as `TYPE_OF[X]`), R37 branch deleted | none, but it changes R37's premise: ask | 6,339 sites (815 `__call__`) | 0 |
| A12 | yes: an `arguments` field on the in-memory `Answer`, merged into `_mapped` | none; no fact format change | ≈4,200 dict/list R37 sites | 0 |
| A13 | yes: give `cast`'s type form its `type[C]` type; `_match` rule `type[V]`~`type[C]` | none | 912 casts to a class (2,675 `cast(`) | 0 |
| A14 | yes for `assert` (as `if not t: raise`); `self.x` form is a question | field narrowing rule: ask | 580 asserts, 232 field tests | 0 |
