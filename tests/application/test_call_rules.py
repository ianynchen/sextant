"""`CallRules`: one question per field, answered from the module fact's lookup rule."""

import dataclasses

from indexes import index_of

from sextant.application.resolve.base.call_rules import JVM, PYTHON, CallRules, rules_of


def test_the_rules_of_each_lookup() -> None:
    fields = [one.name for one in dataclasses.fields(CallRules)]
    assert fields
    assert rules_of("jvm") is JVM
    assert rules_of("c3") is PYTHON
    # A JVM module answers every question with False, a Python module with True.
    assert [getattr(JVM, name) for name in fields] == [False] * len(fields)
    assert [getattr(PYTHON, name) for name in fields] == [True] * len(fields)


def test_a_new_language_is_one_constant() -> None:
    """A third `CallRules` with `arguments_by_name` alone binds a keyword argument by name, and
    each other question answers as the JVM's does."""
    named = CallRules(
        **{**{one.name: False for one in dataclasses.fields(CallRules)}, "arguments_by_name": True}
    )
    # `f(x, c=y)`: the positional argument first, as the facts write it (R27).
    site = {"name": "f", "arguments": [{"keyword": None}, {"keyword": "c"}]}
    index = index_of(
        sites={("a", 0): site},
        call_parameters={"f": [("a", "positional"), ("b", "positional"), ("c", "positional")]},
    )
    code = dataclasses.replace(index.code, rules=named)

    assert code.argument_slots("a", 0, "f") == (0, -1, 1)
    assert index.code.argument_slots("a", 0, "f") == (0, 1)
    assert {
        one.name
        for one in dataclasses.fields(CallRules)
        if getattr(named, one.name) != getattr(JVM, one.name)
    } == {"arguments_by_name"}
