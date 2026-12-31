# The written type first: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native, one independent review at the end of each part). Steps use checkbox (`- [ ]`) syntax.

**Goal:** the type a call is made on is found as fast in Python as in Java, with the same endpoints and no wrong type added.

**Architecture:** two rules, each its own pull request. Rule 1 stops walks that can find nothing. Rule 2 takes the written return type before the body.

**Tech Stack:** Python 3.12, DuckDB, pytest.

**Spec:** `docs/superpowers/specs/2026-12-30-written-type-first-design.md` (approved 2026-12-30)

## Global Constraints

- No project, library or framework name in engine code. Tests use invented names.
- No new catalog word, fact key, kind or reason.
- A wrong type is worse than no type.
- One job per module; no file over 500 code lines, no function over 100, at most 8 parameters.

Paths are under `src/sextant/application/resolve/` unless written in full.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role"). The table of the design holds for this plan. Each task reuses a reader that exists: what a type is also an object of is `Overloads.is_a`, what a call is written to give is `TypeReads`, where a method is found is `Dispatch.order_through_headers`. No new word, key, kind or reason.

## Review Focus

- A terminal called on a variable written as a PARENT of the chain's type (`Base b = chain.step(); b.send()`): walked, one row (Task 1).
- A terminal called on a CLASS BELOW the chain's type: walked (Task 1).
- A chain call whose written return is absent or `Any`: the rule is off for that catalog, no row lost (Task 1).
- A written return that is a union, `X | None` or `Self`: each class counts, `None` does not, `Self` is the owner (Task 1).
- A body answer that lacks the called method: no type, never a wrong one (Task 3).

---

# Part 1: no walk back from a type the catalog does not use (branch `feat/written-type-first`)

### Task 1: the types a chain can be on

**Files:** Create `shapes/chain_types.py`; modify `shapes/chains.py` (`chain_ends`, `_RootlessWalk`, `_rootless_walk`); test `tests/application/test_chain_types.py`.

**Produces:** `chain_types.other_types(index: ValueIndex, started: Iterable[Mapping[str, Any]], names: Collection[str], stated: Collection[str]) -> Callable[[str], bool]`: whether a type is one no chain can be on. `started` are the calls that match a root, `names` the roots' and steps' methods, `stated` the types the catalog names.

- [ ] Failing tests, counting the walks started (`chains._walk_back`) and the rows, for JVM facts and for Python source with an invented library `chainlib`:
  - a terminal's name called on an unrelated known type starts no walk;
  - a chain started in a helper and finished in another method keeps its row;
  - the cases of Review Focus for Task 1, one test each.
- [ ] A type is another type where it is none of the chain's types, none of their parents and no class below one. Where a parent of it, or of a chain type, is not read, it is not known to be another type.
- [ ] What a call gives: the owner for a construction; else the descriptor's return on the JVM; else the written return of the method the lookup order finds, or of its type header.
- [ ] `tests/application`, `tests/architecture`, ruff, format, mypy, import contracts pass. Commit.

### Task 2: measure and deliver

- [ ] Home Assistant cold against main: every endpoint, call edge and receiver identical; instructions written in the pull request.
- [ ] The 19 pinned projects and the 12 services: identical rows.
- [ ] Both full suites (3.12, 3.14), one independent review, its Critical, Major and Low findings fixed. Pull request.

# Part 2: the written return first (its own branch, after Part 1 is merged)

### Task 3: a call gives its written return type (a, b)

**Files:** Modify `values/walking.py` (reader field `written_first: bool`), `values/producers.py` (`_produced`), `passes/receiver_paths.py` (`paths`); test `tests/application/test_declared_receivers.py`.

- [ ] Failing tests: `def make() -> Base: return Sub()`, `make().go()` is on `Base`; no body is walked for it; `make().only_sub()` is on `Sub`; a body whose class lacks the called name gives no owner; no written return reads the body.
- [ ] `docs/value-reading-scenarios.md`: the row of the written return says it answers before the body.

### Task 4: a type variable is its limit (c, d)

**Files:** Modify `base/declared_types.py`, `base/type_arguments.py`, `base/written_types.py`, `src/sextant/ingress/extract/python/class_heads.py`; tests `tests/application/test_attribute_types.py`, `tests/ingress/extract/python/test_generics.py`.

- [ ] Failing tests: `class Box[T: Item]`, `self.item: T` is an `Item`; the nearest class's limit wins; `TypeVar("T", bound=Item)` gives the same fact and answer; `Registry(base=Item)` with `T` limited to `Named` gives `Item`, never `Named`.

### Task 5: measure and deliver, as Task 2; 45 changed types read in the source.
