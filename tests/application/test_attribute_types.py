"""The type of an attribute (spec 2026-12-23-python-attribute-types): what its class says it is,
by a written type, by a property, or by what the class assigns to it, for a read on the method's
own object (`self.reg`) and on any other (`hub.reg`)."""

from pathlib import Path

import pytest
from test_receiver_binding import _bound, _edges, _resolved, _site

from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.values.index_reads import read_field_writes
from sextant.domain.symbols import bare_descriptor, owner_of

_A = """
class One:
    def go(self): ...
class Two:
    def go(self): ...
class Reg:
    def add(self) -> One:
        return One()
"""
_REG, _ONE, _TWO = "app/a/Reg#", "app/a/One#", "app/a/Two#"
_F = "app/c#f(sig_dd69782a)."


def _owners(
    tmp_path: Path, hub: str, use: str, name: str, caller: str = _F, library: str | None = None
):
    """The class each edge of the call `name` in `caller` names, and the call's resolution.
    `library` is the text of the installed module `shelf`."""
    files = {"a.py": _A, "b.py": f"from app.a import One, Two, Reg\n{hub}", "c.py": use}
    if library is not None:
        files["site/shelf.py"] = library
    workspace = _resolved(tmp_path, files)
    edges = _edges(workspace, _site(workspace, caller, name))
    workspace.close()
    targets = {
        bare_descriptor(str(row["target"])).split("#")[0] + "#" for row in edges if row["target"]
    }
    return sorted(targets), {str(row["resolution"]) for row in edges}


_HUB = """
class Hub:
    kept: One
    def __init__(self, given: Two):
        self.reg = Reg()
        self.given = given
        self.deep = Inner()
    @property
    def prop(self) -> Two:
        return self.unknown()
    @property
    def bare(self):
        return One()
    def make(self):
        return One()
class Inner:
    def __init__(self):
        self.reg = Reg()
"""


@pytest.mark.parametrize(
    ("read", "name", "owner"),
    [
        ("hub.reg.add()", "add", _REG),
        ("hub.given.go()", "go", _TWO),
        ("hub.kept.go()", "go", _ONE),
        ("hub.prop.go()", "go", _TWO),
        ("hub.bare.go()", "go", _ONE),
        ("hub.deep.reg.add()", "add", _REG),
        ("hub.make().go()", "go", _ONE),
        ("hub.reg.add().go()", "go", _ONE),
    ],
)
def test_an_attribute_of_another_object_has_the_type_its_class_gives(
    tmp_path: Path, read: str, name: str, owner: str
):
    use = f"from app.b import Hub\ndef f(hub: Hub):\n    {read}\n"
    assert _owners(tmp_path, _HUB, use, name) == ([owner], {"resolved"})


@pytest.mark.parametrize(
    ("read", "name", "owner"),
    [
        ("self.prop.go()", "go", _TWO),
        ("self.bare.go()", "go", _ONE),
        ("self.deep.reg.add()", "add", _REG),
        ("self.other.reg.add()", "add", _REG),
        ("self.taken.add()", "add", _REG),
    ],
)
def test_an_attribute_of_the_methods_own_object(tmp_path: Path, read: str, name: str, owner: str):
    use = (
        "from app.b import Hub\nclass Sub(Hub):\n"
        "    def __init__(self, other: Hub):\n        self.other = other\n"
        "        self.taken = other.reg\n"
        f"    def f(self):\n        {read}\n"
    )
    found = _owners(tmp_path, _HUB, use, name, "app/c/Sub#f(sig_dd69782a).")
    assert found == ([owner], {"resolved"})


def test_a_local_name_holds_an_object_whose_attribute_is_read(tmp_path: Path):
    use = "from app.b import Hub\ndef f(g: One):\n    hub = Hub(g)\n    hub.reg.add()\n"
    assert _owners(tmp_path, _HUB, use, "add") == ([_REG], {"resolved"})


def test_two_assignments_of_two_classes_are_two_owners(tmp_path: Path):
    hub = "class Hub:\n    def __init__(self):\n        self.x = One()\n    def swap(self):\n        self.x = Two()\n"
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.x.go()\n"
    assert _owners(tmp_path, hub, use, "go") == ([_ONE, _TWO], {"narrowed"})


def test_a_property_a_subclass_overrides_is_each_of_them(tmp_path: Path):
    hub = (
        "class Hub:\n    @property\n    def x(self):\n        return One()\n"
        "class Low(Hub):\n    @property\n    def x(self):\n        return Two()\n"
    )
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.x.go()\n"
    assert _owners(tmp_path, hub, use, "go")[0] == [_ONE, _TWO]


def test_a_method_read_and_not_called_is_the_function_not_what_it_returns(tmp_path: Path):
    use = "from app.b import Hub\ndef f(hub: Hub):\n    held = hub.make\n    held.go()\n"
    assert _owners(tmp_path, _HUB, use, "go") == ([], {"unresolved"})


def test_a_descriptor_the_project_writes_is_read_as_a_property_is(tmp_path: Path):
    """No name of a library's class decides it: a class with `__get__` that takes the function."""
    hub = (
        "from typing import Callable, Any\n"
        "class lazy:\n    def __init__(self, made: Callable[..., Any]):\n        self.made = made\n"
        "    def __get__(self, held, owner=None) -> Any:\n        return self.made(held)\n"
        "class Hub:\n    @lazy\n    def x(self) -> One: ...\n"
    )
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.x.go()\n"
    assert _owners(tmp_path, hub, use, "go") == ([_ONE], {"resolved"})


def test_a_property_read_runs_its_getter(tmp_path: Path):
    use = "from app.b import Hub\nclass Sub(Hub):\n    def f(self):\n        return self.bare\n"
    workspace = _resolved(
        tmp_path, {"a.py": _A, "b.py": f"from app.a import One, Two, Reg\n{_HUB}", "c.py": use}
    )
    edges = _edges(workspace, _site(workspace, "app/c/Sub#f(sig_dd69782a).", "bare"))
    assert [bare_descriptor(str(row["callee"])) for row in edges] == [
        "app/b/Hub#bare(sig_dd69782a)."
    ]
    workspace.close()


def test_a_type_variable_of_a_parent_is_what_the_subclass_writes(tmp_path: Path):
    hub = (
        "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "class Entity(Generic[T]):\n    def __init__(self, c: T):\n        self.c = c\n"
    )
    use = (
        "from app.a import Two\nfrom app.b import Entity\n"
        "class Fan(Entity[Two]):\n    def f(self):\n        self.c.go()\n"
        "def f(fan: Fan, e: Entity[Two]):\n    fan.c.go()\n"
    )
    assert _owners(tmp_path, hub, use, "go", "app/c/Fan#f(sig_dd69782a).") == ([_TWO], {"resolved"})
    assert _owners(tmp_path / "2", hub, use, "go") == ([_TWO], {"resolved"})


_BASE = (
    "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
    "class Base(Generic[T]):\n    data: T\n"
    "    def put(self, data: T):\n        self.data = data\n"
    "    def get(self) -> T:\n        return self.data\n"
)


@pytest.mark.parametrize("read", ["self.data.go()", "self.get().go()"])
@pytest.mark.parametrize(
    "parents",
    [
        "class First(Middle): ...\n",
        "class Lower(Middle): ...\nclass First(Lower): ...\n",
        "class Other: ...\nclass First(Other, Middle): ...\n",
    ],
)
def test_a_type_variable_is_filled_through_a_parent_with_no_type_arguments(
    tmp_path: Path, parents: str, read: str
):
    use = (
        "from app.a import One, Two\nfrom app.b import Base\n"
        "class Middle(Base[One]): ...\n"
        f"{parents}"
        f"class Reader(First):\n    def f(self):\n        {read}\n"
        "class Second(Base[Two]): ...\n"
        "def fill(second: Second):\n    second.put(Two())\n"
    )
    found = _owners(tmp_path, _BASE, use, "go", "app/c/Reader#f(sig_dd69782a).")
    assert found == ([_ONE], {"resolved"})


def test_a_generic_parent_written_bare_still_states_what_its_own_parent_is(tmp_path: Path):
    use = (
        "from typing import Generic, TypeVar\nfrom app.a import One, Two\n"
        "from app.b import Base\nU = TypeVar('U')\n"
        "class Middle(Base[One], Generic[U]): ...\nclass First(Middle): ...\n"
        "def f(first: First):\n    first.get().go()\n"
    )
    assert _owners(tmp_path, _BASE, use, "go") == ([_ONE], {"resolved"})


def test_a_generic_parent_written_bare_is_not_filled_by_the_subclass_own_variable(tmp_path: Path):
    use = (
        "from typing import Generic, TypeVar\nfrom app.a import Two\nfrom app.b import Base\n"
        "T = TypeVar('T')\n"
        "class Middle(Base[T], Generic[T]): ...\n"
        "class First(Middle, Generic[T]): ...\n"
        "def f(first: First[Two]):\n    first.get().go()\n"
    )
    assert _owners(tmp_path, _BASE, use, "go") == ([], {"unresolved"})


@pytest.mark.parametrize("parents", ["Stated[One], Bare", "Bare, Stated[One]"])
def test_a_parent_that_states_no_class_gives_way_to_one_that_does(tmp_path: Path, parents: str):
    use = (
        "from typing import TypeVar\nfrom app.a import One\nfrom app.b import Base\n"
        "T = TypeVar('T')\n"
        "class Top(Base[T]): ...\n"
        "class Stated(Top[T]): ...\nclass Bare(Top[T]): ...\n"
        f"class First({parents}):\n    def f(self):\n        self.get().go()\n"
    )
    found = _owners(tmp_path, _BASE, use, "go", "app/c/First#f(sig_dd69782a).")
    assert found == ([_ONE], {"resolved"})


def test_two_parents_that_fill_one_type_variable_differently_give_no_one_class(tmp_path: Path):
    use = (
        "from app.a import One, Two\nfrom app.b import Base\n"
        "class Left(Base[One]): ...\nclass Right(Base[Two]): ...\n"
        "class First(Left, Right):\n    def f(self):\n        self.get().go()\n"
    )
    _, resolutions = _owners(tmp_path, _BASE, use, "go", "app/c/First#f(sig_dd69782a).")
    assert "resolved" not in resolutions


def test_the_written_type_of_a_library_not_installed_is_the_type(tmp_path: Path):
    hub = (
        "from absent.lib import Client\n"
        "class Hub:\n    def __init__(self, c: Client):\n        self.c = c\n"
        "    def own(self):\n        self.c.fetch()\n"
    )
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.c.fetch()\n"
    owner = (["absent/lib/Client#"], {"resolved"})
    assert _owners(tmp_path, hub, use, "fetch", "app/b/Hub#own(sig_dd69782a).") == owner
    assert _owners(tmp_path / "2", hub, use, "fetch") == owner


def test_a_call_of_an_attribute_that_holds_an_object_is_not_that_object(tmp_path: Path):
    """`hub.kind()` is a call: never the type the attribute itself holds."""
    hub = "class Hub:\n    def __init__(self):\n        self.kind = Reg()\n"
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.kind().go()\n"
    assert _owners(tmp_path, hub, use, "go") == ([], {"unresolved"})


def test_a_caller_that_passes_none_leaves_the_written_type(tmp_path: Path):
    """`owner: Owner | None = None` and the only caller read leaves the default: a call on it
    runs for an `Owner` alone, so the written type names its method, kept on `self` too."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class Owner:\n"
            "    def told(self):\n"
            "        return 1\n"
            "class Repo:\n"
            "    def __init__(self, owner: Owner | None = None):\n"
            "        self.owner = owner\n"
            "    def run(self):\n"
            "        if self.owner is not None:\n"
            "            self.owner.told()\n"
            "def make():\n"
            "    return Repo()\n",
        },
    )
    site = _site(workspace, "app/a/Repo#run(sig_dd69782a).", "told")
    assert {(row["owner"], row["evidence"]) for row in _bound(workspace, site)} == {
        ("app/a/Owner#", "declared"),
    }
    workspace.close()


def test_a_parameter_of_a_class_with_none_below_it_is_one_answer_for_every_caller(tmp_path: Path):
    """`hub: Hub`, which no class is below: no caller can say more, so none is followed."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class Part:\n"
            "    def go(self):\n"
            "        return 1\n"
            "class Hub:\n"
            "    def __init__(self):\n"
            "        self.part = Part()\n"
            "def use(hub: Hub):\n"
            "    hub.part.go()\n"
            "def one():\n"
            "    use(Hub())\n"
            "def two():\n"
            "    use(Hub())\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/a#use(sig_dd69782a).", "go"))
    assert [row["owner"] for row in rows] == ["app/a/Part#"]
    workspace.close()


def test_none_handed_to_a_parameter_whose_type_holds_none_of_it_is_the_written_type(tmp_path: Path):
    """`def use(hub: Base)` given `self.hub`, written `Base | None` and checked before the call:
    the type of `use`'s parameter holds no `None`, as a written return (ruling R21)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class Base:\n"
            "    def go(self):\n"
            "        return 1\n"
            "class Sub(Base):\n"
            "    pass\n"
            "class Keeper:\n"
            "    def __init__(self, hub: Base | None = None):\n"
            "        self.hub = hub\n"
            "    def run(self):\n"
            "        if self.hub:\n"
            "            use(self.hub)\n"
            "def use(hub: Base):\n"
            "    kept = hub\n"
            "    kept.go()\n"
            "    held(hub)\n"
            "def held(any_one):\n"
            "    any_one.go()\n"
            "def none():\n"
            "    Keeper().run()\n"
            "def sub():\n"
            "    Keeper(Sub()).run()\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/a#held(sig_dd69782a).", "go"))
    assert None not in {row["owner"] for row in rows}
    assert "app/a/Sub#" in {row["owner"] for row in rows}
    workspace.close()


def test_a_caller_says_the_type_argument_a_parameter_leaves_open(tmp_path: Path):
    """`hub: Hub[T]`: no class is below `Hub`, but only the caller says what `T` is."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "from typing import Generic, TypeVar\n"
            'T = TypeVar("T")\n'
            "class Part:\n"
            "    def go(self):\n"
            "        return 1\n"
            "class Hub(Generic[T]):\n"
            "    def __init__(self, held: T):\n"
            "        self.held = held\n"
            "class User(Generic[T]):\n"
            "    def __init__(self, hub: Hub[T]):\n"
            "        hub.held.go()\n"
            "def one(hub: Hub[Part]):\n"
            "    User(hub)\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/a/User#<init>(sig_dd69782a).", "go"))
    assert [row["owner"] for row in rows] == ["app/a/Part#"]
    workspace.close()


_GENERIC = """
from typing import Generic, TypeVar
T = TypeVar("T")
class Hub(Generic[T]):
    def __init__(self):
        self.held: T = None
    def fill(self):
        self.held = self.fetch()
    def fetch(self):
        raise NotImplementedError
class First(Hub[One]):
    def keep(self):
        self.kept = One()
    def fetch(self):
        return One()
class Second(Hub[Two]):
    def keep(self):
        self.kept = Two()
    def fetch(self):
        return Two()
class Third(Second):
    def fetch(self):
        return Two()
"""


@pytest.mark.parametrize("read", ["held", "kept"])
def test_an_attribute_is_read_for_the_class_of_its_object_alone(tmp_path: Path, read: str):
    """`hub: First`: what `Second`, another class below `Hub`, puts in the attribute is on no
    object `hub` can be, whether `Hub` writes the attribute's type (`held: T`) or not."""
    use = f"from app.b import First\ndef f(hub: First):\n    hub.{read}.go()\n"
    assert _owners(tmp_path, _GENERIC, use, "go")[0] == [_ONE]


def test_the_arguments_of_a_written_generic_type_fill_its_attribute(tmp_path: Path):
    use = "from app.b import Hub\nfrom app.a import Two\ndef f(hub: Hub[Two]):\n    hub.held.go()\n"
    assert _owners(tmp_path, _GENERIC, use, "go")[0] == [_TWO]


_FETCHED = """
class Hub:
    def fill(self):
        self.held = self.fetch()
    async def refresh(self):
        self.later = await self.load()
    def fetch(self):
        raise NotImplementedError
    async def load(self):
        raise NotImplementedError
    def push(self, value):
        self.pushed = value
    @property
    def ready(self):
        return self.held
    def current(self):
        return self.ready
class First(Hub):
    def fetch(self):
        return One()
    async def load(self):
        return One()
    def use(self):
        self.held.go()
    def use_later(self):
        self.later.go()
    def give(self):
        self.push(One())
    def use_pushed(self):
        self.pushed.go()
    def use_ready(self):
        self.ready.go()
    def use_current(self):
        self.current().go()
class Below(First):
    pass
class Second(Hub):
    def __init__(self):
        def on_event():
            self.push(Two())
        on_event()
    def fetch(self):
        return Two()
    async def load(self):
        return Two()
    def give(self):
        self.push(Two())
"""


@pytest.mark.parametrize("use", ["use", "use_later", "use_pushed", "use_ready", "use_current"])
def test_a_base_class_write_is_read_for_the_readers_object(tmp_path: Path, use: str):
    """`Hub.fill` writes what `self.fetch()` gives, and on a `First` that is `First.fetch`: what
    `Second.fetch` gives, or `Second` passes to `self.push(...)`, is on no object `First` reads,
    itself or through a method of `Hub` (`self.ready`, `self.current()`)."""
    caller = f"app/b/First#{use}(sig_dd69782a)."
    assert _owners(tmp_path, _FETCHED, "", "go", caller) == ([_ONE], {"resolved"})


def test_a_write_on_an_object_of_another_class_is_not_read(tmp_path: Path):
    """`second.push(Two())` says its object is a `Second`: no `First` holds what it gives."""
    use = "from app.a import Two\nfrom app.b import Second\ndef f(second: Second):\n    second.push(Two())\n"
    caller = "app/b/First#use_pushed(sig_dd69782a)."
    assert _owners(tmp_path, _FETCHED, use, "go", caller) == ([_ONE], {"resolved"})


def test_a_base_class_method_is_read_for_the_object_it_is_called_on(tmp_path: Path):
    use = "from app.b import First\ndef f(first: First):\n    first.current().go()\n"
    assert _owners(tmp_path, _FETCHED, use, "go")[0] == [_ONE]


def test_a_read_through_the_base_class_takes_what_each_class_gives(tmp_path: Path):
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.held.go()\n"
    assert _owners(tmp_path, _FETCHED, use, "go")[0] == [_ONE, _TWO]


_NAMED_PARENT = """
from app.a import One, Two
class Hub:
    def __init__(self, held):
        self.held = held
    def fill(self, late):
        self.late = late
class First(Hub):
    def __init__(self):
        super().__init__(One())
        super().fill(One())
    def use(self):
        self.held.go()
    def use_late(self):
        self.late.go()
class Second(Hub):
    def __init__(self):
        Hub.__init__(self, Two())
        Hub.fill(self, Two())
"""


@pytest.mark.parametrize("use", ["use", "use_late"])
def test_a_call_that_hands_self_to_a_parents_method_is_on_the_methods_own_object(
    tmp_path: Path, use: str
):
    """`Hub.__init__(self, Two())` in `Second` runs on a `Second`, as `super().__init__(...)`
    does: no `First` holds the `Two`."""
    caller = f"app/b/First#{use}(sig_dd69782a)."
    assert _owners(tmp_path, _NAMED_PARENT, "", "go", caller) == ([_ONE], {"resolved"})


@pytest.mark.parametrize(
    ("call", "owners"),
    [
        ("Hub.go(self)", ["app/b/Hub#"]),
        ("Hub.go(self, 1)", ["app/b/Hub#"]),
        ("super().go()", ["app/b/Beside#", "app/b/Hub#"]),
    ],
)
def test_a_parent_named_by_its_class_runs_its_own_method_whatever_stands_beside_it(
    tmp_path: Path, call: str, owners: list[str]
):
    """In a `Both`, `super().go()` of `Child` runs `Beside`'s method; `Hub.go(self)` runs `Hub`'s
    on every object, also where `Hub` is the first parent, as `super()` names it."""
    hub = (
        "class Hub:\n    def go(self, at=0): ...\n"
        f"class Child(Hub):\n    def go(self, at=0):\n        {call}\n"
        "class Beside(Hub):\n    def go(self, at=0): ...\n"
        "class Both(Child, Beside): ...\n"
    )
    assert _owners(tmp_path, hub, "", "go", "app/b/Child#go(sig_dd69782a).")[0] == owners


_NARROWED = """
from app.a import One
class Told:
    name: str
class Kind(Told):
    held: One
class Hub:
    told: Told
    def __init__(self, told: Told):
        self.told = told
class First(Hub):
    told: Kind
    def use(self):
        self.told.held.go()
class Below(First):
    def use_below(self):
        self.told.held.go()
def make(told: Told):
    First(told)
    Below(told)
"""


@pytest.mark.parametrize("caller", ["First#use", "Below#use_below"])
def test_the_type_a_class_writes_for_an_attribute_replaces_its_parents(tmp_path: Path, caller: str):
    """`told: Kind` in the body of `First` says what a `First` holds; the constructor of `Hub`,
    which writes it, is written for every `Hub`."""
    symbol = f"app/b/{caller}(sig_dd69782a)."
    assert _owners(tmp_path, _NARROWED, "", "go", symbol) == ([_ONE], {"resolved"})
    assert _owners(tmp_path / "read", _NARROWED, "", "held", symbol) == (
        ["app/b/Kind#"],
        {"resolved"},
    )


_PARENT_READ = """
from app.a import One, Two
class Hub:
    shared = One()
    @property
    def held(self):
        return One()
class First(Hub):
    shared = Two()
    @property
    def held(self):
        return Two()
    def use(self):
        super().held.go()
    def use_shared(self):
        super().shared.go()
"""


@pytest.mark.parametrize("use", ["use", "use_shared"])
def test_an_attribute_read_on_super_is_the_parents(tmp_path: Path, use: str):
    caller = f"app/b/First#{use}(sig_dd69782a)."
    assert _owners(tmp_path, _PARENT_READ, "", "go", caller) == ([_ONE], {"resolved"})


def test_a_property_read_on_super_runs_the_parents_getter(tmp_path: Path):
    caller = "app/b/First#use(sig_dd69782a)."
    owners = _owners(tmp_path, _PARENT_READ, "", "held", caller)
    assert owners == (["app/b/Hub#"], {"resolved"})


_LACKING = """
from app.a import One, Two
class Told:
    name: str
class Kind(Told):
    turn: One
class Left:
    def left(self): ...
class Right:
    def __init__(self):
        self.at = One()
    def right(self): ...
class Any:
    def __getattr__(self, name): ...
def pick(which) -> Told: ...
"""


@pytest.mark.parametrize(
    ("use", "name", "found"),
    [
        ("def f(told: Told):\n    told.turn\n", "turn", ([], {"unresolved"})),
        ("def f(told: Told):\n    told.turn()\n", "turn", ([], {"unresolved"})),
        ("def f(one: Right):\n    one.at\n", "at", (["app/b/Right#"], {"resolved"})),
        ("def f(one: Left | Right):\n    one.right()\n", "right", (["app/b/Right#"], {"resolved"})),
        ("def f(one: Left | Right):\n    one.at\n", "at", (["app/b/Right#"], {"resolved"})),
        ("def f(one: str | Right):\n    one.at\n", "at", (["app/b/Right#"], {"resolved"})),
        ("def f(one: Any):\n    one.at\n", "at", (["app/b/Any#"], {"resolved"})),
    ],
)
def test_a_class_that_has_no_such_member_is_no_target(
    tmp_path: Path, use: str, name: str, found: tuple[list[str], set[str]]
):
    """Every class of its lookup order was read and none has the member: the code never runs
    that line on an object of it."""
    uses = f"from app.b import Any, Left, Right, Told\n{use}"
    assert _owners(tmp_path, _LACKING, uses, name) == found


_WRITTEN_OUTSIDE = """
from app.a import One, Two
class Hub:
    def __init__(self):
        self.held = One()
    def use(self):
        self.held.go()
class Holder:
    hub: Hub
"""


@pytest.mark.parametrize(
    "write",
    [
        "def swap(hub: Hub):\n    hub.held = Two()\n",
        "def swap(hub: Hub, late):\n    hub.held = late\ndef run(hub: Hub):\n    swap(hub, Two())\n",
        "def swap():\n    hub = Hub()\n    hub.held = Two()\n",
        "def swap(holder: Holder):\n    holder.hub.held = Two()\n",
        "class Own(Holder):\n    def swap(self, late):\n        self.hub.held = late\ndef run(own: Own):\n    own.swap(Two())\n",
        "class Other:\n    def swap(self, hub: Hub):\n        hub.held = Two()\n",
    ],
)
@pytest.mark.parametrize("caller", ["app/b/Hub#use(sig_dd69782a).", _F])
def test_a_write_on_an_object_from_outside_its_class_is_a_write(
    tmp_path: Path, write: str, caller: str
):
    use = f"from app.a import Two\nfrom app.b import Holder, Hub\n{write}def f(hub: Hub):\n    hub.held.go()\n"
    assert _owners(tmp_path, _WRITTEN_OUTSIDE, use, "go", caller) == ([_ONE, _TWO], {"narrowed"})


_MIXED = """
from app.a import One, Two
class Hub:
    @property
    def held(self):
        return One()
    plain = One()
    def use(self):
        self.held.go()
    def use_plain(self):
        self.plain.go()
class Low(Hub):
    held = Two()
    @property
    def plain(self) -> Two:
        return Two()
class Noted(Hub):
    held: One
"""


@pytest.mark.parametrize("caller", ["app/b/Hub#use(sig_dd69782a).", _F])
def test_a_property_one_class_writes_as_an_attribute_is_each_of_them(tmp_path: Path, caller: str):
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.held.go()\n"
    assert _owners(tmp_path, _MIXED, use, "go", caller) == ([_ONE, _TWO], {"narrowed"})


@pytest.mark.parametrize("caller", ["app/b/Hub#use_plain(sig_dd69782a).", _F])
def test_an_attribute_one_class_writes_as_a_property_is_each_of_them(tmp_path: Path, caller: str):
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.plain.go()\n"
    assert _owners(tmp_path, _MIXED, use, "go", caller) == ([_ONE, _TWO], {"narrowed"})


_BESIDE = """
from app.a import One, Two
class Hub:
    def make(self):
        return One()
    @property
    def held(self):
        return One()
    def use(self):
        self.make().go()
    def use_held(self):
        self.held.go()
class Mixin:
    def make(self):
        return Two()
    @property
    def held(self):
        return Two()
class Both(Mixin, Hub):
    pass
"""


@pytest.mark.parametrize("use", ["use", "use_held"])
def test_a_method_a_parent_beside_the_class_overrides_is_each_of_them(tmp_path: Path, use: str):
    """A `Both` runs `Mixin.make`, which comes before `Hub.make` in its lookup order."""
    caller = f"app/b/Hub#{use}(sig_dd69782a)."
    assert _owners(tmp_path, _BESIDE, "", "go", caller) == ([_ONE, _TWO], {"narrowed"})


def test_a_class_named_in_a_class_is_a_member_of_it(tmp_path: Path):
    hub = "class Hub:\n    class Part:\n        def go(self): ...\n    def use(self):\n        self.Part()\n"
    caller = "app/b/Hub#use(sig_dd69782a)."
    assert _owners(tmp_path, hub, "", "Part", caller)[1] == {"resolved"}


def _reached(tmp_path: Path, hub: str, name: str, caller: str) -> list[tuple[str, str | None]]:
    """The class each edge of the call `name` in `caller` names, and the class of the body it
    reaches."""
    files = {"a.py": _A, "b.py": f"from app.a import One, Two, Reg\n{hub}", "c.py": ""}
    workspace = _resolved(tmp_path, files)
    edges = _edges(workspace, _site(workspace, caller, name))
    workspace.close()
    reached = [
        (
            "" if row["target"] is None else str(owner_of(bare_descriptor(str(row["target"])))),
            None if row["callee"] is None else owner_of(bare_descriptor(str(row["callee"]))),
        )
        for row in edges
    ]
    return sorted(reached, key=str)


_NEXT = """
class Base:
    def fill(self):
        return One()
class Other:
    def fill(self):
        return Two()
class Mixin:
    def fill(self):
        return super().fill()
    def plain(self):
        self.make()
class Named(Base, Other):
    def fill(self):
        return Other.fill(self)
class Both(Mixin, Base):
    def make(self): ...
def f(both: Both):
    both.fill().go()
"""
_MIXIN = "app/b/Mixin#fill(sig_dd69782a)."


def test_super_in_a_mixin_runs_the_next_class_of_each_class_below(tmp_path: Path):
    """`Mixin` has no parent: its `super()` is what stands after it in the order of `Both`."""
    base = ("app/b/Base#", "app/b/Base#")
    assert _reached(tmp_path, _NEXT, "fill", _MIXIN) == [base]
    second = f"{_NEXT}class Third(Mixin, Other): ...\nclass Last(Named, Mixin, Other): ...\n"
    assert _reached(tmp_path, second, "fill", _MIXIN) == [base, ("app/b/Other#", "app/b/Other#")]


def test_super_runs_the_second_parent_where_the_first_lacks_the_method(tmp_path: Path):
    """In `Low` itself too: `Plain` has no `fill`, so `Base`'s runs, and never `Plain`'s."""
    low = (
        f"{_NEXT}class Plain: ...\nclass Low(Plain, Base):\n"
        "    def fill(self):\n        return super().fill()\n"
    )
    assert _reached(tmp_path, low, "fill", "app/b/Low#fill(sig_dd69782a).") == [
        ("app/b/Base#", "app/b/Base#")
    ]


def test_a_written_type_below_a_property_is_the_type(tmp_path: Path):
    """`class AuthenticatedRequest(Request): user: User`, over the parent's `user` property."""
    code = (
        "from typing import TYPE_CHECKING\n"
        "class Request:\n    @property\n    def user(self):\n        return Two()\n"
        "if TYPE_CHECKING:\n    class Known(Request):\n        user: One\n"
        "def f(request: Known):\n    request.user.go()\n"
    )
    assert _owners(tmp_path, code, "", "go", "app/b#f(sig_dd69782a).") == ([_ONE], {"resolved"})


def test_a_property_below_an_attribute_is_what_it_is_written_to_return(tmp_path: Path):
    """`class LazyState(State)` fills `attributes` in the body of its property, over the parent's
    `attributes: ReadOnlyDict`. A property with no written type there is what the parent writes,
    and no body is read: in Home Assistant each read of `state.attributes` read ten such bodies
    again, to the walk's budget."""
    code = (
        "class Third(Two): ...\n"
        "class State:\n    held: One\n    def __init__(self):\n        self.held = One()\n"
        "class Lazy(State):\n    @property\n    def held(self) -> Two:\n        return Third()\n"
        "class Four:\n    def go(self): ...\n"
        "class Bare(State):\n    @property\n    def held(self):\n        return Four()\n"
    )
    use = "from app.b import State\ndef f(state):\n    state.held.go()\ndef g():\n    f(State())\n"
    found = _owners(tmp_path, code, use, "go")
    assert found == ([_ONE, _TWO], {"narrowed"})


@pytest.mark.parametrize(("sub", "paths"), [("", 1), ("class Sub(Reg): ...\n", 3)])
def test_a_value_that_says_no_more_than_the_written_type_is_that_type_once(
    tmp_path: Path, sub: str, paths: int
):
    """`hass: HomeAssistant`, which Home Assistant sets in 80 ways: the ways multiply through
    each later call, past the path cap. A written type with a class below it keeps a value of
    exactly the class apart: that one runs no method of the class below."""
    files = {
        "a.py": f"{_A}{sub}",
        "b.py": "from app.a import Reg\nclass Flow:\n    reg: Reg\n"
        "    def __init__(self, reg):\n        self.reg = reg\n"
        "    def held(self):\n        return self.reg\n",
        "c.py": "from app.a import Reg\nfrom app.b import Flow\n"
        "class Low(Flow):\n    def f(self):\n        self.held().add()\n"
        "def g(given: Reg):\n    Low(Reg())\n    Low(Reg())\n    Low(given)\n",
    }
    workspace = _resolved(tmp_path, files)
    bound = _bound(workspace, _site(workspace, "app/c/Low#f(sig_dd69782a).", "add"))
    workspace.close()
    assert {bare_descriptor(str(row["owner"])) for row in bound} == {_REG}
    assert len({str(row["path_id"]) for row in bound}) == paths


@pytest.mark.parametrize(
    ("written", "owner"), [("One", _ONE), ("Goes", _TWO), ("Base", "app/b/Below#")]
)
def test_a_written_type_with_no_class_below_it_is_the_type_whatever_is_assigned(
    tmp_path: Path, written: str, owner: str
):
    """`self.data: Data`, which each of Home Assistant's coordinators writes: no value says more
    than `Data`, so none is followed. A `Protocol` and a class with one below it are said more of."""
    hub = (
        "from typing import Protocol\nclass Goes(Protocol):\n    def go(self): ...\n"
        "class Base:\n    def go(self): return 1\nclass Below(Base):\n    def go(self): return 2\n"
        f"class Hub:\n    def __init__(self):\n        self.x: {written} = "
        f"{'Below' if written == 'Base' else 'Two'}()\n"
        "    def f(self):\n        self.x.go()\n"
    )
    assert _owners(tmp_path, hub, "", "go", "app/b/Hub#f(sig_dd69782a).")[0] == [owner]


def test_a_value_a_test_narrows_is_not_written_to_another_object_as_its_whole_type(tmp_path: Path):
    """weblate: `if isinstance(obj, Component): translation.component = obj`, `obj` one of five
    classes. The write has no key for the class the test gives, so it names none."""
    hub = (
        "class Hub:\n    def __init__(self):\n        self.x = None\n"
        "    def f(self):\n        self.x.go()\n"
        "def bind(given: One | Two, hub: Hub):\n"
        "    if isinstance(given, One):\n        hub.x = given\n"
    )
    assert _TWO not in _owners(tmp_path, hub, "", "go", "app/b/Hub#f(sig_dd69782a).")[0]


def test_a_subclasss_written_type_is_no_type_of_an_object_of_the_parent(tmp_path: Path):
    hub = (
        "class Base:\n    def go(self): return 1\nclass Low(Base):\n    def go(self): return 2\n"
        "class Hub:\n    def __init__(self, given: Base):\n        self.x = given\n"
        "    def f(self):\n        self.x.go()\n"
        "class Sub(Hub):\n    x: Low\n"
    )
    found = _owners(tmp_path, hub, "", "go", "app/b/Hub#f(sig_dd69782a).")[0]
    assert "app/b/Base#" in found


def test_what_super_in_a_mixin_gives_is_what_the_next_class_gives(tmp_path: Path):
    assert _reached(tmp_path, _NEXT, "go", "app/b#f(sig_dd69782a).") == [(_ONE, _ONE)]


def test_a_parent_a_method_names_is_the_one_that_runs(tmp_path: Path):
    named = _reached(tmp_path, _NEXT, "fill", "app/b/Named#fill(sig_dd69782a).")
    assert named == [("app/b/Other#", "app/b/Other#")]


def test_a_method_only_a_class_below_has_is_the_target_of_a_call_on_self(tmp_path: Path):
    both = ("app/b/Both#", "app/b/Both#")
    assert _reached(tmp_path, _NEXT, "make", "app/b/Mixin#plain(sig_dd69782a).") == [both]


def test_a_class_taken_as_a_value_does_not_fill_a_parent_beside_it(tmp_path: Path):
    """`entity_cls: type[Entity]` called as `entity_cls(hass)` is no write of the `coordinator`
    that `CoordinatorEntity`, a parent beside `Entity`, takes in its own constructor."""
    code = (
        "class Entity:\n    def __init__(self, hub=None): ...\n"
        "class Coordinated:\n    def __init__(self, held):\n        self.held = held\n"
        "    def use(self):\n        self.held.go()\n"
        "class Sensor(Coordinated, Entity): ...\n"
        "def make():\n    return Sensor(One())\n"
        "def fill(kind: type[Entity]):\n    return kind(Two())\n"
    )
    use = "app/b/Coordinated#use(sig_dd69782a)."
    assert _owners(tmp_path, code, "", "go", use)[0] == [_ONE]


def test_a_library_method_a_class_below_overrides_is_both(tmp_path: Path):
    hub = (
        "import threading\n"
        "class Worker(threading.Thread):\n    def launch(self):\n        self.run()\n"
        "class Low(Worker):\n    def run(self): ...\n"
    )
    assert _reached(tmp_path, hub, "run", "app/b/Worker#launch(sig_dd69782a).") == [
        ("app/b/Worker#", "app/b/Low#"),
        ("app/b/Worker#", None),
    ]


_HELD = """
from typing import Generic, TypeVar
T = TypeVar('T')
class Holder(Generic[T]):
    def __init__(self, data: T):
        self.data = data
class OneHolder(Holder[One]): ...
class TwoHolder(Holder[Two]): ...
def fill():
    return Holder(One()), Holder(Two()), OneHolder(One()), TwoHolder(Two())
"""


@pytest.mark.parametrize("written", ["Holder[One]", "OneHolder"])
def test_the_type_an_object_states_for_a_parameter_is_its_attributes_whoever_else_fills_one(
    tmp_path: Path, written: str
):
    use = (
        f"from app.a import One\nfrom app.b import Holder, OneHolder\n"
        f"def f(h: {written}):\n    h.data.go()\n"
        f"class Reader:\n    def __init__(self, h: {written}):\n        self.data = h.data\n"
        "    def use(self):\n        self.data.go()\n"
    )
    assert _owners(tmp_path, _HELD, use, "go") == ([_ONE], {"resolved"})
    reader = "app/c/Reader#use(sig_dd69782a)."
    assert _owners(tmp_path / "2", _HELD, use, "go", reader) == ([_ONE], {"resolved"})


def test_a_type_variable_the_subclass_fills_is_not_what_another_object_is_given(tmp_path: Path):
    library = "class Reading:\n    def go(self): ...\nclass Part(Reading): ...\n"
    use = (
        "from shelf import Reading\nfrom app.a import Two\nfrom app.b import Base\n"
        "class First(Base[Reading]):\n    def f(self):\n        self.data.go()\n"
        "class Second(Base[Two]): ...\n"
        "def fill(second: Second):\n    second.put(Two())\n"
        "def fill_any(base: Base):\n    base.put(Two())\n"
    )
    reader = "app/c/First#f(sig_dd69782a)."
    found = _owners(tmp_path, _BASE, use, "go", reader, library=library)
    assert found == (["shelf/Reading#"], {"resolved"})


@pytest.mark.parametrize("parent", ["Middle", "Middle[Any]"])
def test_a_type_variable_the_subclass_leaves_open_keeps_what_objects_are_given(
    tmp_path: Path, parent: str
):
    use = (
        "from typing import Any\n"
        "class Format:\n    def go(self): ...\n"
        "class LowFormat(Format):\n    def go(self): ...\n"
        "class Unit[F: Format]:\n    parent: F\n"
        "    def __init__(self, parent: Format):\n        self.parent = parent\n"
        "class Middle[F: LowFormat](Unit[F]): ...\n"
        f"class First({parent}):\n    def f(self):\n        self.parent.go()\n"
        "def fill():\n    First(LowFormat())\n"
    )
    reader = "app/c/First#f(sig_dd69782a)."
    assert "app/c/LowFormat#" in _owners(tmp_path, "", use, "go", reader)[0]


_SHARED = (
    "class Info:\n    def go(self): ...\n"
    "class Other:\n    def go(self): ...\n"
    "class Hub[D]:\n"
    "    def __init__(self):\n        self.data: D = None  # type: ignore[assignment]\n"
    "    def put(self, data: D):\n        self.data = data\n"
    "class OtherHub(Hub[Other]): ...\n"
    "def fill(hub: OtherHub):\n    hub.put(Other())\n"
    "def fill_any(hub):\n    Hub().put(Other())\n"
)


@pytest.mark.parametrize("name", ["D", "E"])
def test_a_generic_class_between_gives_the_type_its_object_states(tmp_path: Path, name: str):
    use = (
        "from app.b import Hub, Info\n"
        "class Held:\n    one: Mine[Info]\n    two: Mine[Info] | None\n"
        f"class Mine[{name}](Hub[{name}]): ...\n"
        "def f(held: Held):\n    info = held.one.data\n    info.go()\n"
    )
    assert _owners(tmp_path, _SHARED, use, "go") == (["app/b/Info#"], {"resolved"})


@pytest.mark.parametrize("parent", ["Hub[Info]", "Middle[Info]"])
def test_a_class_below_that_fills_a_variable_with_another_type_is_not_the_object(
    tmp_path: Path, parent: str
):
    use = (
        "from app.b import Hub, Info, Other\n"
        "class Middle[M](Hub[M]): ...\n"
        "class Low(Middle[Other]):\n"
        "    def __init__(self):\n        self.data: Other = Other()\n"
        "class Plain(Middle):\n"
        "    def __init__(self):\n        self.data: Info = Info()\n"
        f"def f(hub: {parent}):\n    hub.data.go()\n"
    )
    assert _owners(tmp_path, _SHARED, use, "go") == (["app/b/Info#"], {"resolved"})


@pytest.mark.parametrize(
    ("own", "expected"), [("", []), ("    def g(self):\n        self.data = One()\n", [_ONE])]
)
def test_a_filled_type_no_class_is_read_of_takes_no_value_of_another_object(
    tmp_path: Path, own: str, expected: list[str]
):
    library = "def make(): ...\nclass Read: ...\nclass Unread(make()):\n    def go(self): ...\n"
    use = (
        "from shelf import Read, Unread\nfrom app.a import One, Two\nfrom app.b import Base\n"
        "read = Read()\n"
        f"class First(Base[Unread]):\n    def f(self):\n        self.data.go()\n{own}"
        "class Second(Base[Two]): ...\n"
        "def fill(second: Second):\n    second.put(Two())\n"
        "def fill_any(base: Base):\n    base.put(Two())\n"
    )
    reader = "app/c/First#f(sig_dd69782a)."
    assert _owners(tmp_path, _BASE, use, "go", reader, library=library)[0] == expected


def test_what_the_subclass_itself_assigns_says_more_than_the_type_it_fills(tmp_path: Path):
    library = "class Reading:\n    def go(self): ...\nclass Part(Reading): ...\n"
    use = (
        "from shelf import Part, Reading\nfrom app.a import Two\nfrom app.b import Base\n"
        "class First(Base[Reading]):\n    def f(self):\n        self.data = Part()\n"
        "    def g(self):\n        self.data.go()\n"
        "def fill_any(base: Base):\n    base.put(Two())\n"
    )
    reader = "app/c/First#g(sig_dd69782a)."
    assert _owners(tmp_path, _BASE, use, "go", reader, library=library)[0] == ["shelf/Part#"]


def test_an_attribute_of_the_class_written_with_self_holds_what_the_class_assigns(tmp_path: Path):
    library = (
        "from typing import ClassVar, Generic, Self, TypeVar\nT = TypeVar('T')\n"
        "class Store(Generic[T]):\n    def go(self): ...\n"
        "class Row:\n    rows: ClassVar[Store[Self]]\n"
    )
    use = (
        "from shelf import Row, Store\n"
        "class Mine(Store['Item']):\n    def mine(self): ...\n"
        "class Item(Row):\n    rows = Mine()\n"
        "def f():\n    Item.rows.mine()\n"
    )
    assert _owners(tmp_path, "", use, "mine", library=library)[0] == ["app/c/Mine#"]


_ITEMS = """
from typing import NamedTuple, TypedDict
class Row:
    def __getitem__(self, key): ...
class LowRow(Row): ...
class NoRow:
    def go(self): ...
class Any_(NoRow):
    def __getattr__(self, name): ...
class Typed(TypedDict):
    a: int
class Named(NamedTuple):
    a: int
class Mine(dict): ...
"""


@pytest.mark.parametrize(
    ("held", "classes"),
    [
        ("Row | Thread", ["app/b/Row#"]),
        ("Row | Shelf", ["app/b/Row#"]),
        ("Row | LowShelf", ["app/b/Row#"]),
        ("Row | Rack", ["app/b/Row#", "shelf/Rack#"]),
        ("Bare", ["shelf/Bare#"]),
        ("Row | NoRow", ["app/b/Row#"]),
        ("Row | Any_", ["app/b/Row#"]),
        ("LowRow", ["app/b/LowRow#"]),
        ("Typed", ["app/b/Typed#"]),
        ("Named", ["app/b/Named#"]),
        ("Mine", ["app/b/Mine#"]),
        ("dict[str, One]", ["builtins/dict#"]),
        ("Shelf", []),
    ],
)
def test_an_item_read_runs_on_a_class_that_has_items_alone(
    tmp_path: Path, held: str, classes: list[str]
):
    library = (
        "from unknown import Hidden\n"
        "class Shelf:\n    def __getattr__(self, name): ...\n    def go(self): ...\n"
        "class LowShelf(Shelf): ...\n"
        "class Rack:\n    def __getitem__(self, key): ...\n"
        "class Bare(Hidden): ...\n"
    )
    use = (
        "from threading import Thread\nfrom shelf import Bare, LowShelf, Rack, Shelf\n"
        "from app.a import One\n"
        f"from app.b import Any_, LowRow, Mine, Named, NoRow, Row, Typed\nclass Holder:\n    rows: {held}\n"
        "def f(h: Holder):\n    h.rows['a']\n"
    )
    assert _owners(tmp_path, _ITEMS, use, "__getitem__", library=library)[0] == classes


_CLASS_VALUE = """
from app.a import One, Two
class Base:
    @classmethod
    def make(cls):
        return One()
class Low:
    @classmethod
    def make(cls):
        return Two()
class Reg:
    kind = Base
    def __init__(self, kind=None):
        if kind:
            self.kind = kind
    def use(self):
        self.kind.make().go()
class Plain:
    kind = Base
    def use(self):
        self.kind.make().go()
class Below(Plain):
    kind = Low
"""


@pytest.mark.parametrize("owner", ["Reg", "Plain"])
def test_a_class_an_attribute_holds_is_the_owner_of_a_call_on_it(tmp_path: Path, owner: str):
    """`form_class = OrderForm`: the class body's value, and what a constructor or a class below
    writes over it."""
    use = "from app.b import Low, Reg\ndef run():\n    Reg()\n    Reg(Low)\n"
    caller = f"app/b/{owner}#use(sig_dd69782a)."
    both = (["app/b/Base#", "app/b/Low#"], {"narrowed"})
    assert _owners(tmp_path, _CLASS_VALUE, use, "make", caller) == both


@pytest.mark.parametrize(
    ("read", "owners"),
    [
        ("x.nick", []),
        ("x.name", ["shelf/Base#", "shelf/Guest#"]),
        ("x.set_by_the_library", ["shelf/Base#", "shelf/Guest#"]),
        ("x.set_by_nothing", []),
    ],
)
def test_a_field_of_a_class_below_is_no_member_of_the_library_class(
    tmp_path: Path, read: str, owners: list[str]
):
    library = (
        "class Base:\n    name: str\n    def fill(self):\n        self.set_by_the_library = 1\n"
        "class Guest:\n    name: str\n    def out(self):\n        self.set_by_the_library = 1\n"
        "Either = Base | Guest\n"
    )
    use = (
        "from shelf import Base, Either\nclass User(Base):\n    nick = str()\n"
        f"def f(x: Either):\n    {read}\n"
    )
    assert _owners(tmp_path, "", use, read[2:], library=library)[0] == owners


def test_a_field_of_a_class_beside_it_says_nothing_of_the_library_class(tmp_path: Path):
    """The library sets `gross` on its object; `Line`, which only shares a parent with `Taxed`,
    has a field of that name."""
    library = (
        "class Base: ...\nclass Taxed(Base):\n    def __init__(self, v):\n        self.gross = v\n"
    )
    use = (
        "from shelf import Base, Taxed\nclass Line(Base):\n    gross = str()\n"
        "def f(x: Taxed):\n    x.gross\n"
    )
    assert _owners(tmp_path, "", use, "gross", library=library)[0] == ["shelf/Taxed#"]


def test_a_written_item_type_is_the_type_whatever_value_is_given(tmp_path: Path):
    """`self.kept: dict[str, One] = ones.data`: the parent class writes `data` as a
    `dict[str, D]`, and each of its subclasses fills `D` with its own class."""
    hub = (
        "from collections import UserDict\n"
        "class Base[D](UserDict[str, D]):\n    data: dict[str, D]\n"
        "class Ones(Base[One]): ...\nclass Twos(Base[Two]): ...\n"
        "class Hub:\n    kept: dict[str, One]\n"
        "    def load(self):\n        ones = Ones()\n        self.kept = ones.data\n"
        "    def one(self, key: str):\n        return self.kept.get(key)\n"
    )
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.one('a').go()\n"
    assert _owners(tmp_path, hub, use, "go")[0] == [_ONE]


@pytest.mark.parametrize(
    ("body", "owner"),
    [
        ("Of[One](One()).held.go()", _ONE),
        ("Of[One](load()).held.go()", _ONE),
        ("of = Of[One](load())\n    of.held.go()", _ONE),
        ("Of[Two](load()).held.go()", _TWO),
    ],
)
def test_an_object_made_with_type_arguments_holds_what_they_say(
    tmp_path: Path, body: str, owner: str
):
    """`held` is assigned a parameter written `T`: another object's `Two` is not this one's. A
    method's result on the same object is read so already (`Of[One](x).get()`)."""
    hub = (
        "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "class Of(Generic[T]):\n    def __init__(self, held: T):\n        self.held = held\n"
    )
    use = (
        "from app.a import One, Two\nfrom app.b import Of\nfrom lib import load\n"
        f"def f():\n    {body}\ndef other():\n    Of(One()).held\n    Of(Two()).held\n"
    )
    assert _owners(tmp_path, hub, use, "go") == ([owner], {"resolved"})


def test_a_field_written_from_a_typed_attribute_is_read_as_that_field(tmp_path: Path):
    """`self.kept = hub.kept` names the field of the other object: a reader of types ends there
    and never follows the read (weblate: 1.75 times the work, and 14 callers past the limits)."""
    hub = "class Hub:\n    kept: One\nclass Holder:\n    def __init__(self, hub: Hub):\n"
    hub += "        self.kept = hub.kept\n"
    workspace = _resolved(tmp_path, {"a.py": _A, "b.py": f"from app.a import One\n{hub}"})
    rules = workspace.once(dispatch_of).rules
    writes = read_field_writes(workspace, workspace.query("fields"), rules)
    workspace.close()
    ((_, entry),) = writes.constants["app/b/Holder#kept."]
    assert (entry["kind"], entry["symbol"]) == ("field", "app/b/Hub#kept.")
    assert entry["source"] is not None and "app/b/Holder#kept." not in writes.produced


@pytest.mark.parametrize(
    ("hub", "library"),
    [
        # The scanner knows the object's class from what a function is written to return.
        (
            (
                "class Hub:\n    reg = link('Reg')\n"
                "def make() -> Hub: ...\n"
                "def put():\n    made = make()\n    made.reg = Reg()\n"
            ),
            None,
        ),
        # No class declares the attribute: the store makes it.
        ("class Hub:\n    pass\ndef put(hub: Hub):\n    hub.reg = Reg()\n", None),
        # The class is a library's, known by its header, and the store is in its own code.
        (
            "from shelf import Shelf\nclass Hub(Shelf):\n    pass\n",
            (
                "from app.a import Reg\nclass Shelf:\n    reg = None\n"
                "    def copy(self) -> 'Shelf':\n"
                "        made = Shelf()\n        made.reg = Reg()\n        return made\n"
            ),
        ),
    ],
)
def test_a_store_from_outside_gives_the_attribute_its_type(
    tmp_path: Path, hub: str, library: str | None
):
    """`made.reg = Reg()` is the call of a setter on `made` (`made.setReg(new Reg())`)."""
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.copy()\n    hub.reg.add()\n"
    assert _owners(tmp_path, hub, use, "add", library=library)[0] == [_REG]


def test_an_attribute_only_a_store_makes_is_an_attribute_of_its_class(tmp_path: Path):
    """`hub.reg` names `Hub#reg` though its value is not known: the call index lists the read."""
    hub = "class Hub:\n    pass\ndef put(hub: Hub):\n    hub.reg = unknown()\n"
    use = "from app.b import Hub\ndef f(hub: Hub):\n    hub.reg\n"
    assert _owners(tmp_path, hub, use, "reg")[0] == ["app/b/Hub#"]
