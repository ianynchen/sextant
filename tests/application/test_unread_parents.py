"""A class with a parent the code gives as a value (`Base = make()`, `db.Model`) can have
methods no class we read states. A call of one is not known: it names no target, where the
class itself has no such method (D01 §3 `call_edges`)."""

from pathlib import Path

import pytest
from test_receiver_binding import _resolved

_A = (
    "class Hidden:\n    def go(self):\n        return 1\n"
    "class Seen:\n    def seen(self):\n        return 1\n"
    "class Two:\n    def go(self):\n        return 2\n"
    "def make():\n    return Hidden\n"
    "class Holder:\n    def __init__(self):\n        self.Inner = Hidden\n"
    "holder = Holder()\n"
    "Base = make()\n"
    "class User(Base):\n    def own(self):\n        return self.go()\n"
    "class Held(holder.Inner):\n    pass\n"
    "class Admin(User):\n    pass\n"
    "class Mixed(Seen, Base):\n    pass\n"
    "class Any(Base):\n    def __getattr__(self, name):\n        return name\n"
    "class Set(Base):\n    def __init__(self, go):\n        self.go = go\n"
    "class Above(Base):\n    pass\n"
    "class Low(Above):\n    def go(self):\n        return 3\n"
)
_NAMES = "User, Held, Admin, Mixed, Any, Set, Above, Two"
_NOT_KNOWN = {(None, "unresolved")}


def _edges(tmp_path: Path, body: str, name: str = "go", caller: str = "app/b#") -> set:
    """The target and the tier of each edge of the calls of `name` in `caller`."""
    workspace = _resolved(tmp_path, {"a.py": _A, "b.py": f"from app.a import {_NAMES}\n{body}"})
    sites = {
        (site["caller"], site["ordinal"])
        for site in workspace.query("call_sites")
        if caller in site["caller"] and site["name"] == name
    }
    assert sites
    return {
        (
            row["target"] and row["target"].split("(")[0].removeprefix("app/a/"),
            row["resolution"],
        )
        for row in workspace.query("call_edges")
        if (row["caller"], row["ordinal"]) in sites
    }


@pytest.mark.parametrize("owner", ["User", "Held", "Admin", "Mixed"])
def test_a_method_no_read_class_has_is_not_known(tmp_path: Path, owner: str) -> None:
    assert _edges(tmp_path, f"def f(x: {owner}):\n    x.go()\n") == _NOT_KNOWN


def test_a_call_on_the_object_itself_is_not_known(tmp_path: Path) -> None:
    assert _edges(tmp_path, "", caller="User#own") == _NOT_KNOWN


def test_an_item_read_is_not_known(tmp_path: Path) -> None:
    body = "def f(x: User):\n    x['key']\n"
    assert _edges(tmp_path, body, "__getitem__") == _NOT_KNOWN


@pytest.mark.parametrize(
    ("body", "name", "target"),
    [
        ("def f(x: Admin):\n    x.own()\n", "own", "User#own"),
        ("def f(x: Mixed):\n    x.seen()\n", "seen", "Seen#seen"),
        # The call makes an object of the class, whoever writes `__init__`.
        ("def f():\n    User()\n", "User", "User#<init>"),
        # The class answers for any name, or sets this one.
        ("def f(x: Any):\n    x.go()\n", "go", "Any#go"),
        ("def f(x: Set):\n    x.go()\n", "go", "Set#go"),
    ],
)
def test_what_a_read_class_has_stays(tmp_path: Path, body: str, name: str, target: str) -> None:
    found = _edges(tmp_path, body, name)
    assert {tier for _, tier in found} == {"resolved"}
    assert {one.rpartition("#")[2] for one, _ in found} == {target.rpartition("#")[2]}


def test_a_class_below_that_has_it_is_one_answer_of_several(tmp_path: Path) -> None:
    assert _edges(tmp_path, "def f(x: Above):\n    x.go()\n") == {("Low#go", "partial")}


def test_another_class_of_the_value_is_one_answer_of_several(tmp_path: Path) -> None:
    assert _edges(tmp_path, "def f(x: User | Two):\n    x.go()\n") == {("Two#go", "partial")}


def test_a_named_library_parent_keeps_the_target(tmp_path: Path) -> None:
    body = "from far import Far\nclass Near(Far):\n    pass\ndef f(x: Near):\n    x.go()\n"
    assert _edges(tmp_path, body) == {("app/b/Near#go", "resolved")}


def test_the_reason_names_the_parent_that_is_a_value(tmp_path: Path) -> None:
    use = "from app.a import Admin\ndef f(x: Admin):\n    x.go()\n"
    workspace = _resolved(tmp_path, {"a.py": _A, "b.py": use})
    (row,) = [
        one
        for one in workspace.query("method_resolution")
        if one["name"] == "go" and str(one["class"]).endswith("Admin#")
    ]
    assert row["reason"] == "external"
    assert row["detail"] == "the parents of app/a/Admin end at a value, not a class: app/a/User"


def test_a_parent_imported_as_a_value_is_no_class(tmp_path: Path) -> None:
    files = {
        "a.py": _A,
        "c.py": (
            "from app.a import Base, holder\n"
            "class First(Base):\n    pass\nclass Second(holder.Inner):\n    pass\n"
        ),
        "b.py": (
            "from app.c import First, Second\ndef f(x: First, y: Second):\n    x.go()\n    y.go()\n"
        ),
    }
    workspace = _resolved(tmp_path, files)
    found = [row["target"] for row in workspace.query("call_edges") if "app/b#f" in row["caller"]]
    assert found == [None, None]


def test_a_parent_written_after_a_value_stays_a_parent(tmp_path: Path) -> None:
    body = (
        "from app.a import holder, Seen\n"
        "class Late(holder.Inner, Seen):\n    def seen(self):\n        return 2\n"
        "def f(x: Seen):\n    x.seen()\n"
    )
    assert _edges(tmp_path, body, "seen") == {("Seen#seen", "narrowed")}


def test_a_super_call_past_a_value_never_names_the_writer(tmp_path: Path) -> None:
    body = (
        "from app.a import holder, Base\n"
        "class One(holder.Inner):\n    def go(self):\n        return super().go()\n"
        "class Other(Base):\n    def go(self):\n        return super().go()\n"
    )
    assert _edges(tmp_path, body, caller="app/b/") == _NOT_KNOWN
