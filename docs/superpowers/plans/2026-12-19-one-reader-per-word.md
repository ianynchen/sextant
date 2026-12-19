# One reader for each shared catalog word (OI-632) Implementation Plan

> **For agentic workers:** executed natively (superpowers:executing-plans); the ledger is in the
> session scratchpad, not in the repo.

**Goal:** every catalog word that `application` or `api` reads has one reader module.

**Architecture:** the owner of a shared word (`chain_entries`, `mount_rules`) reads it once; the
other modules take the owner's record or a bool from their caller. A structure test holds it.

**Tech Stack:** Python 3.12+, pytest, `ast`.

**Spec:** `docs/superpowers/specs/2026-12-19-one-reader-per-word-design.md`

## Global Constraints

- No row changes: `scripts/facts_diff.py` on the 12 Python pins and the fixtures shows 0 differ.
- No new catalog word, fact, kind or truth rule.
- The one visible change is the design's: `path_fallback: null` on a root of a route catalog is
  no longer refused.

## Review Focus

- A catalog whose `terminal` entries hold `terminal_via_argument`: the mount check must still see
  that method name (`Terminals.via_argument` keys).
- A `fluent` catalog without `mount` and with `path_join: null`: `path_join` stays None.
- A combinator catalog: `path_join_of(catalog, mounts=False)` gives what it gives today.

## Principles check

- **Instance of:** part 3 of the coupling design (one owner for each word); low findings on new
  mechanisms are fixed.
- **Existing mechanisms reused:** `ChainWords`, `Root`, `Terminals`, `MountRules`,
  `validated_word_fallback`, `OWNERS`.
- **Looked up:** a catalog word read by more than one module → docs/value-reading-scenarios.md
  "Find it by role": searched "roots", "mount", "terminal", "supertype": no row is about which
  module reads a word.
- **New concepts (GUIDELINES §8.9):** none.

---

### Task 1: The test sees a word with two readers

**Files:** Modify `tests/architecture/test_catalog_word_readers.py`

- [ ] Add `_word_reads(source: str) -> set[str]`: the literal keys read from a name or attribute
  whose last part is `matches` (`m["k"]`, `m.get("k")`, `"k" in m`), and
  `SAME_NAME_OTHER_STYLE: dict[str, set[str]]` with the six names and their two or three modules,
  each with a one-line reason.
- [ ] `test_each_word_has_one_reader`: over `application` and `api`, every word with more than
  one reader module is a key of `SAME_NAME_OTHER_STYLE` with exactly those modules.
- [ ] `test_a_word_read_is_found_through_a_parameter`: `_word_reads` finds
  `def f(matches): return matches.get("x")` and `catalog.matches["y"]`.
- [ ] Run: RED with the five words of the design.

### Task 2: `supertype` and `class_label` are read once

**Files:** `shapes/chain_entries.py`, `shapes/chain_capture_rules.py`, `shapes/class_paths.py`

- [ ] `with_class_path(captures, catalog, where, labelled: bool)` and
  `with_handler_through(captures, catalog, where, through: bool)`; `roots_of` and `steps_of`
  take the two answers from `chain_words`; `class_label_rules(entries, source)`.
- [ ] Run `tests/application` for chains and the Task 1 test: `supertype`, `class_label` no
  longer reported.

### Task 3: `mount_rules` takes the chain; `path_join_of` takes `mounts`

**Files:** `shapes/mount_rules.py`, `shapes/inbound_routes.py`, `engines/fluent/words.py`,
`engines/combinator/words.py`

- [ ] `mount_rules_of(catalog: Catalog, chain: ChainWords) -> MountRules | None`;
  `path_join_of(catalog: Catalog, mounts: bool) -> str | None`.
- [ ] Run the mount and route tests and the Task 1 test: `roots` (from `mount_rules`),
  `terminal`, `mount` no longer reported.

### Task 4: A root's `path_fallback` is read by `chain_entries`

**Files:** `shapes/chain_entries.py`, `engines/fluent/words.py`

- [ ] `Root.path_fallback: WordFallback | None = None`, read with `validated_word_fallback`;
  `fluent._path_fallback(matches, chain, catalog)` reads it from `chain.roots`.
- [ ] Run the Task 1 test: GREEN.

### Task 5: Gates and docs

- [ ] `docs/open-issues.md`: the OI-632 row, closed; CHANGELOG line if the part PRs had one.
- [ ] Full suite with e2e; `facts_diff` against `main`: 0 differ; one fresh reviewer.
