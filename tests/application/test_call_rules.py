"""`CallRules`: one question per field, answered from the module fact's lookup rule."""

import dataclasses

from sextant.application.resolve.base.call_rules import JVM, PYTHON, CallRules, rules_of


def test_the_rules_of_each_lookup() -> None:
    fields = [one.name for one in dataclasses.fields(CallRules)]
    assert fields
    assert rules_of("jvm") is JVM
    assert rules_of("c3") is PYTHON
    # A JVM module answers every question with False, a Python module with True.
    assert [getattr(JVM, name) for name in fields] == [False] * len(fields)
    assert [getattr(PYTHON, name) for name in fields] == [True] * len(fields)
