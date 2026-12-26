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
