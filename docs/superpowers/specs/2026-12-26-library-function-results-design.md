# The result of a library function

Status: for approval. Direction agreed by the user 2026-12-26 ("generic solutions").

## Problem

```python
def get_log():
    return logging.getLogger("a")

get_log().info("x")          # today: "comes from code outside the scanned module"
```

The scanner types the result where the call and its use are in one body. The type is lost when the
value crosses a function, an attribute (`self.log = logging.getLogger(...)`) or an import
(`from app.x import LOG`). The resolver then asks the library's `type_header` what the function
gives. A class's header lists its methods with their returns. A module's header lists nothing.

## Why (measured, projects not used for tuning)

Attribute calls missed whose last unknown is a library function's result, and that Pyright finds:
redash 2.7 %, ctfd 1.9 %, dispatch 0.4 %, tecken 3.0 %, socorro 5.8 %. These are upper bounds: a
call can have a second cause behind the first. The ctfd figure includes project functions that
return a list.

## Principles check

- `docs/value-reading-scenarios.md`: Looked up: the owner of a call on what a library method gives
  → the return the library's type header writes is the result's type (ruled 2026-12-02).
- The Java construct with the same role: a static method of a library class. Its class file
  states the return type as it does for an instance method.
- No new fact key, kind or catalog word. No library is named in code.

## Approaches

1. **List a module's functions in its header (chosen).** `type_header.methods` exists, a module is
   a type (ruling R4), and the resolver already looks a function up by owner and name.
2. Write the type on each call site. Repeats one type at every call, and needs a new key.
3. Read every library function's body in the resolver. Reads far more code, and gives nothing more
   where the type is written.

## Design

- **What is written:** a module's header lists the functions that the scanned module's facts call,
  or that a listed library body calls. Not every function of the library.
- **What a function gives:** its written return. Where none is written, the class its body builds,
  by the rule the scanner already has (`library_calls.py::_built_class`). Else nothing.
- **Decorated functions** (`@contextmanager`): by the rule for a decorated library method.
- **Overloads:** by `Overloads`, as for methods.
- **Resolver:** no change is expected. One that proves necessary goes where a class's method is
  read (`written_results.py`), with no branch for modules.
- **`FACT_SCHEMA_VERSION`** goes up by one: an older fact set has no such list.

## What will not change

Parameters with no written type, objects held in lists and dicts, members made at run time, and
functions that give `Any`.

## Acceptance

- A test for each shape with invented names: returned, kept in an attribute, imported, passed,
  `with` on a library manager function, an overloaded function, a function that gives `Any`.
- More calls found in at least two of redash, ctfd, dispatch, tecken and socorro, and fewer in none.
- Every new target that differs from Pyright's is read in the source. No new wrong target.
- Java and Kotlin results stay the same.
- Memory and time on Home Assistant grow by no more than 2 %.

## Found while building

- **The member rule.** With the results known, more calls had an owner, and the old rule let a
  library class have any name, so the first build gave wrong names. A library class's members are
  now read: its functions, the names its class body writes, and the names its functions set on the
  object. They are ordinary field `symbol` facts: no new key, kind or word. A target is one of
  them, or there is none (`docs/value-reading-scenarios.md`, "A call or an attribute read of a
  name that its library type does not have").
- **`FACT_SCHEMA_VERSION`** stays 33: that version is not published yet.
- **A descriptor read on a class** gives what its `__get__` states for no object, also where a
  library function gives the class.

## Result (attribute calls that Pyright names, and Sextant too)

| Project, not used to build it | Before | After |
|---|---|---|
| redash | 2,314 of 3,366 | 2,426 |
| ctfd | 2,060 of 2,383 | 2,133 |
| dispatch | 7,755 of 8,270 | 7,763 |
| tecken | 994 of 1,094 | 1,033 |
| socorro | 1,892 of 2,423 | 2,069 |

The number of calls where the two name different classes is the same in each project.

On Home Assistant (compared with the state before the six keys went (five in the end: `narrowed_exact` is back)): 2,822 calls and reads found,
237 lost; 0.3 % more instructions; peak memory 13.66 to 14.07 GB, 3.1 % more, over the 2 % target.

## Known limits

- A value given through the setter of a property is not followed to what the setter stores.
- An attribute that other code sets on a library's object (`conn.cert_file = path`) is no member of
  its class, so a read of it has no target.
