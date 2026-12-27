"""What a call or read gives, where a container holds one of several classes."""

from pathlib import Path

import pytest
from test_attribute_types import _ONE, _TWO, _owners

_USE = "from typing import Any\nfrom app.a import One, Two\n"


@pytest.mark.parametrize(
    ("params", "body"),
    [
        ("xs: list[One | Two]", "xs[0].go()"),
        ("xs: list[One | Two]", "for x in xs:\n        x.go()"),
        ("xs: list[One | Two]", "[x.go() for x in xs]"),
        ("xs: list[One | Two]", "x = xs[0]\n    x.go()"),
        ("xs: list[One | Two]", "xs.pop().go()"),
        ("d: dict[str, One | Two]", "d['a'].go()"),
        ("d: dict[str, One | Two]", "d.get('a').go()"),
        ("d: dict[str, One | Two]", "for x in d.values():\n        x.go()"),
        ("d: dict[str, list[One | Two]]", "d['a'][0].go()"),
        ("d: dict[str, One] | dict[str, Two]", "d['a'].go()"),
    ],
)
def test_an_item_of_one_of_two_classes_names_both(tmp_path: Path, params: str, body: str):
    use = f"{_USE}def f({params}):\n    {body}\n"
    assert _owners(tmp_path, "", use, "go") == ([_ONE, _TWO], {"narrowed"})


@pytest.mark.parametrize("body", ["xs[0].go()", "for x in xs:\n        x.go()"])
def test_a_union_with_any_gives_no_closed_answer(tmp_path: Path, body: str):
    use = f"{_USE}def f(xs: list[One | Any]):\n    {body}\n"
    assert not _owners(tmp_path, "", use, "go")[1] & {"resolved", "narrowed"}


@pytest.mark.parametrize(
    ("body", "owners"),
    [
        ("for x in hub.pair:\n        x.go()", [_ONE, _TWO]),
        ("hub.pair[i].go()", [_ONE, _TWO]),
        ("hub.pair[1].go()", [_TWO]),
        ("hub.pair[-2].go()", [_ONE]),
        ("a, b = hub.pair\n    b.go()", [_TWO]),
        ("hub.many[i].go()", [_ONE]),
        ("for x in hub.kept:\n        x.go()", [_ONE]),
        ("hub.kept[0].go()", [_ONE]),
    ],
)
def test_an_item_of_a_tuple_of_two_types(tmp_path: Path, body: str, owners: list[str]):
    hub = (
        "class Hub:\n    pair: tuple[One, Two]\n    many: tuple[One, ...]\n"
        "    held: tuple[int, list[One]] | None = None\n"
        "    @property\n    def kept(self) -> list[One]:\n"
        "        held = self.held\n        if held is not None and held[0] == 1:\n"
        "            return held[1]\n        made = list(self.load(lambda one: one))\n"
        "        self.held = (1, made)\n        return made\n"
    )
    use = f"from app.b import Hub\ndef f(hub: Hub, i: int):\n    {body}\n"
    assert _owners(tmp_path, hub, use, "go")[0] == owners


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize(
    ("params", "body", "owners"),
    [
        ("r: Rows[One]", "r.same().get().go()", ["One"]),
        ("r: Rows[One]", "r.same().same().get().go()", ["One"]),
        ("r: Rows[One]", "x = r.same()\n    x.get().go()", ["One"]),
        ("r: Rows", "r.same().get().go()", []),
        ("r: Ones", "r.same().get().go()", ["One"]),
        ("d: dict[str, Rows[One]]", "d['a'].get().go()", ["One"]),
    ],
)
def test_a_method_that_gives_self_keeps_the_item_type(
    tmp_path: Path, own: bool, params: str, body: str, owners: list[str]
):
    classes = (
        "from typing import Generic, Self, TypeVar\nT = TypeVar('T')\n"
        "class One:\n    def go(self): ...\nclass Two:\n    def go(self): ...\n"
        "class Rows(Generic[T]):\n"
        "    def same(self) -> Self:\n        return self.load()\n"
        "    def get(self) -> T:\n        return self.load()\n"
        "class Ones(Rows[One]): ...\n"
    )
    module, folder = ("app.b", "app/b") if own else ("shelf", "shelf")
    use = f"from {module} import One, Ones, Rows, Two\ndef f({params}):\n    {body}\n"
    found = _owners(tmp_path, classes if own else "", use, "go", library=None if own else classes)
    assert found[0] == [f"{folder}/{name}#" for name in owners]


@pytest.mark.parametrize(
    ("params", "body", "owners"),
    [
        ("r: Rows[One]", "r.lock().get().go()", [_ONE]),
        ("r: Rows[One]", "r.same().lock().get().go()", [_ONE]),
        ("hub: Hub", "hub.rows.lock().get().go()", [_ONE]),
        ("r: Twos", "r.lock().get().go()", [_TWO]),
    ],
)
def test_an_override_for_another_item_type_gives_no_result(
    tmp_path: Path, params: str, body: str, owners: list[str]
):
    hub = (
        "from typing import Generic, Self, TypeVar\nT = TypeVar('T')\n"
        "class Rows(Generic[T]):\n"
        "    def same(self) -> Self:\n        return self.load()\n"
        "    def lock(self) -> Self:\n        return self.load()\n"
        "    def get(self) -> T:\n        return self.load()\n"
        "class Ones(Rows[One]):\n    def lock(self) -> 'Ones':\n        return Ones()\n"
        "class Twos(Rows[Two]):\n    def lock(self) -> 'Twos':\n        return Twos()\n"
        "class Hub:\n    rows: Rows[One]\n"
    )
    use = f"from app.b import Hub, One, Rows, Twos\ndef f({params}):\n    {body}\n"
    assert _owners(tmp_path, hub, use, "go")[0] == owners


@pytest.mark.parametrize("held", ["self.ones", "self.made()"])
def test_a_body_reads_its_own_object_as_the_one_the_call_is_made_on(tmp_path: Path, held: str):
    hub = (
        "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "class Items(Generic[T]):\n    held: T\n    def entry(self):\n        return self.held\n"
        "class Ones(Items[One]):\n    pass\nclass Twos(Items[Two]):\n    pass\n"
        "class Hub:\n    ones: Ones\n    def made(self) -> Ones:\n        return self.unknown()\n"
        f"    def find(self):\n        return {held}.entry()\n"
    )
    use = "from app.b import Hub\ndef f(h: Hub):\n    h.find().go()\n"
    assert _owners(tmp_path, hub, use, "go")[0] == [_ONE]


_KINDS = (
    "class Packet:\n    def go(self): ...\nclass Note(Packet):\n    def go(self): ...\n"
    "class Device:\n    def poll(self) -> Note:\n        return self.unknown()\n"
    "    @property\n    def last(self) -> Note:\n        return self.unknown()\n"
)


@pytest.mark.parametrize("module", ["shelf", "app.b"])
def test_a_written_return_that_names_a_class_below_what_the_body_gives(tmp_path: Path, module: str):
    hub = (
        "class Hub:\n    data: dict[str, Packet]\n"
        "    def get[P: Packet](self, kind: type[P]) -> P | None:\n"
        "        if held := self.data.get('a'):\n            return held\n        return None\n"
    )
    own = module == "app.b"
    hub = _KINDS + hub if own else "from shelf import Packet\n" + hub
    use = (
        f"from app.b import Hub\nfrom {module} import Note\ndef f(h: Hub):\n    h.get(Note).go()\n"
    )
    owners = _owners(tmp_path, hub, use, "go", library=None if own else _KINDS)[0]
    assert owners == [f"{module.replace('.', '/')}/Note#"]


@pytest.mark.parametrize("module", ["shelf", "app.b"])
@pytest.mark.parametrize(("read", "classes"), [("last", ["Note"]), ("poll", [])])
def test_a_method_read_and_not_called_is_not_its_result(
    tmp_path: Path, module: str, read: str, classes: list[str]
):
    own = module == "app.b"
    use = f"from {module} import Device\ndef f(d: Device):\n    x = d.{read}\n    x.go()\n"
    hub, library = (_KINDS, None) if own else ("", _KINDS)
    owners = _owners(tmp_path, hub, use, "go", library=library)[0]
    assert owners == [f"{module.replace('.', '/')}/{one}#" for one in classes]


@pytest.mark.parametrize("parent", ["", "(ABC)", "(ABC, Shape)"])
@pytest.mark.parametrize("asynchronous", ["", "async "])
def test_a_method_held_in_a_name_is_the_method_below_a_parent_not_read(
    tmp_path: Path, parent: str, asynchronous: str
):
    # The class's own `def` comes before any parent in the lookup order, as for a call of it.
    hub = (
        "from abc import ABC\nfrom shelf import Shape\n"
        f"class One:\n    def go(self): ...\nclass Base{parent}:\n    def other(self): ...\n"
        f"class Tool(Base):\n    {asynchronous}def run(self, x) -> One:\n        return One()\n"
        "def made(k) -> Tool | None:\n    return Tool()\n"
    )
    awaited = "await " if asynchronous else ""
    use = (
        f"from app.b import made\n{asynchronous}def f(k):\n    m = made(k).run\n    {awaited}m(1)\n"
    )
    owners = _owners(tmp_path, hub, use, "__call__", library="class Shape: ...\n")[0]
    assert owners == ["app/b/Tool#"]


_KEEPS = (
    "from typing import TypeVar\nF = TypeVar('F')\ndef same(f: F) -> F: ...\ndef other(f): ...\n"
)


@pytest.mark.parametrize(
    ("above", "below", "expected", "resolutions"),
    [
        ("", "@same", ["Low", "Tool"], {"narrowed"}),
        ("@same", "", ["Low", "Tool"], {"narrowed"}),
        ("@same", "@same", ["Low", "Tool"], {"narrowed"}),
        ("", "@other", ["Tool"], {"partial"}),
    ],
)
@pytest.mark.parametrize("asynchronous", ["", "async "])
def test_a_decorated_method_held_in_a_name_is_the_method_its_decorator_is_written_to_keep(
    tmp_path: Path,
    above: str,
    below: str,
    expected: list[str],
    resolutions: set[str],
    asynchronous: str,
):
    # `@same` is a library function with no body read, as `typing.override` and `final` are.
    hub = (
        "from shelf import other, same\n"
        f"class Tool:\n    {above or 'other_name: int'}\n    {asynchronous}def run(self, x) -> One: ...\n"
        f"class Low(Tool):\n    {below or 'low_name: int'}\n    {asynchronous}def run(self, x) -> One: ...\n"
    )
    use = "from app.b import Tool\ndef f(t: Tool):\n    m = t.run\n    m(1)\n"
    found = _owners(tmp_path, hub, use, "__call__", library=_KEEPS)
    assert found == ([f"app/b/{one}#" for one in expected], resolutions)


@pytest.mark.parametrize("read", ["    def top(self):\n        self.kept.go()\n", ""])
def test_a_getter_with_a_second_decorator_gives_what_it_returns(tmp_path: Path, read: str):
    hub = (
        "from typing import override\nclass Tool:\n    @property\n    def kept(self): ...\n"
        "class Low(Tool):\n    @property\n    @override\n    def kept(self) -> One:\n"
        f"        return One()\n{read}"
    )
    use = "from app.b import Low\ndef f(t: Low):\n    t.kept.go()\n"
    caller = "app/b/Low#top(sig_dd69782a)." if read else "app/c#f(sig_dd69782a)."
    assert _owners(tmp_path, hub, use, "go", caller=caller) == ([_ONE], {"resolved"})


def test_a_method_held_in_a_name_is_open_where_a_class_below_has_it_only_from_a_parent_not_read(
    tmp_path: Path,
):
    hub = (
        "from shelf import Shape\nclass Tool:\n    def run(self, x): ...\n"
        "class Own(Tool):\n    pass\nclass Other(Shape, Tool):\n    pass\n"
        "def made(k) -> Tool:\n    return k\n"
    )
    use = "from app.b import made\ndef f(k):\n    m = made(k).run\n    m(1)\n"
    found = _owners(tmp_path, hub, use, "__call__", library="class Shape: ...\n")
    assert found == (["app/b/Tool#"], {"partial"})


@pytest.mark.parametrize("module", ["shelf", "app.b"])
def test_a_protocol_a_function_is_written_to_give_keeps_the_classes_its_body_gives(
    tmp_path: Path, module: str
):
    kinds = "from typing import Protocol\nclass Goes(Protocol):\n    def go(self): ...\n"
    hub = "class Real:\n    def go(self): ...\ndef made() -> Goes:\n    return Real()\n"
    own = module == "app.b"
    hub = kinds + hub if own else "from shelf import Goes\n" + hub
    use = "from app.b import made\ndef f():\n    made().go()\n"
    owners = _owners(tmp_path, hub, use, "go", library=None if own else kinds)[0]
    assert owners == ["app/b/Real#"]


@pytest.mark.parametrize(
    ("params", "body", "owners"),
    [
        ("r: Shelf[One]", "for x in r.all():\n        x.go()", [_ONE]),
        ("r: Shelf[One]", "r.first().go()", [_ONE]),
        ("r: Shelf[One]", "r.kept_all()[0].go()", [_ONE]),
        ("h: Hub", "for x in h.shelf.all():\n        x.go()", [_ONE]),
        ("r: Low", "for x in r.all():\n        x.go()", [_TWO]),
        # Nothing says what this shelf holds: it can be a `Low`.
        ("r: Shelf", "for x in r.all():\n        x.go()", [_TWO]),
        ("r: Shelf[One]", "r.through().go()", [_ONE]),
        ("r: Shelf[One]", "r.made_first().go()", [_ONE]),
        ("h: Hub", "h.give().first().go()", [_ONE]),
        ("h: Hub", "h.give().through().go()", [_ONE]),
        ("r: Shelf[One]", "r.by_name().go()", [_ONE]),
    ],
)
def test_a_type_variable_in_what_a_body_gives_is_what_the_object_fills_it_with(
    tmp_path: Path, params: str, body: str, owners: list[str]
):
    hub = (
        "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "class Base(Generic[T]):\n    data: dict[str, T]\n    kept: list[T]\n"
        "    def all(self):\n        return self.data.values()\n"
        "    def kept_all(self):\n        return self.kept\n"
        "    def first(self):\n        return self.data['a']\n"
        "    def through(self):\n        return self.first()\n"
        "    def __init__(self):\n        self.made: dict[str, T] = {}\n"
        "    def made_first(self):\n        return self.made['a']\n"
        "    def by_name(self):\n        held = self.data\n        return held['a']\n"
        "class Shelf(Base[T]):\n    pass\nclass Low(Shelf[Two]):\n    pass\n"
        "class Hub:\n    shelf: Shelf[One]\n"
        "    def give(self) -> Shelf[One]:\n        return self.unknown()\n"
    )
    use = (
        f"from app.b import Hub, Low, Shelf\nfrom app.a import One\ndef f({params}):\n    {body}\n"
    )
    assert _owners(tmp_path, hub, use, "go")[0] == owners


_MADE = """
from typing import Generic, Self, TypeVar
T = TypeVar('T')
class Rows(Generic[T]):
    def get(self) -> T:
        return self._one()
    def filter(self) -> Self:
        return self._clone()
class Manager(Generic[T]):
    @classmethod
    def of(cls, rows: type[Rows[T]]) -> type[Self]:
        return type('X', (cls,), {})
    def filter(self) -> Rows[T]:
        return self._rows().filter()
    def get(self) -> T:
        return self._rows().get()
    def go(self): ...
"""


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize(
    ("body", "owner"),
    [
        ("Manager.of(OneRows)().go()", "Manager#"),
        ("Manager.of(OneRows)().get().go()", _ONE),
        ("OneManager().get().go()", _ONE),
        ("Order.objects.filter().get().go()", _ONE),
        ("o.objects.get().go()", _ONE),
    ],
)
def test_a_class_made_when_the_code_runs_is_the_one_it_is_written_to_be(
    tmp_path: Path, own: bool, body: str, owner: str
):
    module = "app.b" if own else "shelf"
    use = (
        f"from {module} import Manager, Rows\nfrom app.a import One\n"
        "class OneRows(Rows[One]):\n    pass\nOneManager = Manager.of(OneRows)\n"
        f"class Order:\n    objects = OneManager()\ndef f(o: Order):\n    {body}\n"
    )
    owners = _owners(tmp_path, _MADE if own else "", use, "go", library=None if own else _MADE)[0]
    assert owners == [owner if owner == _ONE else f"{module.replace('.', '/')}/{owner}"]


@pytest.mark.parametrize("extra", ["", "class Low(Manager[One]):\n    pass\n"])
def test_an_object_a_written_class_makes_keeps_its_type_arguments(tmp_path: Path, extra: str):
    use = (
        f"from app.b import Manager\nfrom app.a import One\n{extra}"
        "def f(kind: type[Manager[One]]):\n    kind().get().go()\n"
    )
    assert _owners(tmp_path, _MADE, use, "go")[0] == [_ONE]


def test_a_class_nothing_fills_gives_no_item_type(tmp_path: Path):
    use = "from app.b import Manager\ndef f(rows):\n    Manager.of(rows)().get().go()\n"
    assert _owners(tmp_path, _MADE, use, "go")[0] == []


_STORE = """
from typing import Self
class Row:
    @classmethod
    def load(cls, data) -> Self:
        return cls()
class A(Row):
    def go(self): ...
class B(Row):
    def go(self): ...
class Store[S: Row]:
    def __init__(self, kind: type[S]):
        self.kind = kind
    def one(self, key) -> S | None:
        return self.kind.load(key)
    def other(self, key, kind=None) -> S | None:
        kind = kind or self.kind
        return kind.load(key)
class Grouped[S: Row](Store[S]):
    pass
class Stores:
    def a_s(self) -> Grouped[A]:
        return Grouped(A)
    @property
    def b_s(self) -> Grouped[B]:
        return Grouped(B)
"""


@pytest.mark.parametrize(
    ("body", "owner"),
    [
        ("s.a_s().one(1).go()", "app/b/A#"),
        ("s.a_s().other(1).go()", "app/b/A#"),
        ("s.b_s.one(1).go()", "app/b/B#"),
        ("s.b_s.other(1).go()", "app/b/B#"),
    ],
)
def test_an_object_a_body_makes_takes_the_type_arguments_its_return_writes(
    tmp_path: Path, body: str, owner: str
):
    """`Grouped(A)` in a method written `-> Grouped[A]` holds an `A`: no answer names the class
    another store holds."""
    use = f"from app.b import Stores\ndef f(s: Stores):\n    {body}\n"
    assert _owners(tmp_path, _STORE, use, "go") == ([owner], {"resolved"})


_EITHER = "class Below(One): ...\ndef pick(k) -> One | Two:\n    return k\n"


@pytest.mark.parametrize(
    ("written", "expected"),
    [("One", ["One"]), ("One | Two", ["One", "Two"]), ("Any", ["One", "Two"])],
)
@pytest.mark.parametrize("place", ["parameter", "attribute", "own attribute"])
def test_a_value_the_written_type_excludes_is_not_what_the_place_holds(
    tmp_path: Path, place: str, written: str, expected: list[str]
):
    # `One` and `Two` are no parents of each other: what is written to hold a `One` holds no
    # `Two`. `One` has a class below it, so a value may say more than the written type.
    if place == "parameter":
        use = f"def f(given: {written}):\n    kept = given\n    kept.go()\ndef g(k):\n    f(pick(k))\n"
    else:
        hub = f"class Hub:\n    kept: {written}\n    def __init__(self, k):\n        self.kept = pick(k)\n"
        read = "    def top(self):\n        self.kept.go()\n"
        use = hub + (read if place == "own attribute" else "def f(h: Hub):\n    h.kept.go()\n")
    use = f"from typing import Any\nfrom app.a import One, Two\nfrom app.b import pick\n{use}"
    caller = (
        "app/c/Hub#top(sig_dd69782a)." if place == "own attribute" else "app/c#f(sig_dd69782a)."
    )
    owners = _owners(tmp_path, _EITHER, use, "go", caller=caller)[0]
    assert owners == [f"app/a/{one}#" for one in expected]


def test_a_function_name_a_module_writes_an_object_for_is_that_object(tmp_path: Path):
    # Python runs `__get__` for a value found on a class, never for one a module holds.
    hub = (
        "from typing import TYPE_CHECKING\nclass Bound:\n    def __call__(self, x): ...\n"
        "    def __get__(self, one, kind): ...\n"
        "if TYPE_CHECKING:\n    def run(x) -> One: ...\nelse:\n    run = Bound()\n"
        "def top():\n    run(1)\n"
    )
    use = "from app.b import run\ndef f():\n    run(1)\n"
    caller = "app/b#top(sig_dd69782a)."
    assert _owners(tmp_path, hub, use, "__call__", caller=caller)[0] == ["app/b/Bound#"]


@pytest.mark.parametrize(
    ("other", "expected"), [("str", ["Top"]), ("dict[str, One]", ["Top", "dict"])]
)
def test_a_typed_dict_is_no_text_and_may_be_a_dict(tmp_path: Path, other: str, expected: list[str]):
    hub = (
        "from typing import TypedDict\nclass Top(TypedDict):\n    top: One\n"
        f"def pick(k) -> Top | {other}:\n    return k\n"
        "def load(k) -> Top:\n    return pick(k)\n"
    )
    use = "from app.b import load\ndef f(k):\n    load(k)['top']\n"
    owners = _owners(tmp_path, hub, use, "__getitem__")[0]
    assert [one.rstrip("#").split("/")[-1] for one in owners] == expected


_TUPLE, _DICT = "builtins/tuple#", "builtins/dict#"
_INNER = "app/c#outer$inner(sig_dd69782a)."


@pytest.mark.parametrize("called", ["", "outer(One())\n", "outer(*others)\n"])
@pytest.mark.parametrize(
    ("body", "name", "owners"),
    [
        ("many.count(1)", "count", [_TUPLE]),
        ("many[0].go()", "go", [_ONE]),
        ("for x in many:\n            x.go()", "go", [_ONE]),
        ("for x in many:\n            x.go()", "__iter__", [_TUPLE]),
        ("named.items()", "items", [_DICT]),
        ("named['a'].go()", "go", [_TWO]),
    ],
)
def test_a_nested_function_reads_a_parameter_that_gathers_arguments_as_what_holds_them(
    tmp_path: Path, body: str, name: str, owners: list[str], called: str
):
    """`def outer(*many: One)`: `many` is a tuple of `One` in `inner` too, never a `One`."""
    use = (
        f"{_USE}others = []\ndef outer(*many: One, **named: Two):\n"
        f"    def inner():\n        {body}\n    return inner\n{called}"
    )
    assert _owners(tmp_path, "", use, name, _INNER)[0] == owners


@pytest.mark.parametrize(("name", "owners"), [("count", [_TUPLE]), ("go", [_ONE])])
def test_an_attribute_given_the_gathered_arguments_is_a_tuple(
    tmp_path: Path, name: str, owners: list[str]
):
    hub = (
        "class Hub:\n    def __init__(self, *many: One):\n        self.many = many\n"
        "    def run(self):\n        self.many.count(1)\n        self.many[0].go()\n"
        # A library class is read where a file names it.
        "def other(pair: tuple[int, int]): ...\n"
    )
    assert _owners(tmp_path, hub, "", name, "app/b/Hub#run(sig_dd69782a).")[0] == owners


@pytest.mark.parametrize(
    ("star", "owners"),
    [
        ("**named: Unpack[Options]", ["app/c/Options#"]),
        ("**named: Any", [_DICT]),
        ("**named", [_DICT]),
    ],
)
def test_a_nested_function_reads_keyword_arguments_as_their_written_class(
    tmp_path: Path, star: str, owners: list[str]
):
    use = (
        "from typing import Any, TypedDict, Unpack\nclass Options(TypedDict):\n    a: int\n"
        f"def outer({star}):\n    def inner():\n        named.items()\n    return inner\n"
    )
    assert _owners(tmp_path, "", use, "items", _INNER)[0] == owners
