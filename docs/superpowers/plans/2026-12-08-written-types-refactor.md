# Written types: refactor before the PR

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** remove the structural debt that `fix/python-written-types` added (independent architecture review A1–A4, D2–D5, at 98efb62b), with no change to what Sextant reads except where A1 makes the resolver use the overload rule U1 named.

**Why:** the user, 2026-12-08: "One file grew by 1200 lines is just bad smell". `values.py` grew 9,134 → 10,417 lines and `calls.py` 3,725 → 4,345 on this branch.

**Source of the findings:** `/private/tmp/claude-501/-Users-yining-programming-ai-sextant/aa20223c-baf4-4e27-b3f8-a38dc11144ef/scratchpad/indep/architecture.md` (line numbers there are at 98efb62b; find the names at head).

## Global Constraints

- At the end: `src/sextant/application/resolve/values.py` <= 9,134 lines; `src/sextant/ingress/extract/python/calls.py` <= 3,725 lines (their sizes on main d27a9021).
- Tasks R1, R2, R4 change no row: the full suite passes with test edits limited to import paths; `scripts/check.sh --lint` passes (lint-imports: 4 kept, 0 broken).
- Task R3 may change rows only where the resolver's overload choice differed from the scanner's. U1 (user, 2026-12-07) named "the scanner's existing overload choice" as the rule. Every changed row on the 13 Python pins and HA is listed and judged. A lost true row or a new wrong row stops the task and goes to the controller.
- No new fact key, catalog word, truth rule or reason. No test weakened or deleted. GUIDELINES §3: touch only what a task lists.
- Header C3 dispatch (`dispatch.py` `_c3_search` vs `_search`/`_c3_order`) is NOT in this plan: it waits for the user's decision on the header-C3 rule.
- Commands: suite `.venv/bin/python -m pytest tests -q -n 6 --dist loadfile -p no:cacheprovider`; lint `PATH=.venv/bin:$PATH scripts/check.sh --lint`; pins `.venv/bin/python scripts/field_check.py <pin>` on a frozen copy of the head (`git archive <sha> src | tar -x -C <dir>`).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never commit `.serena/`. Never a bare `git stash`.

## Principles check

- **New concept:** none. R1, R2 and R4 move code and change no row. R3 makes the resolver use the overload rule that U1 names. It adds no fact key, word, reason or truth rule.
- **Shapes:** no row of docs/value-reading-scenarios.md changes meaning. Row 188 is stale today and is corrected with the other missing rows after the user's decisions on the rules in `decisions-review.md`.
- **Removing the cause beats detecting it:** R3 and R4 replace copies (overload choice, await rule, `type[X]` reader, the test-chose helper) with one rule each, and a text match (`detail.endswith`) with a field.
- **The rules the user has not approved** (decisions-review.md A1–A11) are moved, not changed. Their fate is the user's.

## Review Focus

1. A moved function that read walk state (`self._…` other than `self._index`) moved as if it were index-only. The result is a stale or missing memo, and rows differ on a pin, not in the suite.
2. An import cycle between `values.py` and the new module (lint-imports does not catch a cycle inside `application`).
3. Task R3: the scanner side changes its own rows because the shared function is a copy of the resolver's policy and not of the scanner's.
4. Task R3: `await` through a name and through an `async def` call (U8, U9, fix round 2) read twice after the await rule moves.
5. Task R4: D01, `schema.sql` and M04 describe the new `bound_receivers` meaning in the same words as the code.

---

### Task R1: `written_types.py` takes the written-type readers out of `values.py`

**Files:** Create `src/sextant/application/resolve/written_types.py`. Modify `values.py`, `shapes/arguments.py`, `receiver_binding.py` and any other importer.

- [ ] Move to module-level functions that take the `ValueIndex` (plus their own arguments). These are the `_Walk` methods that read only `self._index`: `_narrower`, `_admits_no_none`, `_solved`, `_as_base`, `_overload`, `_one_class`, `_awaitable`, `_mapping`, `_mapped`, `_plain_attribute`, `_descriptor_of`. Also move the module helpers `_fits`, `_same_type`, `_argument_type`, `_parsed`, `_declared_classes`, and the declaration-row helpers `implementations` and `written_parameter_types`. Before you move a method, read its body: a method that uses other walk state stays in `_Walk` (say which in the report).
- [ ] `_Walk` calls the functions; it keeps no forwarding wrappers.
- [ ] `_binding_writes`: lift each nested closure that captures no walk state to a module function in `values.py` or `written_types.py`. Keep the closures that do capture walk state.
- [ ] Importers (`shapes/arguments.py`, `receiver_binding.py`) import from `written_types`.
- [ ] Suite + lint green. Record the `values.py` line count. If it is still > 9,134, list the next index-only groups in the report. Do not move walk logic.
- [ ] Commit: `refactor: written_types.py holds the written-type readers (values.py −N lines)`.

### Task R2: `narrowing.py` takes narrowing out of `calls.py`

**Files:** Create `src/sextant/ingress/extract/python/narrowing.py` (beside `flow.py`). Modify `calls.py`.

- [ ] Move `_without`, `_type_test`, `_narrow_in`, `_unnarrow_after`, `_unended`, `_kept`, `_Eliminated`, `_common_base` and their private helpers. These are the narrowing work of U6, U7 and R33.
- [ ] `calls.py` <= 3,725 lines. If not, move the next self-contained group that this branch added (the await reading `_await_type`, or class-object reading). Name it in the report.
- [ ] Suite + lint green; commit `refactor: narrowing.py holds isinstance/type() narrowing (calls.py −N lines)`.

### Task R3: one overload rule, one await rule, one class-object reader

**Files:** `src/sextant/domain/type_solving.py`, `libraries.py`, `written_types.py`, `calls.py`, `receiver_binding.py`, `domain/symbols.py`, `typing_rules.py`.

- [ ] **A1.** Put the overload choice in `type_solving` over `Parameter` facts and `TypeRef` returns: bind, fit, and decide the positions it cannot decide by whether the matches write the same type. Several matches left → the closed list. This is the scanner's existing rule (`libraries.py` `_choose`, `_filled`, `_fits_type`; U1). The scanner adapts its AST to it once. The resolver's `_overload` and `_one_class` call it. A class-typed argument is checked on both sides. A test pins the shared function with one table of shapes: the same table, run through the scanner and through the resolver, gives the same answer.
- [ ] **D2.** One `awaited_type(...)` in `type_solving` (the last argument of `Awaitable`/`Coroutine`, else the third argument of the `Generator` that `__await__` returns). `calls._await_type` and the resolver's `_awaited`/`_awaitable` call it. U9's "never twice on an `async def`" stays where it is.
- [ ] **D3.** One constant for `builtins/type#` (keep `TYPE_OF_TYPE`), and `read_class_object` moves to `type_solving`. `calls._class_object_held`, `receiver_binding._union_members` and `written_types._declared_classes` use it. The f-string in `typing_rules.py` uses the constant.
- [ ] **Perf minors (same code):** memoize `_overload`/`_solved` by `(caller, ordinal)` so `model_validate` runs once per site. `fluent.py` `_chooses_under_tests`: once per load (`workspace.once`).
- [ ] Gate: suite, lint, the 13 Python pins and the 6 JVM pins on a frozen copy of the head, and HA (footprint <= 9.91 GB from `/usr/bin/time -l`, time recorded). Report every changed row with its judgment, and the call-edge counts per pin before and after.
- [ ] Commits: one per item (A1, D2, D3, perf).

### Task R4: the `bound_receivers` signal as data; one helper each for D4 and D5; the docs

**Files:** `receiver_binding.py`, `effective_calls.py`, `fluent.py`, `single_call.py`, `calls.py`, `mounts.py`; `docs/.../D01-graph-schema.md`, `schema.sql`, `M04-resolver.md`, `D00` summary table.

- [ ] **A3.** `_Found` gets a field for "an owner beside a `None` arm under a test not decided". `_none_on_a_branch` reads the field, not `detail.endswith(...)`. `detail` stays text for a person.
- [ ] **D4.** One helper for "a merge that a test chose" (now 4 copies: `fluent.py` x2, `single_call.py`, `calls.py` `arms`). **D5.** One helper for "not narrowed where the path names the test" (`mounts.py` `_stated`, `fluent.py` inline).
- [ ] **Docs.** D01 and `schema.sql`: `bound_receivers` can have `narrowed` on a row with no owner (R18 (c)). Say what it means and which reader uses it (`effective_calls`). M04: remove "(A12, open)". Add the readers `narrowed`/`narrowed_exact`, `awaited`, the header overload choice and the header pass-through. D00 summary row for `call_site`: add `narrowed`, `narrowed_exact`, `awaited`.
- [ ] Suite + lint green; commit per item.

### After R4 (controller)

- Final whole-branch review (most capable model) of d27a9021..head.
- Recorded, not built here: `imports.py` `import_prefix` and `pytest_collection.py` `imported_tests` read files before the reuse decision (measure a reuse run first).
