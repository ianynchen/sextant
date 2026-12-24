"""The type of an attribute (spec 2026-12-23-python-attribute-types): what its class says it is,
by a written type, by a property, or by what the class assigns to it, for a read on the method's
own object (`self.reg`) and on any other (`hub.reg`)."""

from pathlib import Path

import pytest
from test_receiver_binding import _bound, _edges, _resolved, _site

from sextant.domain.symbols import bare_descriptor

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


def _owners(tmp_path: Path, hub: str, use: str, name: str, caller: str = _F):
    """The class each edge of the call `name` in `caller` names, and the call's resolution."""
    files = {"a.py": _A, "b.py": f"from app.a import One, Two, Reg\n{hub}", "c.py": use}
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


def test_a_call_of_an_attribute_that_holds_a_class_constructs_it(tmp_path: Path):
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
        (None, "syntax"),
        ("app/a/Owner#", "declared"),
    }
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
