"""The value index (`resolve/base/value_index.py`) and the records it holds
(`resolve/base/index_records.py`)."""

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import patch

import pytest
from test_receiver_binding import _A, _SESSION, _resolved

from sextant.application.resolve.base import index_records
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.passes import receiver_binding
from sextant.application.resolve.values import value_index

_RECORDS = {
    one
    for one in vars(index_records).values()
    if dataclasses.is_dataclass(one) and one.__module__ == index_records.__name__
}
# A module with an entry in every mapping of the records: calls on a value, on a parameter and
# through a class, a capture, a value returned, a field written by a setter, from a constant,
# under a test and from a call's result, a written type, a default and an `async def`.
_FILES = {
    "a.py": _A,
    "b.py": "import os\n"
    "from app.a import Session\n"
    "KEY = 'k'\n"
    "MADE = Session()\n"
    "class Holder:\n"
    "    kept: Session\n"
    "    def __init__(self, given: Session, name: str = 'n'):\n"
    "        self.kept = given\n"
    "        self.made = Session()\n"
    "        if name:\n"
    "            self.named = name\n"
    "    def set(self, value):\n"
    "        self.kept = value\n"
    "        return value\n"
    "async def waited() -> Session:\n"
    "    return Session()\n"
    "def make():\n"
    "    return Session()\n"
    "def f(p):\n"
    "    h = make()\n"
    "    h.get('/e')\n"
    "    p.get('/p')\n"
    "    Session.get(h, '/c')\n"
    "    Holder(h).set(h)\n"
    "    def inner(q):\n"
    "        return h\n"
    "    return inner\n",
}


def _index(tmp_path: Path):
    return value_index(Resolve(_resolved(tmp_path, _FILES)))


def _records_of(index) -> list[object]:
    held = (
        index.call_edges,
        *(getattr(index.code, field.name) for field in dataclasses.fields(index.code)),
    )
    return [one for one in held if type(one) in _RECORDS]


def test_the_index_has_no_other_field(tmp_path: Path):
    """The index holds its `code`, the round's `call_edges` and the tables its readers built
    (`fold`). Every other name it has is a record of its `code`, by the same name: a table of
    the walk is a fold, in the module that reads it, and never a field here."""
    index = _index(tmp_path)
    names = {
        name
        for name in dir(index)
        if not name.startswith("__") and not callable(getattr(type(index), name, None))
    }

    assert {
        name for name in names if getattr(index, name) is not getattr(index.code, name, None)
    } == {
        "code",
        "call_edges",
        "_folds",
    }


def test_no_record_can_be_changed(tmp_path: Path):
    """A record is shared by every reader and by the index of each binding round, so a change
    through one would be a change for all: no field can be assigned, and none holds a list or a
    set, itself or under a key."""
    records = _records_of(_index(tmp_path))

    assert {type(record) for record in records} == _RECORDS
    for record in records:
        for field in dataclasses.fields(record):
            value = getattr(record, field.name)
            where = f"{type(record).__name__}.{field.name}"
            assert isinstance(value, tuple | frozenset | Mapping | str | int | bool), where
            if isinstance(value, Mapping):
                changeable = [one for one in value.values() if isinstance(one, list | set)]
                assert changeable == [], where
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(record, field.name, value)


def test_every_binding_round_holds_the_one_code(tmp_path: Path):
    """A round changes the call edges alone: what was read from the facts is the same object
    in the index of every round, so a table built from it is built once."""
    run = Resolve(_resolved(tmp_path, _FILES))
    walk, indexes = receiver_binding._walk, []

    def recorded(index, *args):
        indexes.append(index)
        return walk(index, *args)

    with patch.object(receiver_binding, "_walk", recorded):
        receiver_binding.bind_until_settled(run)

    assert len(indexes) > 1
    assert len({id(index.code) for index in indexes}) == 1
    assert len({id(index.call_edges) for index in indexes}) == len(indexes)


def test_the_bound_owners_are_those_of_the_index_s_start(tmp_path: Path):
    """`h` is what `make` returns: the binding gives `h.get` its owner. The binding written
    anew, an index built before holds the owners it was built with, beside the edges it was
    built with, and only an index built after holds what is there then."""
    run = Resolve(_resolved(tmp_path, _FILES))
    before = value_index(run)
    owners = dict(before.calls.bound_owners)

    run.workspace.derive("bound_receivers_reset")
    run.bindings_changed()

    assert set(owners.values()) == {_SESSION}
    assert before.calls.bound_owners == owners
    assert value_index(run).calls.bound_owners == {}
