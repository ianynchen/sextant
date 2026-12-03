"""`setattr`'s effect on a function handed at its first argument, measured (the
`hand_off_effects` entry for `builtins.setattr` arg0, `value-models/python-builtins.yml`).

Run as `fixtures/orders-pubsub/.venv/bin/python -I scripts/probes/python_builtins_setattr_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
"""

import sys

print("python", sys.version.split()[0])


def rule(text: str) -> None:
    print("RULE:", text)


calls: list[tuple] = []


def f(x):
    calls.append((x,))
    return ("f", x)


before = f.__code__
result = setattr(f, "_hass_callback", True)
assert calls == [], calls
rule("setattr(f, name, v) does not call f")
assert result is None
rule("setattr(f, name, v) returns None")
assert f.__code__ is before and f(2) == ("f", 2) and calls == [(2,)]
rule("after setattr(f, name, v), f is the same function: same code, same result, still callable")
assert f._hass_callback is True
rule("setattr(f, name, v) sets the attribute on f itself (f._hass_callback is True)")


def registry_holder():
    pass


kept = []


def g(x):
    kept.append(x)


setattr(registry_holder, "cb", g)  # noqa: B010 - the call measured
assert registry_holder.cb is g and kept == []
registry_holder.cb(3)
assert kept == [3]
rule(
    "setattr(obj, name, fn) at arg2 stores fn on obj, and a later obj.name(...) runs fn: arg2 is kept"
)
print("OK")
