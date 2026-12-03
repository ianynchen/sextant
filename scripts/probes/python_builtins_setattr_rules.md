# Python `setattr` rules

Measured by `python_builtins_setattr_rules.py`, run as
`fixtures/orders-pubsub/.venv/bin/python -I scripts/probes/python_builtins_setattr_rules.py`.
Every rule below is an `assert` in the script. It backs the `hand_off_effects` entry for
`builtins.setattr` at `arg0` in `src/sextant/catalogs/value-models/python-builtins.yml`, and
the absence of one at `arg2`.

**Version scope.** CPython 3.13.14, the fixture's interpreter. The running process prints the
version on its first line. Every verdict holds for this version.

## Output of the run

```
python 3.13.14
RULE: setattr(f, name, v) does not call f
RULE: setattr(f, name, v) returns None
RULE: after setattr(f, name, v), f is the same function: same code, same result, still callable
RULE: setattr(f, name, v) sets the attribute on f itself (f._hass_callback is True)
RULE: setattr(obj, name, fn) at arg2 stores fn on obj, and a later obj.name(...) runs fn: arg2 is kept
OK
```

## Observations

Verbatim from `python_builtins_setattr_rules.py`'s own run above. The column header is the
version the interpreter under test reported on its first output line (`python 3.13.14`),
not the version the fixture's lock names.

| Rule | 3.13.14 |
|---|---|
| `setattr(f, name, v)` does not call `f` | holds |
| `setattr(f, name, v)` returns `None` | holds |
| after `setattr(f, name, v)`, `f` is the same function: same code, same result, still callable | holds |
| `setattr(f, name, v)` sets the attribute on `f` itself | holds |
| `setattr(obj, name, fn)` at arg2 stores `fn` on `obj`, and a later `obj.name(...)` runs `fn`: arg2 is kept | holds |
