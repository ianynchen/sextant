"""A second name for a class or a type (`Store = dict`, `Ones = dict[str, One]`) is that type
wherever it is written: in its own file, imported, and in a library."""

from pathlib import Path

import pytest
from test_attribute_types import _F, _ONE, _owners
from test_receiver_binding import _edges, _resolved, _site

from sextant.domain.symbols import bare_descriptor

_NAMES = (
    "from app.a import One\nfrom typing import TypeVar\nT = TypeVar('T')\n"
    "Store = dict\nOnes = dict[str, One]\ntype New = dict[str, One]\n"
    "Lists = list[T]\nMine = One\n"
)
_USES = [
    ("Store[str, One]", "x['a'].go()"),
    ("Ones", "x['a'].go()"),
    ("New", "x['a'].go()"),
    ("Lists[One]", "x[0].go()"),
    ("Mine", "x.go()"),
    ("Ones | None", "x['a'].go()"),
    ("list[Ones]", "x[0]['a'].go()"),
]


@pytest.mark.parametrize(("written", "read"), _USES)
def test_a_second_name_in_the_same_file_is_the_type(tmp_path: Path, written: str, read: str):
    use = f"{_NAMES}def f(x: {written}):\n    {read}\n"
    assert _owners(tmp_path, "", use, "go")[0] == [_ONE]


@pytest.mark.parametrize(("written", "read"), _USES)
def test_a_second_name_of_another_file_is_the_type(tmp_path: Path, written: str, read: str):
    use = (
        "from app.a import One\nfrom app.b import Lists, Mine, New, Ones, Store\n"
        f"def f(x: {written}):\n    {read}\n"
    )
    assert _owners(tmp_path, _NAMES, use, "go")[0] == [_ONE]


@pytest.mark.parametrize(("written", "read"), _USES)
def test_a_second_name_of_a_library_is_the_type(tmp_path: Path, written: str, read: str):
    library = _NAMES.replace("from app.a import One\n", "class One:\n    def go(self): ...\n")
    use = (
        f"from shelf import Lists, Mine, New, One, Ones, Store\ndef f(x: {written}):\n    {read}\n"
    )
    assert _owners(tmp_path, "", use, "go", library=library)[0] == ["shelf/One#"]


@pytest.mark.parametrize("name", ["Ones", "Lists[One]", "Mine"])
def test_a_second_name_as_a_type_argument_of_a_parent(tmp_path: Path, name: str):
    library = (
        "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "class One:\n    def go(self): ...\n"
        "Ones = dict[str, One]\nLists = list[T]\nMine = One\n"
        "class Base(Generic[T]):\n    data: T\n"
    )
    read = {"Ones": "['a']", "Lists[One]": "[0]", "Mine": ""}[name]
    use = (
        "from shelf import Base, Lists, Mine, One, Ones\n"
        f"class Top(Base[{name}]):\n    def f(self):\n        self.data{read}.go()\n"
    )
    reader = "app/c/Top#f(sig_dd69782a)."
    assert _owners(tmp_path, "", use, "go", reader, library=library)[0] == ["shelf/One#"]


@pytest.mark.parametrize("parent", ["Generic[T]", "Base[T]"])
def test_a_type_variable_of_another_file_is_the_class_s_own(tmp_path: Path, parent: str):
    held = (
        "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "class Base(Generic[T]):\n    data: T\n"
    )
    use = (
        "from typing import Generic\nfrom app.a import One\nfrom app.b import Base, T\n"
        f"class Top({parent}):\n    held: T\n"
        "class Low(Top[One]):\n    def f(self):\n        self.held.go()\n"
    )
    reader = "app/c/Low#f(sig_dd69782a)."
    assert _owners(tmp_path, held, use, "go", reader)[0] == [_ONE]


def test_a_name_assigned_two_classes_under_a_test_is_no_second_name(tmp_path: Path):
    held = (
        "import sys\nfrom app.a import One, Two\n"
        "if len(sys.argv) > 1:\n    Which = One\nelse:\n    Which = Two\n"
    )
    use = "from app.b import Which\ndef f(x: Which):\n    x.go()\n"
    assert _owners(tmp_path, held, use, "go")[0] != [_ONE]


@pytest.mark.parametrize(
    "read", ["Store().get().go()", "Held()['a'].go()", "s.held['a'].go()", "s.get().go()"]
)
def test_the_projects_own_type_file_types_its_source(tmp_path: Path, read: str):
    files = {
        "a.py": "class One:\n    def go(self): ...\n",
        "b.py": "Held = dict\nclass Store:\n    def __init__(self):\n        self.held = Held()\n"
        "    def get(self):\n        return load()\n",
        "b.pyi": "from app.a import One\nclass Held(dict[str, One]): ...\n"
        "class Store:\n    def get(self) -> One: ...\n",
        "c.py": f"from app.b import Held, Store\ndef f(s: Store):\n    {read}\n",
    }
    workspace = _resolved(tmp_path, files)
    edges = _edges(workspace, _site(workspace, _F, "go"))
    workspace.close()
    assert [bare_descriptor(str(row["target"])).split("#")[0] + "#" for row in edges] == [_ONE]


@pytest.mark.parametrize(
    ("read", "name", "target"),
    [
        ("s.held['a']", "__getitem__", "builtins/dict#"),
        ("s.held.get('a')", "get", "builtins/dict#"),
        ("s.held.items()", "items", "builtins/dict#"),
        ("s.held['a'].go()", "go", _ONE),
    ],
)
def test_a_call_names_the_class_the_source_gives_the_name(
    tmp_path: Path, read: str, name: str, target: str
):
    """`Held = dict` runs `dict`'s methods; the class `Held` of the type file gives the type of
    what they return, and no program makes one."""
    files = {
        "a.py": "class One:\n    def go(self): ...\n",
        "b.py": "Held = dict\nclass Store:\n    def __init__(self):\n        self.held = Held()\n",
        "b.pyi": "from app.a import One\nclass Held(dict[str, object]):\n"
        "    def __getitem__(self, key: str) -> One: ...\n"
        "    def get(self, key: str) -> One | None: ...\nclass Store:\n    held: Held\n",
        "c.py": f"from app.b import Store\ndef f(s: Store):\n    {read}\n",
    }
    workspace = _resolved(tmp_path, files)
    edges = _edges(workspace, _site(workspace, _F, name))
    workspace.close()
    assert [bare_descriptor(str(row["target"])).split("#")[0] + "#" for row in edges] == [target]


_GENERIC = (
    "from app.a import One\nclass Other: ...\n"
    "type Swap[K, V] = dict[V, K]\ntype Named[V] = dict[str, V]\ntype Maybe[V] = V | None\n"
    "type Any_[*Vs] = tuple[int, *Vs]\n"
)
_FILLED = [
    ("Swap[One, str]", "x['a'].go()"),
    ("Named[One]", "x['a'].go()"),
    ("Maybe[One]", "x.go()"),
]
_GENERIC_NAMES = "Maybe, Named, One, Other, Swap"


@pytest.mark.parametrize(("written", "read"), _FILLED)
def test_the_arguments_fill_the_parameters_the_type_statement_declares(
    tmp_path: Path, written: str, read: str
):
    use = f"{_GENERIC}def f(x: {written}):\n    {read}\n"
    assert _owners(tmp_path, "", use, "go")[0] == [_ONE]


@pytest.mark.parametrize(("written", "read"), _FILLED)
def test_a_generic_type_statement_of_another_file(tmp_path: Path, written: str, read: str):
    use = f"from app.b import {_GENERIC_NAMES}\ndef f(x: {written}):\n    {read}\n"
    assert _owners(tmp_path, _GENERIC, use, "go")[0] == [_ONE]


@pytest.mark.parametrize(("written", "read"), _FILLED)
def test_a_generic_type_statement_of_a_library(tmp_path: Path, written: str, read: str):
    library = _GENERIC.replace("from app.a import One\n", "class One:\n    def go(self): ...\n")
    use = f"from shelf import {_GENERIC_NAMES}\ndef f(x: {written}):\n    {read}\n"
    assert _owners(tmp_path, "", use, "go", library=library)[0] == ["shelf/One#"]


def test_a_type_statement_that_takes_any_number_of_types_says_nothing_of_each(tmp_path: Path):
    use = f"{_GENERIC}def f(x: Any_[str, One]):\n    x[1].go()\n"
    assert _owners(tmp_path, "", use, "go")[0] == []


def test_a_decorated_overload_is_not_what_the_name_holds(tmp_path: Path):
    """`@overload` with another decorator (`@override`): the name holds the last `def`, so the
    first overload's written return is not what each call gives."""
    use = (
        "from typing import overload, override\nfrom app.a import One, Two\n"
        "class Low:\n    def get(self, key): ...\n"
        "class Top(Low):\n"
        "    @overload\n    @override\n    def get(self, key: int) -> Two: ...\n"
        "    @overload\n    @override\n    def get(self, key: str) -> One: ...\n"
        "    @override\n    def get(self, key):\n        return self.box[key]\n"
        "def f(x: Top):\n    x.get('a').go()\n"
    )
    assert _owners(tmp_path, "", use, "go")[0] != ["app/a/Two#"]


@pytest.mark.parametrize("written", ["Callable", "Callable[..., One]", "Callable[[int], One]"])
def test_a_callable_out_of_a_container_is_called(tmp_path: Path, written: str):
    use = (
        "from collections.abc import Callable\nfrom app.a import One\n"
        f"def f(x: dict[str, {written}]):\n    x['a'](1)\n"
    )
    assert _owners(tmp_path, "", use, "__call__")[0] == ["typing/Callable#"]


@pytest.mark.parametrize("written", ["Callable[..., One]", "Callable[[int], One]"])
def test_what_a_callable_out_of_a_container_gives_is_typed(tmp_path: Path, written: str):
    use = (
        "from collections.abc import Callable\nfrom app.a import One\n"
        f"def f(x: dict[str, {written}]):\n    x['a'](1).go()\n"
    )
    assert _owners(tmp_path, "", use, "go")[0] == [_ONE]


def test_what_a_callable_parameter_gives_is_typed(tmp_path: Path):
    use = (
        "from collections.abc import Callable\nfrom app.a import One\n"
        "def f(x: Callable[[int], One]):\n    x(1).go()\n"
    )
    assert _owners(tmp_path, "", use, "go")[0] == [_ONE]


@pytest.mark.parametrize(("written", "read"), [("list[Both]", "x[0].go()"), ("Both", "x.go()")])
def test_a_library_name_for_an_annotated_union_is_each_class(
    tmp_path: Path, written: str, read: str
):
    library = (
        "from typing import Annotated, Union\n"
        "class One:\n    def go(self): ...\nclass Two:\n    def go(self): ...\n"
        "Both = Annotated[Union[One, Two], 'kind']\n"
    )
    use = f"from shelf import Both\ndef f(x: {written}):\n    {read}\n"
    found = _owners(tmp_path, "", use, "go", library=library)
    assert found == (["shelf/One#", "shelf/Two#"], {"narrowed"})
