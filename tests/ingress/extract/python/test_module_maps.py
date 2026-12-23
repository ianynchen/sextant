"""A module-level dict keeps its entries (design 2026-12-21-python-celery §6 D7): the argument
kind `map`, and an entry stored later as a write of the name's own dict with it."""

import pytest
from test_calls import _facts, _scan

from sextant.domain.factfile import read_fact_tree
from sextant.domain.facts import CallArgument, CallSiteFact, FieldWriteFact


def _plain(value: CallArgument | None):
    """`value` as Python data: a map as a dict, `**` for the name's own entries."""
    if value is None:
        return None
    if value.kind == "map":
        return {e.keyword: _plain(e) for e in value.elements or []}
    if value.kind == "array":
        return [_plain(e) for e in value.elements or []]
    return value.value if value.value is not None else (value.symbol or value.kind)


def _written(tmp_path, body: str) -> list[tuple[object, bool]]:
    """Each value the body writes to `S`, with whether it runs under a test."""
    tree = _scan(tmp_path, {"m.py": body})
    return [
        (_plain(w.value), bool(w.guards))
        for w in _facts(tree, FieldWriteFact)
        if w.field.endswith("#S.")
    ]


def _stores(tmp_path) -> int:
    calls = _facts(read_fact_tree(tmp_path / "facts"), CallSiteFact)
    return sum(c.target.name == "__setitem__" for c in calls)


def test_a_module_level_dict_keeps_its_entries(tmp_path):
    body = 'S = {"a": {"b": 1, "c": [2]}, "d": "x"}\n'
    assert _written(tmp_path, body) == [({"a": {"b": 1, "c": [2]}, "d": "x"}, False)]


def test_an_entry_made_by_a_call_names_the_call(tmp_path):
    tree = _scan(tmp_path, {"m.py": 'def f(x): pass\nS = {"a": f(1)}\n'})
    (written,) = [w for w in _facts(tree, FieldWriteFact) if w.field.endswith("#S.")]
    (call,) = [c for c in _facts(tree, CallSiteFact) if c.target.name == "f"]
    assert written.value.elements[0].source == call.result


def test_the_last_of_two_equal_keys_is_kept(tmp_path):
    assert _written(tmp_path, 'S = {"a": 1, "a": 2}\n') == [({"a": 2}, False)]


@pytest.mark.parametrize(
    "body", ['B = {}\nS = {**B, "a": 1}\n', 'K = "k"\nS = {K: 1}\n', "S = {1: 2}\n"]
)
def test_a_dict_with_a_key_not_written_as_text_is_not_read(tmp_path, body):
    assert _written(tmp_path, body) == [("unresolved", False)]


@pytest.mark.parametrize(
    "body", ['def f():\n    global S\n    S = {"a": 1}\n', 'class S: pass\nprint({"a": 1})\n']
)
def test_a_dict_no_module_body_writes_to_a_name_is_as_before(tmp_path, body):
    assert all(value == "unresolved" for value, _ in _written(tmp_path, body))


def test_a_new_entry_stored_later_is_a_write_of_the_dict_with_it(tmp_path):
    body = 'S = {"a": 1}\nS["b"] = {"c": 2}\nS["b"]["d"] = 3\n'
    own = {"**": "m#S."}
    assert _written(tmp_path, body) == [
        ({"a": 1}, False),
        ({**own, "b": {"c": 2}}, False),
        ({**own, "b": {"d": 3}}, False),
    ]
    assert _stores(tmp_path) == 0


def test_an_entry_stored_under_a_test_keeps_the_test(tmp_path):
    body = 'import os\nS = {}\nif os.environ.get("X"):\n    S["b"] = 2\n'
    assert _written(tmp_path, body) == [({}, False), ({"**": "m#S.", "b": 2}, True)]


@pytest.mark.parametrize(
    "store",
    [
        'S["a"] = 2',  # an entry already held: the facts give two writes no order
        'if X:\n    S["a"] = {}',
        'S["a"]["b"] = 2',  # `a` holds no dict
        "S[X] = 2",
        'for x in X:\n    S["c"] = x',
    ],
)
def test_a_store_the_facts_cannot_place_stays_a_call(tmp_path, store):
    assert _written(tmp_path, f'X = "x"\nS = {{"a": 1}}\n{store}\n') == [({"a": 1}, False)]
    assert _stores(tmp_path) == 1


def test_a_local_name_two_arms_write_as_dicts_keeps_its_type(tmp_path):
    """The entries are read for a module-level name alone: two dicts with other entries are
    one type to a function's body."""
    body = 'def f(a):\n    if a:\n        x = {"k": 1}\n    else:\n        x = {"j": 2}\n    x.items()\n'
    tree = _scan(tmp_path, {"m.py": body})
    (call,) = [c for c in _facts(tree, CallSiteFact) if c.target.name == "items"]
    assert call.target.owner == "builtins/dict#"
