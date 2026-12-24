# The type of an attribute in Python projects

Status: approved by the user 2026-12-23, with the mark `read`, and with this condition: "make sure we
are solving generic issues rather than specific implementation such that what we build can be easily
expanded into other libraries and frameworks as well, with little to no modification".

## 1. Why

Counted in the own code of six projects (saleor, healthchecks, bookwyrm, weblate, mealie, Home
Assistant): 685,251 calls and reads, 145,850 of them (21.3 %) with no target. About 33,000 of the
misses start at an attribute of a project class. A small program shows each cause:

| Code | Today | Cause | Misses |
|---|---|---|---|
| `hub.reg.add()`, `hub: Hub`, `self.reg = Reg(self)` in `Hub` | the read finds `Hub#reg`, the call finds nothing | the walk takes the read for a call of code outside the module | about 10,000 |
| `self.client.fetch()`, `client: Client`, `Client` of a library that is not installed | nothing; `client.fetch()` on the parameter itself is resolved | the written type of the parameter is dropped where nothing in the code calls the constructor | up to 5,600 |
| `self.prop.go()`, `prop` a `@property` | nothing, and no call of `prop` either | the read is taken for a field, and no field `prop` exists | about 1,900 |
| `self.device.turn_on()`, set by a generic parent (`class Fan(Entity[Coordinator])`) | nothing | the type variable of the parent is not filled | part of 1,300 |
| `self.deep = hub.reg`, then `self.deep.add()` | nothing | the first cause, one step later | about 1,000 |

The counts are by the text of the code, so they are approximate. They are upper limits, not
promises.

## 2. The rule

One rule for `self.x` and `hub.x`: **the type of an attribute is what its class says it is.** The
class is the first one in the lookup order that has the name. It says it, in this order:

1. by a written type;
2. by a `@property`: what its method returns, and the read is a call of that method;
3. by what the class assigns to it: every assignment counts, so two classes give two targets.

A type variable in the answer is filled from the parents of the class the attribute is read on.

This is a rule for **types only**. The value of an attribute read on an object from outside stays
`external`, as ruled: `hub.url` never shows the address of another `Hub`.

Not in this step: a parameter with no written type, names of a module (step 2), Django managers
(step 3), an empty `self.items = {}` (step 2, with the names that hold one).

## 3. One addition to the facts: `read`

`hub.reg` and `hub.reg()` give the same fact today. With the rule above, `hub.make().go()` would
take the type of `make` itself, not of what the call gives: a wrong target.

So a call site that the code writes with no parentheses is marked `read`, as `await` marks a call
site `awaited`. The fact schema number goes up by one, and each project is read again once.
The same mark ends the case where a call with no arguments names a method that does not exist.

Looked up: a mark on a call site for how Python writes it → "`await` on a value: ... (call site
`awaited`, U8)". An attribute read through an object → "Field read on an object from outside |
`external`; never another object's value" (kept, for values). JVM role: `getfield` against
`invokevirtual`, which a class file tells apart.

## 3a. Generic, not one library

- No name of a library or a framework in the scanner or the resolver for this rule. What differs
  between libraries comes from their source and their type files.
- A property is a function given to a class that has `__get__` (Python's descriptor protocol). So
  `functools.cached_property`, `propcache` and a project's own descriptor follow the same rule.
- Each rule is tested on plain classes, and then on a second library that no test was written for.

## 4. Approaches

1. **The resolver answers the type, with the mark `read` (recommended).** It has every class of the
   program, so the class may be in another file. It uses the readers of written types that exist.
2. The scanner writes the type of each attribute as a fact. It reads one file at a time, so it
   needs a second pass over the files of the parents, and one more fact to keep right.
3. No mark, and guess from the name whether it is a read. It gives wrong targets.

## 5. Checks

- Test first, on a small program: each row of §1 and `hub.make().go()`; two assignments of two
  classes; a subclass that writes the attribute again; a property that a subclass overrides.
- The six projects counted again: no endpoint lost, 60 new targets compared with the code.
- Time and memory on Home Assistant against the branch before this one.
- Expected: at most 21,000 misses fewer, 78.7 % resolved to about 82 %. Less than a third of that:
  stop and tell the user.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role"; "Fields, builders, callables,
inheritance").

| Rule | How the design follows it |
|---|---|
| Resolve, do not list as unknown | each cause of §1 gets a target |
| Tell the truth | types only; `read` keeps a call apart from a read |
| Trust the written type | a type from a library that is not installed is still the type |
| Generalize before special-casing | one rule for each attribute, on `self` or on another object |
| No new concept without the user | `read` approved 2026-12-23 |
| Measured first | §1 |
| Optimize early | one lookup per class and name, kept for the run; measured on Home Assistant |
