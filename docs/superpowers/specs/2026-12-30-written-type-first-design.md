# Python: the written type first, as Java

Date: 2026-12-30. State: APPROVED by the user on 2026-12-30: a call goes where the written type
says ("follow the call graph faithfully").

## 1. Goal

Find the type a call is made on as fast in Python as in Java, with the same endpoints and with no
wrong type added. Two rules, each its own pull request. No project, library or framework is named
in either.

## 2. Rule 1: no walk back from a type the catalog does not use (pull request 1)

Today: a catalog names the last call of a chain by its method (`get`). Sextant walks back from
every call with that name, `dict.get` too.

New: where the type a call is made on is known, and no chain of the catalog can be on that type,
there is no walk back. The types a chain can be on, found once per catalog:

1. the type its first call is made on, and the type that call gives;
2. the type each next call of the chain gives, until there is no new type;
3. the types the catalog itself names.

What a call gives is read from the JVM descriptor, or from Python's written return type: one
function for both. Where a call of the chain gives no known type, the rule does not apply to that
catalog. An unknown type is walked as today.

Change: `resolve/shapes/chains.py`.

## 3. Rule 2: a call gives its written return type (pull request 2)

Only for the reader that finds the TYPE a call is made on. The reader of values (a topic name, a
URL) reads bodies as today.

- **a. Written type first.** `def unit(self) -> U` gives `U`. The body is read only where no
  return type is written, or where the written type does not have the called method.
- **b. An answer from a body must have the called method.** A class without it is no answer.
- **c. A type variable that nothing fills is its limit.** `class PoUnit[U: pounit]`: `self.unit`
  is a `pounit`. The limit comes from the nearest class that writes one. It is used only for a
  read on the method's own object; on any other object the arguments may say more
  (`ClassRegistry("...", base_class=BaseAddon)`), so they are read first, as today.
- **d. Both ways to write a limit are read:** `class X[T: Base]` (in the facts today) and
  `T = TypeVar("T", bound=Base)` (not in the facts today). The key is `type_parameters.bounds`,
  which exists. No new key, no new catalog word.

Changes: `base/written_types.py`, `base/declared_types.py`, `base/type_arguments.py` (c);
`values/producers.py`, `values/walking.py`, `passes/receiver_paths.py` (a, b);
`ingress/extract/python/class_heads.py` (d).

## 4. What the trial showed

In-memory patches on main, one run each. (b) and (d) were not in them. The Home Assistant run also
had rule 1.

| | weblate | Home Assistant | redash |
|---|---|---|---|
| time to find types, main | 338 s | 276 s | 9.6 s |
| with rule 2 | 94 s | 125 s | 1.6 s |
| endpoints | 1,046, identical | 419, identical | 92 |
| calls | 41,856 | 221,146 | 8,351 |
| calls that lose their type | 7 | 1 | not counted |
| calls that gain a type | 145 | 245, of which 110 wrong | not counted |

- Rule 1 on Home Assistant: 15.2T to 11.6T instructions; every endpoint, call edge and receiver
  identical. It read JVM descriptors only, so the gain is measured again with written returns.
- The 110 wrong ones are one shape: `event.data.get(...)` on `Event`, whose `T` has the older form
  of limit, was given `bool` and `float`. (b) refuses them and (d) gives `Mapping`.
- About 110 wrong types of main on weblate are corrected (a unit of a PO file was a `TS1Item`).

## 5. What changes for the reader of a document

`def make() -> Base: return Sub()`, then `make().go()`. Today the call goes to `Sub.go`. With rule
2 it goes to `Base.go` and to each class below `Base` that writes its own `go`, as Java. On Home
Assistant 19,027 call edges go and 20,881 come, of 693,981. Endpoints do not change; the methods
an endpoint can reach do, a little.

## 6. Approaches

- **Chosen:** the two rules above.
- **A table of all types, found once.** Tried on 2026-12-30: no more gain, 1,315 types lost on Home
  Assistant and some wrong.
- **Limit only.** Corrects wrong types, saves no time.
- **Never read a body.** Fastest (weblate 47 s), but 43 calls lose their type.

## 7. Checks before each pull request

- a failing test first for each rule and each of a to d; rule 1 in Java and Python; invented names;
- Home Assistant first, cold, against main; then weblate, redash, dispatch, zulip, saleor, the 12
  Kafka/SQS services and the 19 pinned projects;
- every endpoint that changes is read in the source; 45 changed types, chosen by chance, are read
  in the source, and a wrong one stops the pull request;
- both full test suites (Python 3.12 and 3.14).

## 8. Existing rules this changes

`docs/value-reading-scenarios.md`, row "The owner of a call on a field assigned from a typed
parameter ... or on what a method with a written return gives": a written return now answers before
the body, not only where the body gives nothing. Rows for parameters and attributes do not change:
a caller's narrower class still comes first there.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role").

| Rule | How the design follows it |
|---|---|
| Correlate across languages first | a Java call takes the written return type, and a type variable is its bound (erasure); rule 2 is the same. Rule 1 is one function for both |
| Same facts, same reader | the limit is the fact the JVM reader already writes, `type_parameters.bounds` |
| No specific solutions | no name of a project, library or framework |
| Tell the truth | (b); an answer that may be wrong is not given; the written type is marked `declared` as today |
| Trust the written type | ruled 2026-12-02; now also before the body |
| No new concept without the user | no new word, key, kind or reason |
| Optimize early | §4; the body is read a second time only where the written type is not enough (weblate 64 s of 94, Home Assistant 24 of 125) |
