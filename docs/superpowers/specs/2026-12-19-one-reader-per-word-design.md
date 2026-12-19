# One reader for each shared catalog word (OI-632)

A small change: one pull request from `main`, before part 6 of SEXTANT-603.

## Intent

Part 3 of SEXTANT-603 says: "every word is read once, checked once, and has a type". A
measurement on `main` 4182a4b4 (2026-12-19) found five shared words that two or three modules
still read from `catalog.matches`:

| Word | Owner | Also read by |
|---|---|---|
| `roots` | `shapes/chain_entries.py` | `shapes/mount_rules.py:178` (the method names), `engines/fluent/words.py:279,290` (a root's `path_fallback`) |
| `terminal` | `shapes/chain_entries.py` | `shapes/mount_rules.py:176` (the method names) |
| `supertype` | `shapes/chain_entries.py` | `shapes/chain_capture_rules.py:323` (is it declared) |
| `class_label` | `shapes/chain_entries.py` | `shapes/class_paths.py:48` (through a parameter named `matches`), `shapes/chain_capture_rules.py:298` (is it declared) |
| `mount` | `shapes/mount_rules.py` | `shapes/inbound_routes.py:84` (is it declared) |

No row is wrong. The cost: a change of one of these words is made in two or three places, which
is the coupling part 3 removes. The structure test checks only *which modules* read the
dictionary, so it did not see this. The user's rule: low findings on mechanisms just built are
fixed.

## The fix

The owner reads the word once. Every other module takes what the owner gives.

1. **`supertype` and `class_label`.** `chain_words` reads both words once. It tells
   `with_handler_through` and `with_class_path` (through `roots_of` and `steps_of`) whether
   the catalog declares each word. `class_label_rules` takes the declared entries, not the
   dictionary.
2. **`roots` and `terminal` in `mount_rules`.** `mount_rules_of(catalog, chain)` takes the
   catalog's `ChainWords`. The root method names are `{root.method for root in chain.roots}`.
   The terminal method names are `chain.terminals.names | set(chain.terminals.via_argument)`,
   the same set the raw read gives today. The one caller (`fluent/words.py`) already holds
   `chain`.
3. **`mount` in `path_join_of`.** `path_join_of(catalog, mounts)` takes a bool from its caller.
   `mount_rules_of` passes `True` (it calls it only for a catalog that declares `mount`).
   `fluent` reads `path_join` from its `MountRules` when it has one, and otherwise asks
   `path_join_of(catalog, mounts=False)`. `combinator` passes `False`: no combinator word or
   catalog has `mount`.
4. **A root's `path_fallback`.** `Root` gets `path_fallback: WordFallback | None`, which
   `chain_entries` reads and checks with `validated_word_fallback`. `fluent` builds its
   `PathFallback` from `chain.roots`, and refuses a root's fallback in a route catalog from the
   record. The catalog-level `path_fallback` stays a `fluent` word.
5. **The test.** `tests/architecture/test_catalog_word_readers.py` gets
   `test_each_word_has_one_reader`. For every word that a module of `application` or `api` reads
   by a literal key from a name that ends in `matches` (attribute, variable or parameter), the
   set of readers has one module. The exceptions are listed in `SAME_NAME_OTHER_STYLE`, each
   with its reason: one name that two styles use with two meanings (`all_methods`,
   `bypassed_by`, `dispatch`, `item_segment`, `members`, `supertype`). A catalog has one style,
   so each catalog still has one reader for each word. `shadow` stays outside: it reads no
   literal key.

## One visible change

A route catalog with `path_fallback: null` written on a root is no longer refused, because the
record cannot tell "written as null" from "not written". Every other broken catalog is refused as
today, but when one catalog has two mistakes, the other mistake can now be named first.
Shipped catalogs are valid.

## Principles check

- **Instance of:** part 3 of the approved coupling design (one owner for each word), and the
  user's rule that low findings on mechanisms just built are fixed.
- **Existing mechanisms reused:** `ChainWords`, `Root`, `Terminals`, `MountRules`,
  `validated_word_fallback`, the `OWNERS` test.
- **Looked up:** a catalog word read by more than one module → docs/value-reading-scenarios.md
  "Find it by role": searched "roots", "mount", "terminal", "supertype": the rows name the words
  (`dispatch`, `bypassed_by`, "Mounts and prefixes") but no row is about which module reads them.
  No code shape is read differently.
- **New concepts (GUIDELINES §8.9):** none. No catalog word, fact, kind or truth rule.
- **Measured first:** the reads above, on `main` 4182a4b4, with the old SEXTANT-603 measure;
  10 other words that more than one module reads are the catalog loader (`ingress/catalogs`) or
  the same name in two styles.

## Non-goals

- The words of one style that two styles spell the same way (they stay with their engine).
- Any change of rows: `facts_diff` on the 60 pinned repositories must show 0 differ.

## Left to the builder

How the two "declared" answers travel from `chain_words` to the capture rules (two bools or one
small record).
