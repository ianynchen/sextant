"""A target on a library class names a member the class has, or there is none: its functions,
the names its body writes, and what its methods set on the object (D00 §5 `type_header`). The
role of the members a Java class file states."""

from pathlib import Path

import pytest
from test_receiver_binding import _resolved

_SHELF = (
    "import shelf.part\n"
    "class Base:\n    def __init__(self):\n        self.held, self.other = 1, 2\n"
    "class Box(Base):\n"
    "    size = 1\n"
    "    class Lid:\n        pass\n"
    "    def __init__(me, wide):\n"
    "        super().__init__()\n"
    "        me.wide = wide\n"
    "        setattr(me, 'named', wide)\n"
    "        def later():\n            me.late = 1\n"
    "    @property\n    def tall(self):\n        return self._tall\n"
    "class Loose:\n"
    "    def __init__(self, **given):\n"
    "        for name, value in given.items():\n            setattr(self, name, value)\n"
    "class Bag:\n    def __init__(self, **given):\n        self.__dict__.update(given)\n"
    "class Any1:\n    def __getattr__(self, name):\n        return 1\n"
    "class Past(shelf.part.Gone):\n    pass\n"
)


def _targets(tmp_path: Path, kind: str, name: str) -> set[str]:
    use = f"import shelf\ndef f(x: shelf.{kind}):\n    return x.{name}\n"
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": _SHELF, "b.py": use})
    return {
        str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if "app/b#f" in str(row["caller"]) and row["target"] is not None
    }


@pytest.mark.parametrize(
    ("kind", "name", "named"),
    [
        # A name the class body writes, a property, and what a method sets on its object.
        ("Box", "size", True),
        ("Box", "Lid", True),
        ("Box", "tall", True),
        ("Box", "wide", True),
        ("Box", "named", True),
        ("Box", "late", True),
        # What a parent sets.
        ("Box", "held", True),
        ("Box", "other", True),
        # No class of the order has it.
        ("Box", "weight", False),
        # Names worked out when the program runs, and a class that answers for any name.
        ("Loose", "weight", True),
        ("Bag", "weight", True),
        ("Any1", "weight", True),
        # A parent that was not read may have it.
        ("Past", "weight", True),
    ],
)
def test_a_read_of_a_library_object_names_a_member_it_has(
    tmp_path: Path, kind: str, name: str, named: bool
):
    assert _targets(tmp_path, kind, name) == ({f"shelf/{kind}#{name}"} if named else set())


def test_only_a_name_worked_out_when_it_runs_leaves_the_members_open(tmp_path: Path):
    # Reading what an object holds sets nothing on it.
    shelf = (
        "class Box:\n    def has(self, name):\n"
        "        return name in self.__dict__ or vars(self).get(name) or self.__dict__[name]\n"
    )
    use = "import shelf\ndef f(x: shelf.Box):\n    return x.weight\n"
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    assert [
        row["target"] for row in workspace.query("call_edges") if "app/b#f" in str(row["caller"])
    ] == [None]


def test_the_first_get_of_the_lookup_order_reads_an_attribute(tmp_path: Path):
    # `Wide.__get__` is two parents up, and still before `Late`'s in the lookup order.
    shelf = (
        "class Early:\n    def go(self): ...\n"
        "class Other:\n    def go(self): ...\n"
        "class Wide:\n    def __get__(self, instance: object, owner) -> Early: ...\n"
        "class Middle(Wide): ...\n"
        "class Late:\n    def __get__(self, instance: object, owner) -> Other: ...\n"
        "class Link(Middle, Late): ...\n"
        "def link() -> Link: ...\n"
    )
    use = "import shelf\nclass Row:\n    a = shelf.link()\n\ndef f(x: Row):\n    return x.a.go()\n"
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    targets = {
        str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if "app/b#f" in str(row["caller"])
    }
    assert "shelf/Early#go" in targets
    assert "shelf/Other#go" not in targets


def test_a_library_parent_may_add_names_to_a_class_of_the_module(tmp_path: Path):
    # `link("Page", back="book")` makes the library write `book` on `Page` when the program runs.
    shelf = "class Base: ...\ndef link(name, back): ...\n"
    use = (
        "import shelf\n"
        "class Book(shelf.Base):\n    pages = shelf.link('Page', back='book')\n\n"
        "class Page(shelf.Base):\n    number = 1\n\n"
        "def f(x: Page):\n    return x.book\n"
    )
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    assert [
        str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if "app/b#f" in str(row["caller"])
    ] == ["app/b/Page#book"]


def test_a_class_body_descriptor_reads_an_attribute_another_write_sets_too(tmp_path: Path):
    # The class body's `Link` is found on the class, so its `__get__` runs; the object `set_it`
    # writes is read as itself.
    shelf = (
        "from typing import Any\n"
        "class Link:\n"
        "    def __get__(self, instance: object, owner) -> Any: ...\n"
        "    def __set__(self, instance, value): ...\n"
        "    def go(self): ...\n"
        "def link() -> Link: ...\n"
    )
    use = (
        "import shelf\n"
        "class Thing:\n    def go(self): ...\n\n"
        "class Row:\n    a = shelf.link()\n\n"
        "def set_it(row: Row):\n    row.a = Thing()\n\n"
        "def f(x: Row):\n    return x.a.go()\n"
    )
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    targets = {
        str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if "app/b#f" in str(row["caller"])
    }
    assert "app/b/Thing#go" in targets
    assert "shelf/Link#go" not in targets


def test_a_library_subclass_reads_the_property_of_its_library_parent(tmp_path: Path):
    shelf = (
        "from typing import Any\n"
        "class held:\n"
        "    def __init__(self, function): ...\n"
        "    def __get__(self, instance: object, owner) -> Any: ...\n"
        "class Item:\n    def go(self): ...\n"
        "class Rows:\n    @held\n    def first(self) -> Item: ...\n"
        "class Top: ...\nclass Beside(Top): ...\nclass Late(Beside, Rows): ...\n"
        "def late() -> Late: ...\n"
    )
    use = "import shelf\n\nlate = shelf.late()\n\ndef f(x):\n    return x.first.go()\n\ndef g(x: shelf.Rows):\n    return f(x)\n"
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    targets = {
        str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if "app/b#f" in str(row["caller"])
    }
    assert "shelf/Item#go" in targets


@pytest.mark.parametrize(
    ("read", "target"),
    [
        # A name worked out when the program runs: it may be `weight`.
        ("x.weight", "shelf/Loose#weight"),
        # The project's class below has the name, so it is that class's.
        ("x.nick", None),
        # So does a class of the library's own.
        ("x.colour", None),
        # What is set may be a function too.
        ("x.weigh()", "shelf/Loose#weigh"),
    ],
)
def test_a_name_a_class_below_has_is_not_the_library_parents(
    tmp_path: Path, read: str, target: str | None
):
    shelf = (
        "class Loose:\n"
        "    def __init__(self, **given):\n"
        "        for name in given:\n            setattr(self, name, given[name])\n"
        "class Painted(Loose):\n    colour = 'red'\n"
    )
    use = (
        "import shelf\n"
        "class Mine(shelf.Painted):\n    nick = 1\n\n"
        f"def f(x: shelf.Loose):\n    return {read}\n"
    )
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    assert [
        row["target"] and str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if "app/b#f" in str(row["caller"])
    ] == [target]


def test_a_class_a_library_function_gives_reads_a_descriptor_as_a_class_does(tmp_path: Path):
    shelf = (
        "from typing import Generic, TypeVar, overload, Any\n"
        "T = TypeVar('T')\n"
        "class Named:\n    def go(self): ...\n"
        "class Held(Generic[T]):\n"
        "    @overload\n    def __get__(self, instance: None, owner: Any) -> Named: ...\n"
        "    @overload\n    def __get__(self, instance: object, owner: Any) -> T: ...\n"
        "def other(kind: type[T]) -> type[T]: ...\n"
        "def made(kind: type[T]) -> T: ...\n"
    )
    use = (
        "import shelf\n"
        "class Thing:\n    def go(self): ...\n\n"
        "class Row:\n    a: shelf.Held[Thing]\n\n"
        "def f():\n    return shelf.other(Row).a.go()\n\n"
        "def g():\n    return shelf.made(Row).a.go()\n"
    )
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    targets = {
        (str(row["caller"]).partition("app/b#")[2][:1], str(row["target"]).split("(")[0])
        for row in workspace.query("call_edges")
        if "#go" in str(row["target"])
    }
    assert targets == {("f", "shelf/Named#go"), ("g", "app/b/Thing#go")}


def test_a_class_that_has_the_name_stands_before_one_that_may_have_it(tmp_path: Path):
    shelf = (
        "class Loose:\n"
        "    def __init__(self, **given):\n"
        "        for name in given:\n            setattr(self, name, given[name])\n"
        "class Plain:\n    def go(self): ...\n"
    )
    use = (
        "import shelf\n"
        "def f(x: shelf.Loose | shelf.Plain):\n    return x.go()\n\n"
        "def g(x: shelf.Loose):\n    return x.go()\n"
    )
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    targets = {
        (str(row["caller"]).partition("app/b#")[2][:1], str(row["target"]).split("(")[0])
        for row in workspace.query("call_edges")
        if "#go" in str(row["target"])
    }
    assert targets == {("f", "shelf/Plain#go"), ("g", "shelf/Loose#go")}


def test_the_class_of_every_class_sets_no_names(tmp_path: Path):
    use = "def f(x: type):\n    return x.weight\n"
    workspace = _resolved(tmp_path, {"b.py": use})
    assert [
        row["target"] for row in workspace.query("call_edges") if "app/b#f" in str(row["caller"])
    ] == [None]


def test_an_object_that_states_a_dict_does_not_set_names(tmp_path: Path):
    shelf = "class Kind:\n    @property\n    def __dict__(self): ...\n"
    use = "import shelf\ndef f(x: shelf.Kind):\n    return x.weight\n"
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    assert [
        row["target"] for row in workspace.query("call_edges") if "app/b#f" in str(row["caller"])
    ] == [None]


def test_a_decorated_name_of_a_library_subclass_does_not_hide_the_written_type(tmp_path: Path):
    shelf = (
        "class Bag:\n    def go(self): ...\n"
        "class Req:\n"
        "    held: Bag\n"
        "    def run(self):\n        return self.held.go()\n"
    )
    low = (
        "from shelf import Req\n"
        "class kept:\n"
        "    def __init__(self, made): ...\n"
        "    def __get__(self, instance, owner): ...\n"
        "def read(x):\n    return x\n"
        "class Low(Req):\n"
        "    @kept\n    def held(self):\n        return read(1)\n"
    )
    use = (
        "import shelf, shelf.low\n"
        "class Mine(shelf.Req):\n    pass\n\n"
        "def f(x: shelf.Req, y: shelf.low.Low):\n    return x.run(), y.run()\n"
    )
    files = {"site/shelf/__init__.py": shelf, "site/shelf/low.py": low, "b.py": use}
    workspace = _resolved(tmp_path, files)
    assert "shelf/Bag#go" in {
        str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if "shelf/Req#run" in str(row["caller"])
    }


def test_a_partly_known_object_is_of_no_unrelated_classes_that_do_not_state_the_name(
    tmp_path: Path,
):
    shelf = "class Kind:\n    def keep(self): ...\n"
    use = (
        "import shelf, other\n"
        "class Mine(shelf.Kind):\n    size = 1\n\n"
        "class Yours(shelf.Kind):\n    pass\n\n"
        "class Below(Mine):\n    pass\n\n"
        "def pick(x):\n    if x:\n        return Mine()\n"
        "    if other.is_so(x):\n        return Yours()\n    return other.get(x)\n\n"
        "def line(x):\n    if x:\n        return Mine()\n"
        "    if other.is_so(x):\n        return Below()\n    return other.get(x)\n\n"
        "def one(x):\n    if x:\n        return Mine()\n    return other.get(x)\n\n"
        "def f1(x):\n    return pick(x).weight\n\n"
        "def f2(x):\n    return pick(x).size\n\n"
        "def f3(x):\n    return line(x).weight\n\n"
        "def f4(x):\n    return one(x).weight\n"
    )
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": shelf, "b.py": use})
    targets: dict[str, set[str]] = {}
    for row in workspace.query("call_edges"):
        name = str(row["target"]).split("(")[0]
        caller = str(row["caller"]).partition("app/b#")[2][:2]
        if caller in ("f1", "f2", "f3", "f4") and "#pick" not in name:
            targets.setdefault(caller, set()).add(name.removeprefix("app/b/"))
    targets = {
        one: {name for name in found if "app/b#" not in name} for one, found in targets.items()
    }
    assert targets == {
        # The value may be the one `other` gives, which is the one that has the name.
        "f1": {"None"},
        "f2": {"Mine#size"},
        # One class, or one and its subclass: its library parent may add the name.
        "f3": {"Mine#weight", "Below#weight"},
        "f4": {"Mine#weight"},
    }
