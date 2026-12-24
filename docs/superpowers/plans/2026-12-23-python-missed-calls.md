# Missed Calls in Python Projects Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve the calls of parts A and B of the design: a class given to a generic function, and types read from type files together with the source.

**Architecture:** A library module is read as one syntax tree: its source, with the types of its type file written into it (`type_overlay.py`). Every reader of the tree stays as it is. The type reader then learns five rules of Python's typing specification.

**Tech Stack:** Python 3.12+, `ast`, DuckDB, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-python-missed-calls-design.md`

## Global Constraints

- A type file never removes an endpoint, a body or a call edge (spec §2).
- One rule for every library with a type file; no Django name in the reader (spec §5.2).
- Order of type files: installed stub package, the library's own `py.typed`, the copy in Sextant (spec §5.1).
- The type file and its version are part of the library fingerprint (spec §5.1).
- Nothing is imported or run. No new catalog word.
- One job per module (GUIDELINES §8). Test first.

## Review Focus

- A name that is a class in one branch and a variable in another (`Session = Client` after `class Session`): the argument gets no type.
- A type file older or newer than the library: a function it lacks keeps what the source says.
- A type file that defines a class in another module than the source does: the source's symbol stays.
- Two members of a union parameter that both fit with different types: no type, never a guess.
- A project whose environment is not installed: the answer is as today, with no error.

---

### Task 1: A class imported from another file is a class argument

**Files:**
- Create: `src/sextant/application/resolve/base/class_names.py`
- Modify: `src/sextant/application/resolve/base/effective_calls.py` (`_class_calls`), `src/sextant/application/resolve/base/written_types.py` (`argument_type`)
- Test: `tests/application/test_declared_receivers.py`

**Interfaces:**
- Produces: `class_names(workspace: Workspace) -> ClassNames`, once per load; `ClassNames.named(field: str) -> str | None`, the class `app/a/Model#` a module name `app/a#Model.` holds and nothing else.

- [ ] **Step 1: failing tests**: `test_a_class_of_another_file_fills_a_type_variable`: `make(Model).get(u)` in `b.py` with `Model` and `make` imported from `a.py` has owner `app/a/Model#`; the same through `make(cls=Model)`. `test_a_name_that_is_not_only_a_class_fills_nothing`: with `Model = other()` after `class Model`, no owner.
- [ ] **Step 2:** run, the first fails with an empty owner list.
- [ ] **Step 3:** move the `types` and `variables` sets of `_class_calls` into `ClassNames`; `_class_calls` and `argument_type` (kind `field`) ask it. JVM modules never build it from `argument_type`.
- [ ] **Step 4:** `tests/application` green. **Step 5:** commit.

### Task 2: The handler of a task under two decorators

Starts after PR #178 merges and this branch is rebased.

**Files:** Modify `src/sextant/application/resolve/values/readers.py` (`_decorators` walk). Test: `tests/application/test_python_celery.py`.

- [ ] **Step 1: failing test**: `@app.task` above `@allow_writer()`, `allow_writer` a `@contextmanager` generator function of the project: the `scheduled_work` handler and the inbound row name the function `f`. The same for `@shared_task`.
- [ ] **Step 2:** run, fails with no handler. **Step 3:** find the cause with systematic debugging, fix it by the stated `contextmanager` value model and the typed `ContextDecorator.__call__(self, func: _F) -> _F`. **Step 4:** green; saleor: 21 of 21 periodic jobs have a handler. **Step 5:** commit.

Ruling (2026-12-23, while reading for Task 3): one merged tree in place of two library readers. Each reader (tables, shapes, overloads, headers, bodies) already works on one tree per module, so the merge is one new module and one call, and no reader must choose a view. It gives the same answers as the table in spec §5.2.

### Task 3: Which file states a module's types

**Files:** Modify `src/sextant/ingress/extract/python/library_files.py`. Test: `tests/ingress/extract/python/test_type_files.py`.

**Interfaces:**
- Produces: `Source.types: Source | None`, the type file beside the source, by the spec's order: an installed stub package, the library's own `.pyi`, the copy in Sextant (not for a `py.typed` library). `Source.path` is the source file where there is one, else the type file.

- [ ] **Step 1: failing tests**, on installed folders the tests write: each step of the order; a module the type files lack has no `types`; a module only the type file has is read from it; the fingerprint changes with an installed stub package.
- [ ] **Steps 2–5:** red, implement, green, commit with Task 4 (the change alone would drop types).

### Task 4: The source tree with the types written into it

**Files:** Create `src/sextant/ingress/extract/python/type_overlay.py`. Modify `libraries.py` (`table`), `library_headers.py` (origin, `stub`). Test: `test_type_overlay.py`, `test_type_files.py`.

**Interfaces:**
- Consumes: `Source.types`.
- Produces: `with_types(source: ast.Module, types: ast.Module, ...) -> ast.Module`.

- [ ] **Step 1: failing tests**: a function gets the written types and keeps its body; overloads stand before the implementation; an attribute gets its type and keeps its value; a class gets type arguments for its parents and `Generic`, in the source's order; a parent that is a call is replaced by the type file's; a method only the type file has is added, unless a class of the source's lookup order defines it; a name the two files bind differently does not mix (`import datetime` against `from datetime import datetime`).
- [ ] **Steps 2–5:** red, implement, green, commit. The `requests` and `yaml` tests stay green.

### Task 5: A union parameter

**Files:** Modify `src/sextant/domain/type_solving.py` (`_match`). Test: `tests/domain/test_type_solving.py`, `test_declared_receivers.py`.

- [ ] **Step 1: failing tests**: `k: type[T] | Box[T] | Bag[T]` given `type[C]` gives `T = C`; given `Box[C]` gives `T = C`; `T | None` given `C` gives `C`; `type[T] | T` given `type[C]` is two answers, so `T` is unfilled.
- [ ] **Steps 2–5:** red; match each member alone, keep the one answer the fitting members agree on; green; commit.

### Task 6: An attribute the metaclass gives

**Files:** Modify `library_attributes.py`; the caller in `callees.py` for a read on a class. Test: `test_libraries.py`, `test_declared_receivers.py`.

- [ ] **Step 1: failing tests** on a plain library: `class Meta(type)` with `def __getattr__(cls: type[S], name: Literal["objects"]) -> Box[S]` and a property `best(cls: type[S]) -> Box[S]`: `C.objects.get().run()` and `C.best.get().run()` reach `C.run` for a project class `C(Base)`; `C.other` gets nothing; a class that writes its own `objects` keeps it.
- [ ] **Steps 2–5:** red, implement, green, commit.

### Task 7: The default of a type variable

**Files:** Modify `generic_classes.py` (`ClassShape.defaults`), `class_hierarchy.py` (`parameter_mapping`). Test: `test_generics.py`.

- [ ] **Step 1: failing test**: `Q = TypeVar("Q", default=Bag[T])`, `class Box(Generic[T, Q])`, `def all(self) -> Q`: `Box[C]` gives `Bag[C]`; `Box[C, Other]` gives `Other`; PEP 695 `class Box[T, Q = Bag[T]]` the same; a bare `Box` fills nothing.
- [ ] **Steps 2–5:** red, implement, green, commit. The resolver's `_mapping` gets the same through `type_parameters` in the header only if a test shows it needs it; a new fact key stops for the user.

### Task 8: A constructor and a `__get__` that state their own type

**Files:** Modify `library_calls.py` (`_construct`), `written_returns.py` (`_read_through`), and the resolver's `_through_descriptors` where the object read is another file's. Test: `test_generics.py`, `test_declared_receivers.py`.

- [ ] **Step 1: failing tests**: `def __init__(self: Link[M, M], to: type[M])` with `Link(C)` gives `Link[C, C]`; the overload `null: Literal[True]` gives `C | None`; a class attribute `owner = Link(C)` read on an object gives `C`, read on the class gives what the class overload states.
- [ ] **Steps 2–5:** red, implement, green, commit.

### Task 9: Ship `django-stubs`

**Files:** Create `src/sextant/resources/stubs/django-stubs/` (6.1.3, `LICENSE.md`, `METADATA.toml` with its version). Modify `pyproject.toml` (ruff and mypy exclusions). Test: `tests/application/test_django_managers.py`.

- [ ] **Step 1: failing tests** with the real Django of the test environment: each function of the small program (`a2` to `a11`, `a8` aside, a part C shape) reaches the project's method.
- [ ] **Steps 2–5:** red, add the files, green, commit. The wheel holds the folder.

### Task 10: Measure and document

- [ ] healthchecks `Check.create_flip` has 6 callers. All 20 pins: no endpoint lost.
- [ ] Missed calls counted again per project and per shape; each one left in parts A and B has a cause shown in its code.
- [ ] 60 newly resolved calls, drawn at random over 4 projects, checked against the code: no wrong target.
- [ ] Time and memory on Home Assistant and weblate against `main`.
- [ ] `docs/value-reading-scenarios.md`, `docs/coverage/python.md`, `CHANGELOG.md`. Full suite on 3.12.
- [ ] Independent review of the whole branch; Critical and Important findings fixed.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role"); the rows are quoted in the
design's own check.

| Rule | How the plan follows it |
|---|---|
| Reuse before new | Task 1 moves the existing rule of `_class_calls` to one place; Task 4 keeps every reader; Tasks 5 to 8 extend the one solver |
| One job per module | `class_names.py` (which names are classes), `type_overlay.py` (types into a source tree) |
| No new concept without the user | no catalog word, no fact key |
| Tell the truth | the Review Focus cases each give no type |
| Measured first | Task 10 repeats the design's count |
