# The three low findings on part 4's mechanisms (OI-628, OI-629, OI-630)

Approved by the user 2026-12-18 ("Approve with (a)"). A small change: one pull request from `main`.

## Intent

Part 4 of SEXTANT-603 built the value index's records and folds. Its final review left three low
findings on those new mechanisms. None gives a wrong row today. The user's rule: low findings on
mechanisms just built are fixed, not only logged.

## The three fixes

1. **OI-630 — `ValueIndex` refuses an assignment after `__init__`.** `__slots__` already refuses a
   new attribute; a `__setattr__` refuses a write once `__init__` is done (it allows writes while
   `_folds` is not yet set, and `__init__` sets `_folds` last). `index.calls = other` gives an
   `AttributeError`. No read costs more. Nothing in `src`, `tests` or `scripts` assigns to an
   index, copies it or pickles it.
2. **OI-628 — the walk guard sees a write into an object a fold hands out.** The guard
   (`tests/architecture/test_nested_walks_pass_their_reads.py`) follows writes on `self.x`,
   `index.x` and `fold(...)` tables only. It learns which class each fold builder returns
   (`markers_read -> MarkersRead`), and counts a write to an attribute or an item of an object of
   that class as a write into `fold(<builder>)`. The one write that exists
   (`parameter_markers.built_markers`: `held.found, held.building = found, False`) is named in
   the guard's list of writes that are no cache, with its reason: `found` is read only by
   `root_walks.parameter_markers`, a root walk with no asker to hand reads to (an asker reads
   `held.kept`), and `building` is a re-entry guard.
3. **OI-629 (a) — `Stated` holds a frozen deep copy of the catalog's words.** When `_stated`
   builds the record, each dict becomes a `MappingProxyType` and each list a `tuple`,
   recursively. A write into a stated word then fails at once, and the catalog is never shared
   with the index. Where a reader serializes a word (`bean_injection.injected_parameters`:
   `json.dumps(models, sort_keys=True)`), it serializes the frozen form (`default=dict`).

## Approaches considered for OI-629

- (a) frozen deep copy — chosen by the user: a write fails at once. Risk: a reader that checks
  `isinstance(x, dict | list)` or serializes the value; the readers were read (`statements`,
  `recipes`/`beans`, `parameters`/`bean_injection`, `hand_offs`), and `json.dumps` is the one
  found. `facts_diff` is the gate.
- (b) plain deep copy: the catalog is safe, the index can still change its own copy.

## Principles check

- **Instance of:** GUIDELINES §8: "architecture rules are enforceable" (OI-628), immutable records
  (OI-629, OI-630), and the user's rule that low findings on new mechanisms are fixed.
- **Existing mechanisms reused:** `__slots__` on `ValueIndex`; the frozen dataclass `Stated`; the
  guard's `_written` and `_NOT_A_CACHE`; `fold`.
- **Looked up:** an internal record of the tool → docs/value-reading-scenarios.md "Find it by
  role", searched "frozen", "immutable", "cache": no row. No code shape is read differently.
- **New concepts (GUIDELINES §8.9):** none. No catalog word, fact, kind or truth rule.
- **Measured first:** nothing in `src`, `tests` or `scripts` assigns to a `ValueIndex`, copies or
  pickles it; the readers of the stated words are `statements`, `recipes`/`beans`,
  `parameters`/`bean_injection`, `hand_offs`, and the one that serializes is `bean_injection`.

## Non-goals

- Freezing the catalog itself (`application/ports/catalogs.py` holds plain dicts everywhere).
- Any change to what the walk reads or answers: no row changes.

## Left to the builder

The name and place of the freezing function (beside `_stated`), and how the guard maps a builder
to its class (from the builder's return annotation).
