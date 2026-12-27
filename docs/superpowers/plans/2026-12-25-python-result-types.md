# The Type of a Result in Python Projects: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native, one independent review at the end). Steps use checkbox (`- [ ]`) syntax.

**Goal:** the result of a call or a read has the type the code writes for it, so calls on it resolve, and no answer names a member its class does not have.

**Architecture:** the present reader of written types (`TypeReads`, `type_solving`, the scanner's `typing_rules`) is made complete, one Python feature for each task. No second reader. Function bodies are read last, and only where no type is written.

**Tech Stack:** Python 3.12, DuckDB, pytest.

**Spec:** `docs/superpowers/specs/2026-12-25-python-result-types-design.md` (approved 2026-12-25)

## Global Constraints

- No library or framework name in `ingress/extract/python` or `application/resolve` for these rules.
- No new fact key, catalog word or reason. A need for one stops the work and goes to the user.
- Two answers possible and the code does not decide: no answer.
- Types only: the value of a map item stays "not supported" (ruled 2026-11-23).
- One job per module; no file over 500 code lines, no function over 100.
- Tests use plain classes. A library appears only in the proof on a second library.

## The check after each task ("the count")

- [ ] The task's small programs run beside the real Python run: no `WRONG` line, no `EXTRA` that the real run excludes.
- [ ] Six projects, Home Assistant with all its libraries: gained, lost, other target, impossible members (`realsites`). Impossible members do not go up. Each lost group is explained.
- [ ] 40 gained targets read in the source. One wrong target stops the task.
- [ ] No endpoint lost. Home Assistant time and memory within 10 % of the baseline of Task 1.
- [ ] Full suite, ruff, format, mypy, import contracts. Commit.

Stop rule: Tasks 3 and 4 together gain less than 3,000: stop and tell the user.

## Review Focus

- A generic class two or more levels up, with plain parents, two parents, or a parent that renames the variable (`class Middle(Base[U], Generic[U])`).
- A subclass that gives fewer type arguments than its parent has variables, with and without defaults.
- A union whose one class has the member and the other has not: the answer names only what exists.
- A `TypedDict` key that is a variable, and `total=False` keys read with `.get`.
- A function with two returns, one of them unknown: the result stays unknown.

### Task 1: the baseline, and a type variable through a plain parent

**Files:** Modify `application/resolve/base/written_types.py` (`TypeReads._mapping`); test `tests/application/test_attribute_types.py`.

**Cause (measured):** `_mapping` walks only parents written with type arguments. `class First(Middle)` with `class Middle(Base[One])` stops the walk, so `self.data: T` has no type and every writer in the project answers (`pizone` in `hydrawise`).

- [ ] Home Assistant scanned alone, at the present code: time and memory are the baseline.
- [ ] Failing test: `First(Middle)`, `Middle(Base[One])`, `self.data: T`, another class puts a `Two`: `self.data.go()` in `First` is `One` only, `resolved`.
- [ ] Failing test: the same for a method `def get(self) -> T` read on a `First`, and for three levels.
- [ ] Test that must stay so: two parents that give one variable two classes give no answer.
- [ ] `_mapping` goes on through every written parent; a parent with no type arguments passes on what is known.
- [ ] The count.

### Task 2: the impossible members that are left

**Files:** by cause, each with its own failing test. Start: `realsites.py` on the scan of Task 1.

- [ ] The remaining calls in groups by cause; the largest groups first (`Schema#__getitem__`, `ECAirQuality#conditions`, `Variable#aux_properties`, `DaikinFactory#zones`, `HueBridgeV1`).
- [ ] For each cause: a small program that gives the wrong answer, then the fix. A member missing only because a library makes it at run time is no fault: it is listed.
- [ ] The 607 answers lost by the install, in the same way.
- [ ] The count.

### Task 3: row 1, a second name for a class, and a type file beside the source

**Files:** `ingress/extract/python/imports.py`, `declarations.py`, `library_files.py` (its reading of a type file, used for own files too); tests beside them.

- [ ] Failing tests: `Store = dict` then `s: Store[str, One]`; `Ones = dict[str, One]`; `class Store(dict[str, One])` stays as it is; `store.pyi` beside `store.py` states `def get(self) -> One`, the source writes nothing.
- [ ] Failing test: a type variable another file defines (`from app.b import T`, `class Top(Base[T])`,
  found in Task 1).
- [ ] A name assigned twice, or under a test, to two classes is no second name.
- [ ] The count.

### Task 4: row 2, one of several classes in a container, and an item chosen by a test

**Files:** `base/declared_types.py`, `base/written_types.py`, `values/`; tests `tests/application/test_attribute_types.py` or a new `test_result_types.py`.

- [ ] Failing tests: `xs: list[One | Two]`, `xs[0].go()` and `for x in xs: x.go()` are both classes, `narrowed`; `x = d["a"] if b else None`; `d.get("b") or One()`; `x = None` then `x = d["a"]`.
- [ ] A union with `Any` in it gives no closed answer.
- [ ] The count, and the stop rule.

### Task 5: row 4, an item of a `TypedDict`

**Files:** where the scanner reads `TypedDict` keys today (`declarations.py`, `typing_rules.py`, `frames.py`); the resolver's read of `__getitem__`.

- [ ] Failing tests: `d["one"].go()`, `d.get("one").go()`, a key of a parent `TypedDict`, `Required[One]`/`NotRequired[One]`.
- [ ] `d[key]` with a variable gives no answer. The value of `d["one"]` stays as it is today.
- [ ] The count.

### Task 6: row 3, an overload chosen by the written argument types

**Files:** `base/written_types.py` (`TypeReads.overload`), `ingress/extract/python/type_solving.py`.

- [ ] Failing tests: `def query(self, k: type[T]) -> Query[T]` called with `One`; `Key[One]` as an index; `d.get("a", [])` on `dict[str, list[One]]`.
- [ ] Two overloads that fit and give different classes: no answer, as today.
- [ ] The count.

### Task 7: rows 9 and 8, a library's written result, and `__get__` by who reads it

**Files:** by cause for row 9; `TypeReads.object_read` for row 8.

- [ ] Row 9: the five-line project with `django-stubs` 6.1.3 fails; the same shape in a library of plain classes fails; then the fix.
- [ ] Row 8 failing test: `__get__(None)` gives `Self`, `__get__(object)` gives `Two`: `Model.x.go()` is the class's, `model.x.go()` is `Two`.
- [ ] Saleor with both versions of the types: 6.1.3 loses nothing against 5.2.2 that the types still state.
- [ ] The count.

### Task 8: row 5, the helpers

**Files:** `ingress/extract/python/call_sites.py` (`cast`), `values/`.

- [ ] Failing tests: `cast(list[One], x)[0]`, `cast("One", x)`, `cast("list[One]", x)`, `next(x for x in xs)`, `next(iter(xs))`, `sorted(xs, key=lambda x: x.n)`, `getattr(hub, "one")`.
- [ ] `getattr(hub, name)` with a variable gives no answer.
- [ ] The count.

### Task 9: row 6, the function a library function gives back

- [ ] First the check of the design: which body `dataclass(frozen=True)(...)` calls, and whether its name helps a reader. If not: stop, ask the user.
- [ ] If so: failing test with a library factory of plain classes, the fix, the count.

### Task 10: row 7, a function with no written result

**Files:** `values/returns.py`.

- [ ] Failing tests: `return [One()]` then `make()[0].go()`; `return {"a": One()}`; two returns of two classes give both, `narrowed`.
- [ ] One unknown `return`: no answer. A recursive function ends.
- [ ] The count.

### Task 11: proof and review

- [ ] The rules on a library that no test names; `docs/value-reading-scenarios.md` rows; `CHANGELOG.md`.
- [ ] Suite on 3.12 and 3.14, 20 field pins, one independent review.

## Principles check

Reference: `docs/value-reading-scenarios.md`. Looked up: "Overloads that return different types give none" (kept); "a lookup by key" (kept for values); "the owner of a call on what a method with a written return gives" (reused). A type variable filled through a plain parent has the role of a Java class two levels below `Base<One>`, whose class file states it at `Middle`. No new concept.
