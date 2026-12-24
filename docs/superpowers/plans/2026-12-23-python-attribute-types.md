# Attribute Types in Python Projects: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native, one independent review at the end). Steps use checkbox (`- [ ]`) syntax.

**Goal:** the type of an attribute (`self.x`, `hub.x`) is what its class says it is, so calls on it resolve.

**Architecture:** the scanner marks an attribute read `read` and writes it for every value, not only a parameter. The resolver answers a read with the attribute's binding (`Bindings.binding`), the reader `self.x` uses today, or with the getter's return where a descriptor wraps the method.

**Tech Stack:** Python 3.12, DuckDB, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-python-attribute-types-design.md`

## Global Constraints

- Types only: the value of an attribute on an object from outside stays `external`.
- No library or framework name in `ingress/extract/python` or `application/resolve` for this rule.
- One job per module; no file over 500 code lines, no function over 100.
- `FACT_SCHEMA_VERSION` 31 to 32. `read` is `true` or absent, never `false`; absent on the JVM.

## Review Focus

- `hub.make().go()` against `hub.make.go()`: a call gives what `make` returns, a read the attribute.
- `cb = hub.run` (a method read, not called): the value is the function, never what it returns.
- A subclass that writes the attribute again, or overrides a property.
- A class of a library that is not installed, as a written type.
- Home Assistant: rows, time and memory with one more site for each read.

### Task 1: the mark `read`

**Files:** `domain/facts.py` (`CallSiteFact.read: bool | None = None`), `domain/version.py`, `storage/duckdb/tables/call_sites.py`, `docs/components/D00-fact-schema.md`, `ingress/extract/python/callees.py`; test `tests/ingress/extract/python/test_attribute_reads.py`.

- [ ] Failing test: in `def f(h): h.x; h.x()`, the first site has `read` true, the second has none.
- [ ] `Callee.read: bool = False`, set by `_getter` and `parameter_read`; `CallSites.invoke` writes it.

### Task 2: a read on every value

**Files:** `callees.py` (`parameter_read` becomes `value_read(base, node, scope)`), `expressions.py`; same test file.

- [ ] Failing tests: `h.a.b.go()`, `x = make(); x.a.go()`, `self.h.a.go()` have one site for each read, each on the one before; `self.prop`, `prop` a property of the class or of a parent, is a site `prop` on the class, `read`.
- [ ] A value the facts do not name still gives no site.

### Task 3: the type of a read

**Files:** new `application/resolve/values/attribute_types.py` (`AttributeTypes.answers(row, owner, path, frames)`), used by `returns.py` and `producers.py`; `base/written_types.py` (the methods a descriptor wraps); `base/named_targets.py` (`passes` becomes "is not a read"); test `tests/application/test_attribute_types.py`.

- [ ] Failing tests, each row of the spec's §1, plus: two assignments give two owners, `narrowed`; `hub.make().go()` uses the return of `make`; `cb = hub.run; cb.go()` names nothing; a project's own descriptor class behaves as `property`; a value reader still says `external` for `hub.url`.

### Task 4: type variables and types not installed

- [ ] Failing tests: `class Fan(Entity[Coordinator])`, `self.coordinator` set by `Entity.__init__(self, c: T)`; `self.c = c`, `c: Client` of a library that is not installed.

### Task 5: measure, document, review

- [ ] Six projects against `newe`/`newc`: endpoints, unresolved, 60 new targets read; Home Assistant time and memory.
- [ ] A second library: a rule proved with a library no test names.
- [ ] `docs/value-reading-scenarios.md` rows, `CHANGELOG.md`, full suite on 3.12 and 3.14, 20 field checks, one independent review.

## Principles check

Reference: `docs/value-reading-scenarios.md`. Looked up: "Field read on an object from outside | `external`; never another object's value" (kept, for values); "The owner of a call on a field assigned from a typed parameter ... the written type is the type" (reused for `hub.x`). No new catalog word. The one new fact key, `read`, is approved.
