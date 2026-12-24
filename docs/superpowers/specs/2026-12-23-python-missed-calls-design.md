# Missed calls in Python projects: type files read together with the source

Status: draft, for approval.

## 1. Why

Sextant misses calls to the project's own methods: 93 of 428 in healthchecks, 222 of 844 in
bookwyrm. A missed call is a wrong answer to "who calls this?". The ruling is to resolve these
calls, not to list them as unknown.

Causes, from each missed call and its source line (grouped by text pattern, so the counts are
approximate):

| Shape | healthchecks | bookwyrm | Part |
|---|---|---|---|
| `Check.objects.get(...)`, `.filter(...).first()`, a loop over a queryset | 26 | 32 | B |
| `get_object_or_404(Check, ...)`, and project copies of it | 6 | 45 | A, B |
| `Profile.objects.for_user(...)`, a manager class of the project | 11 | 0 | B |
| `check.project`, `user.profile`, `project.check_set.all()` | 16 | 9 | B, C |
| `apps.get_model("bookwyrm.User")`, a model named by text | 0 | 23 | C |
| `request.user`, `request.profile` | 8 | 7 | C |
| Other: property reads, untyped parameters, values of a dict, forms, pydantic | 26 | 106 | D |

Two causes are confirmed in the facts:

- `plain(Check)` with `Check` imported from another file: the argument is written as a read of the
  name `app/models#Check.`, and `TypeReads.argument_type` gives such a read no type. With a class
  of the same file the call resolves.
- `Profile.objects.for_user`: Django writes `class Manager(BaseManager.from_queryset(QuerySet))`.
  That base is a call, so `Manager` gets no type header.

## 2. Goals and non-goals

- Goal: resolve parts A and B in this work. Parts C and D follow (§6).
- Goal: a type file never removes an endpoint, a body or a call edge.
- Non-goal: run `mypy` or the `django-stubs` plugin. Nothing is imported or run.

## 3. Approaches

1. **Read the type file and the source together (recommended).** The source says what exists and
   what runs; the type file says the types. Cost: the library reader holds two files per module.
2. The type file replaces the source, as Sextant does today for `requests`. Tested with Django:
   healthchecks went from 568 to 508 endpoints, and `create_flip` stayed at 3 of 6 callers.
3. Write Django's types in our catalogs. The catalog word `returns_new` states one fixed type; it
   cannot say "the class you passed in". It needs new words and our own upkeep per release.

## 4. Part A: plain Python

- A class imported from another file is a class argument, as a class of the same file is. The check
  that the module binds the name to the class alone exists (`ProjectHeaders.binds_class` in the
  scanner, `effective_calls._class_calls` in the resolver) and is reused.
- The two-decorator bug: `@app.task` above `@allow_writer()`, where `allow_writer` is a
  `@contextmanager` function. The task keeps its handler. This part starts after PR #178 merges,
  because it touches the same code.

## 5. Part B: types and source together

### 5.1 Which type file

First that applies, for each library:

1. a stub package installed in the project's environment (`django-stubs`, `requests-stubs`);
2. the library itself, where it ships its types (`py.typed`), as today;
3. the copy in Sextant: typeshed, as today, and `django-stubs` 6.1.3 (3 MB, MIT, license file kept).

The choice and its version are part of the library fingerprint, so a change reads the project again.

### 5.2 Who says what

| Question | Answered by |
|---|---|
| Which modules, classes and functions run; bodies; decorators; values | source |
| Parameter types and return types, overloads | type file, else source |
| Type parameters of a class, type arguments of its parents | type file, else source |
| The parents of a class | source; the type file where the source's parent cannot be read (`from_queryset(...)`) |
| The type of an attribute | type file, else source |
| A method that only the type file has (`Manager.get`, which Django makes at run time) | type file: a type, no body |

So a version difference has a bounded effect. A function the type file lacks keeps what the source
says. A function only the type file has matters only where the project writes a call of it.

The rule is one rule for every library with a type file, not a Django rule. The libraries that
typeshed covers get their source back too.

### 5.3 What the type reader must learn

Each is a rule of Python's typing specification, tested on plain Python classes, not on Django:

- a union parameter: `klass: type[T] | Manager[T] | QuerySet[T]` takes `T` from the member that fits;
- an attribute from a metaclass: `__getattr__(cls: type[S], name: Literal["objects"]) -> Manager[S]`,
  and a property of a metaclass (`_default_manager`);
- the default of a type variable: `Manager[Check]` leaves its second one as `QuerySet[Check]`;
- a constructor that states its own type: `def __init__(self: ForeignKey[M, M], to: type[M])`;
- `__get__` overloads chosen by "read on the class" or "read on an object".

## 6. What follows, each with its own short design

- **Part C, Django rules that no type file states:** `ForeignKey("User")`, `project.check_set`,
  `related_name`, `apps.get_model("app.Model")`, `request.user`, and queryset methods on a manager
  (`as_manager()`, a manager with no written model). `mypy` needs its Django plugin for these.
  They need new catalog words, so they stop for approval.
  Looked up: a class named by its text or label → `class_label` ("A registration names a class and
  the path is built from it"), to be reused for `"app.Model"`; an attribute that a declaration on
  another class adds (`check_set`; the role of a JPA `mappedBy` collection, which Java writes as a
  typed field) → searched "Find it by role" and the value-model forms: no row.
- **Part D:** the rest, then the causes in mealie, redash and Home Assistant.

## 7. Checks

- Test first for each rule in §4 and §5, on a small program.
- `Check.create_flip` in healthchecks shows its 6 callers.
- Every Django pin: no endpoint lost. The missed calls counted again, per shape, and each one left
  in parts A and B has a cause shown in its code.
- A sample of the newly resolved calls checked against the code: a wrong target is worse than none.
- Scan time and memory on Home Assistant and weblate against `main`. Each library module may now
  read two files; only modules that a project name leads to are read, as today.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role").

Looked up: a type a library's file states for a call → "`await` on a value: the awaited type from
the written signature" and the rows on written returns; the mechanism (type headers, the solver of
type variables) is reused, not doubled. JVM role: a class file states the types of a library call.

| Rule | How the design follows it |
|---|---|
| Resolve, do not list as unknown | every shape of parts A and B gets an owner; C and D follow |
| Tell the truth | two answers give no type; the source decides what exists |
| Generalize before special-casing | §5.2 is one rule for every library with a type file; §5.3 are rules of the typing specification |
| No new concept without the user | no catalog word in A and B; part C stops for approval |
| Measured first | §1 counts each missed call by shape |
| Optimize early | only modules a project name leads to are read; each file is read once per view; §7 measures time and memory |
