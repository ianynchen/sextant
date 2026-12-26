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
