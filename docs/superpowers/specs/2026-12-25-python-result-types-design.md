# The type of a result in Python projects

Status: draft, waits for the user's approval. The order (written types first, then function bodies) was
approved on 2026-12-25. Builds on `2026-12-23-python-attribute-types-design.md`.

## 1. Why

In the own code of six projects, about 57,500 of the 133,800 missed calls and attribute reads start at the
result of another call or read. The result has a target, but no known type. Example:

```python
xs: list[One | Two]
xs[0].go()          # `xs[0]` is found; its type is not, so `go` has no target
```

**These numbers replace the first ones (71,600 of 155,800).** Our Home Assistant copy had 104 of its
libraries installed. With 1,497 installed (138 have no ready-made package for this computer), Home Assistant
goes from 79.60 % to 83.44 % with no change to Sextant, and the six projects from 80.3 % to 83.1 %:

| Home Assistant, misses by first cause | 104 libraries | 1,497 libraries |
|---|---|---|
| Result of a call or read | 50,633 | 36,540 |
| A name or field | 25,462 | 18,207 |
| Another value | 20,862 | 20,707 |
| A parameter | 20,404 | 19,920 |
| All | 117,361 | 95,374 |
| Of these, the library is not on the disk | 23,495 | 1,852 |

Before the install, about 19,000 answers used the name on the import line (`aiounifi/Controller`), and
now use the place where the class is defined (`aiounifi/controller/Controller`).

Not all misses can be answered: about 8,600 have the written type `Any`, or a plain `dict` or `list` with no
item type (measured before the install). The code names no class there.

## 2. What fails, each shown by a small program

107 small programs with plain classes were run, and the answer compared with the real run. No
closed answer missed the real target. Most shapes already work: `dict[str, One]` items, `get`, `values`,
loops, `sorted`, tuples, `cast(One, x)`, a function with no written return that gives one object. These
fail:

| # | Python feature | Example that fails | Misses it can explain, at most |
|---|---|---|---|
| 1 | A second name for a library class, and a type file beside the project's own source | `Store = dict`; `store.pyi` beside `store.py` | about 4,000 |
| 2 | A container whose item is one of several classes; an item chosen by a test | `list[One \| Two]`; `x = d["a"] if b else None`; `d.get("b") or One()` | about 6,400 |
| 3 | A method written as several overloads, chosen by the type of an argument | `session.query(One).first()`; `app[KEY]` with `KEY: Key[One]`; `d.get("a", [])` | about 2,000 |
| 4 | An item of a `TypedDict` | `data["one"].go()` | about 1,800 |
| 5 | A helper that gives back a type it is given | `cast(list[One], x)[0]`; `cast("One", x)`; `next(x for x in xs)`; `sorted(xs, key=lambda x: ...)`; `getattr(hub, "one")` | about 2,000 |
| 6 | The function that a library function gives back | `@dataclass(frozen=True)` calls the result of `dataclass(...)` | about 3,500 |
| 7 | A function with no written return type, where the simple case does not apply | `def make(): return [One()]`, then `make()[0].go()` | about 3,000 |

Each number counts the misses in the matching group. It is an upper limit and not a forecast: a call can
have a second cause behind the first. The sum is about 22,700, or 3 points: at most 83.1 % to 86 %. The
numbers of the rows were counted before the install; the most frequent sources of rows 1, 2, 4 and 6 have the
same or slightly higher counts after it. They are counted again at the start of each task.

Two more rows, found on 2026-12-25 while testing library versions:

| # | Python feature | Example that fails | Misses it can explain |
|---|---|---|---|
| 8 | A `__get__` that gives one class for `Model.x` and another for `model.x` | small program `get-other-class-for-instance` | not counted |
| 9 | A result type that a library's type file writes (`-> type[Self]`), where the function body makes the class at run time | `OrderManager = Manager.from_queryset(Rows)`, then `Order.objects.filter().exclude()` | about 1,900 in saleor with `django-stubs` 6.1.3, none with its present 5.2.2; the exact rule is not found yet |

**Wrong answers, to fix first (row 0).** In Home Assistant, up to 828 calls of about 480,500 with an answer
name at least one member that its class does not have; for up to 266 of them it is the only answer. Example:
`pizone/controller/Controller#__getitem__` for a value of another integration. The count includes some
functions that the check cannot see (a lambda), so the real number is lower. The cause is not found yet.

## 3. The rules

1. **One type reader.** Rules 1 to 5 make the present reader of written types complete. They add no
   second reader. An item type is read as any other written type is: a union gives each class.
2. **The project's own type file is read as a library's is.** The source says what exists; the type file
   adds the types.
   Looked up: types that a file beside the source states → "The owner of a call on what a library that
   writes no types gives": the library's type files state it (approved 2026-12-23).
3. **An overload is chosen by the written types of the arguments.** Where two overloads fit and give
   different types, there is no answer, as today. A default handed in adds its own type:
   `d.get("a", [])` on `dict[str, list[One]]` is a `list[One]`.
   Looked up: an overload → "Overloads that return different types give none" (kept). Java role: the
   compiler selects the overload by the argument types, and the class file holds the selected one.
4. **An item of a `TypedDict` with a written text key is that key's written type.** A key that is not
   written text gives no answer.
   Looked up: a lookup by key → "A map or dict as a value source, a lookup by key": RULED 2026-11-23,
   not supported. That ruling is for **values** and stays. This rule reads the written **type** only.
   Java role: a record component, `data.one()`.
5. **A function body is read only where no type is written, and only when every `return` is known.** One
   unknown `return` leaves the result unknown.
   Looked up: "A value comes through a helper, a return" → "Helpers"; "The owner of a call on ... what a
   method with a written return gives": the written type wins.

No rule names a library. `cast`, `next` and `sorted` are Python's own; their types come from Python's own
type files wherever those say enough.

**No new fact key, catalog word or reason.** If a task shows that one is needed, the work stops and the
user decides.

## 4. Not in this step

- An empty container that is filled later (`xs = []`, then `xs.append(One())`): it belongs to the step on
  names. The list has no written type, so each place that adds to it must be read.
- Django's names made at run time (`order.lines`, `apps.get_model`): the Django step, as data.
- A value that an `isinstance` test narrows before it is stored: a separate question to the user.
- **Older `django-stubs`.** Up to 6.1.2 the value type of a model field is in a private marker
  (`_pyi_private_get_type`) that only a mypy plugin understands. With the version the project asks for,
  healthchecks goes from 86.93 % to 85.19 %, bookwyrm from 69.87 % to 69.21 % and weblate from 75.25 % to
  75.09 %. How to read such types is a decision for the user, in the Django step.

## 5. Approaches

1. **Complete the present type reader, cause by cause (recommended).** Each cause has a failing program
   and its own count. It keeps one set of rules for libraries and own code.
2. Run a type checker (mypy, pyright) and read its types. It could answer more cases at once, but it is a
   second source of truth that can disagree with ours, it adds a large dependency and much time, and it
   does not keep the path that Sextant shows with each answer.
3. Start with function bodies (rule 5). More risk of a wrong class, for about 3,000 misses.

## 6. Order and checks

One task for each row of §2, in the order 0, 1, 2, 4, 3, 9, 8, 5, 6, 7. Row 0 is first because a wrong
answer is worse than no answer. Rows 1, 2 and 4 come next because they are large or simple. Row 7 is last because it has the most risk. Row 6 starts with a check: which body the
library really calls, and whether naming it helps a reader. If it does not, the task stops and the user
is asked.

After each task:

- the failing programs pass, and the programs that must stay without an answer stay so;
- the six projects are counted again: gained, lost, and possibly wrong beside each other;
- 40 new targets are compared with the source. One wrong target stops the task until its cause is fixed;
- the calls that name a member their class does not have are counted; the number must not go up;
- no endpoint is lost; time and memory on Home Assistant stay within 10 % of the attribute step, measured
  with all libraries installed (1,128 s and a peak of 12.8 GB, while other scans ran beside it; to be
  measured again alone).

At the end: the same rules on a library that no test was written for, the 20 pinned projects, Python 3.12
and an independent review.

**Stop rule:** if rows 1 and 2 together gain less than 3,000, stop and tell the user before row 4.

## Principles check

Reference: `docs/value-reading-scenarios.md`.

| Rule | How the design follows it |
|---|---|
| Correct before count | an open choice gives no answer; 40 targets checked for each task |
| Trust the written type | rules 1 to 4 read what is written; rule 5 only where nothing is |
| Generalize before special-casing | each row is a Python feature, shown on plain classes |
| No new concept without the user | none planned; a need for one stops the work |
| Resolve, do not list as unknown | each row of §2 gets a target; what has no class is counted, not hidden |
| Measured first | §1 and §2; upper limits are named as such |
| Single responsibility | one type reader; a type file is read by the reader of type files |
| Optimize early | answers kept per written type, as today; measured on Home Assistant for each task |
