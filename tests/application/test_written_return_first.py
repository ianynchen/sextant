"""The written type first, as Java (spec 2026-12-30-written-type-first): a call gives its written
return, its body is read only where that is not enough, and a type variable is its limit."""

from pathlib import Path

import pytest
from test_receiver_binding import _bound, _edges, _resolved, _site

from sextant.application.resolve.values import terms
from sextant.application.resolve.values.returns import Returns
from sextant.domain.symbols import bare_descriptor

_BASE = """
class Base:
    def go(self): ...
class Sub(Base):
    def go(self): ...
    def only_sub(self): ...
class Other:
    def stop(self): ...
"""
_F = "app/b#f(sig_dd69782a)."


def _on(tmp_path: Path, code: str, use: str, name: str) -> set[tuple]:
    """The class and the evidence of each path of the call `name`."""
    called = "shop" if "shop(" in use else "make"
    workspace = _resolved(
        tmp_path, {"a.py": _BASE + code, "b.py": f"from app.a import {called}\n{use}"}
    )
    rows = _bound(workspace, _site(workspace, _F, name))
    workspace.close()
    return {(row["owner"], row["evidence"]) for row in rows}


def test_a_call_is_on_the_written_return_not_on_what_the_body_makes(tmp_path: Path):
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _BASE + "def make() -> Base:\n    return Sub()\n",
            "b.py": "from app.a import make\ndef f():\n    make().go()\n",
        },
    )
    site = _site(workspace, _F, "go")
    assert [(r["owner"], r["evidence"]) for r in _bound(workspace, site)] == [
        ("app/a/Base#", "declared")
    ]
    # As a virtual call in Java: the written class, and each class below it that writes its own.
    assert {
        bare_descriptor(str(row["callee"])).split("#")[0] for row in _edges(workspace, site)
    } == {
        "app/a/Base",
        "app/a/Sub",
    }
    workspace.close()


def test_the_body_is_not_walked_where_the_written_return_is_enough(tmp_path: Path, monkeypatch):
    asked: list[str] = []
    typed_returns = Returns.typed_returns

    def counted(self, reached, site, callee, *args, **kwargs):
        asked.append(callee)
        return typed_returns(self, reached, site, callee, *args, **kwargs)

    monkeypatch.setattr(Returns, "typed_returns", counted)
    assert _on(
        tmp_path,
        "def make() -> Base:\n    return Sub()\n",
        "def f():\n    make().go()\n",
        "go",
    ) == {("app/a/Base#", "declared")}
    assert asked == []


@pytest.mark.parametrize(
    ("code", "use"),
    [
        ("def make() -> Base:\n    return Sub()\n", "def f():\n    make().only_sub()\n"),
        # The method is found on the walk, not named by the facts.
        (
            (
                "class Shop:\n    def make(self) -> Base:\n        return Sub()\n"
                "def shop():\n    return Shop()\n"
            ),
            "def f():\n    shop().make().only_sub()\n",
        ),
        # Nothing written: the body.
        ("def make():\n    return Sub()\n", "def f():\n    make().only_sub()\n"),
        ("def make() -> object:\n    return Sub()\n", "def f():\n    make().only_sub()\n"),
    ],
)
def test_the_body_says_what_the_written_return_does_not(tmp_path: Path, code: str, use: str):
    assert _on(tmp_path, code, use, "only_sub") == {("app/a/Sub#", "syntax")}


def test_a_call_found_on_the_walk_gives_its_written_return(tmp_path: Path):
    code = (
        "class Shop:\n    def make(self) -> Base:\n        return Sub()\n"
        "def shop():\n    return Shop()\n"
    )
    assert _on(tmp_path, code, "def f():\n    shop().make().go()\n", "go") == {
        ("app/a/Base#", "declared")
    }


def test_a_body_that_gives_a_class_without_the_method_says_nothing(tmp_path: Path):
    """Neither a `Base` nor an `Other` has `only_sub`: the written type stays the type."""
    code = "def make() -> Base:\n    return Other()\n"
    assert _on(tmp_path, code, "def f():\n    make().only_sub()\n", "only_sub") == {
        ("app/a/Base#", "declared")
    }


def test_a_class_that_answers_any_name_keeps_its_owner(tmp_path: Path):
    code = "class Proxy:\n    def __getattr__(self, name): ...\ndef make():\n    return Proxy()\n"
    assert _on(tmp_path, code, "def f():\n    make().whatever()\n", "whatever") == {
        ("app/a/Proxy#", "syntax")
    }


def test_a_function_that_returns_a_function_runs_that_function(tmp_path: Path):
    """`-> Callable[..., Base]` names no body: the function the body gives is the one that runs."""
    code = (
        "from typing import Callable\n"
        "def outer() -> Callable[[], Base]:\n"
        "    def inner() -> Base:\n        return Sub()\n"
        "    return inner\n"
    )
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _BASE + code,
            "b.py": "from app.a import outer\ndef f():\n    outer()().go()\n",
        },
    )
    called = _edges(workspace, _site(workspace, _F, "__call__"))
    gone = _edges(workspace, _site(workspace, _F, "go"))
    workspace.close()
    assert [("inner" in str(row["callee"])) for row in called] == [True]
    assert "app/a/Base#go" in {bare_descriptor(str(row["target"])).split("(")[0] for row in gone}


_LIMITS = """
from typing import Generic, TypeVar
class Named:
    def go(self): ...
class Item(Named):
    def go(self): ...
    def weigh(self): ...
T = TypeVar("T", bound=Item)
"""


def _own(tmp_path: Path, classes: str, name: str = "go") -> set[tuple]:
    """The classes the call `name` in `Box.f`, on what the method's own object holds, is on."""
    workspace = _resolved(tmp_path, {"a.py": _LIMITS + classes})
    site = _site(workspace, "app/a/Box#f(sig_dd69782a).", name)
    found = {bare_descriptor(str(row["owner"])) for row in _bound(workspace, site) if row["owner"]}
    workspace.close()
    return found


@pytest.mark.parametrize("head", ["Box[T: Item]", "Box(Generic[T])"])
@pytest.mark.parametrize(
    "body",
    [
        "    item: {t}\n    def f(self):\n        self.item.go()\n",
        (
            "    items: list[{t}]\n    def f(self):\n        for one in self.items:\n"
            "            one.go()\n"
        ),
        "    def get(self) -> {t}: ...\n    def f(self):\n        self.get().go()\n",
    ],
)
def test_a_type_variable_nothing_fills_is_its_limit(tmp_path: Path, head: str, body: str):
    assert _own(tmp_path, f"class {head}:\n{body.format(t='T')}") == {"app/a/Item#"}


def test_the_nearest_class_that_writes_a_limit_says_it(tmp_path: Path):
    classes = (
        "class Holder[N: Named]:\n    item: N\n"
        "class Box[I: Item](Holder[I]):\n    def f(self):\n        self.item.go()\n"
    )
    assert _own(tmp_path, classes) == {"app/a/Item#"}


def test_a_parent_written_with_no_arguments_has_its_own_limit(tmp_path: Path):
    classes = (
        "class Holder[N: Named]:\n    item: N\n"
        "class Box(Holder):\n    def f(self):\n        self.item.go()\n"
    )
    assert _own(tmp_path, classes) == {"app/a/Named#"}


def test_what_a_class_fills_answers_before_the_limit(tmp_path: Path):
    classes = (
        "class Holder[N: Named]:\n    item: N\n"
        "class Box(Holder[Item]):\n    def f(self):\n        self.item.go()\n"
    )
    assert _own(tmp_path, classes) == {"app/a/Item#"}


def test_on_another_object_the_arguments_say_the_type_and_never_the_limit(tmp_path: Path):
    """`Registry(Item)` holds an `Item`; the limit `Named` is only what it is at least."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _LIMITS + "class Registry[N: Named]:\n    def __init__(self, kind: type[N]):\n"
            "        self.kind = kind\n    def one(self) -> N:\n        return self.kind()\n",
            "b.py": "from app.a import Registry, Item\nKNOWN = Registry(Item)\n"
            "def f():\n    KNOWN.one().go()\n",
        },
    )
    rows = _bound(workspace, _site(workspace, _F, "go"))
    workspace.close()
    assert "app/a/Named#" not in {row["owner"] for row in rows}


@pytest.mark.parametrize(
    "code",
    [
        "class Box[T: Item]:\n    def f(self, one: T):\n        one.go()\n",
        # Each caller hands over a value nothing says the class of.
        (
            "class Box[T: Item]:\n    def f(self, one: T):\n        one.go()\n"
            "    def g(self, many):\n        self.f(many)\n"
        ),
        (
            "class Box[T: Item]:\n    def f(self, many: list[T]):\n        for one in many:\n"
            "            one.go()\n"
        ),
    ],
)
def test_a_parameter_no_caller_says_the_class_of_is_its_limit(tmp_path: Path, code: str):
    assert _own(tmp_path, code) == {"app/a/Item#"}


def test_a_caller_says_the_class_of_a_parameter_before_its_limit(tmp_path: Path):
    code = (
        "class Box[T: Named]:\n    def f(self, one: T):\n        one.go()\n"
        "    def g(self):\n        self.f(Item())\n"
    )
    assert _own(tmp_path, code) == {"app/a/Item#"}


def test_what_a_subclass_fills_answers_before_the_limit_through_a_method_with_no_type(
    tmp_path: Path,
):
    code = (
        "from typing import Generic, TypeVar\nT = TypeVar('T', bound=Base)\n"
        "class Repo(Generic[T]):\n    model: type\n    def get(self) -> T:\n"
        "        return self.model()\n    def fetch(self):\n        return self.get()\n"
        "class SubRepo(Repo[Sub]):\n    model = Sub\n"
        "def make() -> SubRepo: ...\n"
    )
    found = _on(tmp_path, code, "def f():\n    make().fetch().go()\n", "go")
    assert {owner for owner, _ in found} == {"app/a/Sub#"}


def test_the_body_answers_for_one_class_without_the_name_beside_one_that_has_it(tmp_path: Path):
    code = (
        "class Known:\n    def only_sub(self): ...\n"
        "def one() -> Base:\n    return Sub()\n"
        "def make(c):\n    if c:\n        return Known()\n    return one()\n"
    )
    found = _on(tmp_path, code, "def f(c):\n    make(c).only_sub()\n", "only_sub")
    assert {owner for owner, _ in found} == {"app/a/Known#", "app/a/Sub#"}


def test_the_call_goes_to_no_class_a_body_makes_without_the_called_name(tmp_path: Path):
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _BASE + "def make(c):\n    if c:\n        return Other()\n    return Sub()\n",
            "b.py": "from app.a import make\ndef f(c):\n    make(c).only_sub()\n",
        },
    )
    called = _edges(workspace, _site(workspace, _F, "only_sub"))
    workspace.close()
    assert {bare_descriptor(str(row["target"])).split("#")[0] for row in called} == {"app/a/Sub"}


def test_a_registry_gives_what_its_construction_says_it_holds(tmp_path: Path):
    code = (
        "class Registry[T]:\n    def __init__(self, *, kind: type[T]): ...\n"
        "    @property\n    def data(self) -> dict[str, T]:\n        return self.load()\n"
        "    def load(self) -> dict[str, T]:\n        result = {}\n        return result\n"
        "    def get(self, key: str) -> T | None:\n        return self.data.get(key)\n"
        "class Bases(Registry):\n    def __init__(self):\n        super().__init__(kind=Base)\n"
        "    def load(self) -> dict[str, type[Base]]:\n        result = super().load()\n"
        "        return result\n"
        "KNOWN = Bases()\ndef make(): ...\n"
    )
    use = "from app.a import KNOWN\ndef f():\n    KNOWN.get('a').go()\n"
    assert {owner for owner, _ in _on(tmp_path, code, use, "go")} - {None} == {"app/a/Base#"}


@pytest.mark.parametrize("read", ["KNOWN.item.go()", "KNOWN.one().go()"])
def test_the_limit_is_no_answer_for_what_another_object_holds(tmp_path: Path, read: str):
    code = (
        "from typing import Generic, TypeVar\nN = TypeVar('N', bound=Base)\n"
        "class Registry(Generic[N]):\n    item: N\n    def __init__(self, kind): ...\n"
        "    def one(self) -> N: ...\n"
        "def make(): ...\n"
    )
    use = f"from app.a import Registry\nKNOWN = Registry(Sub)\ndef f():\n    {read}\n"
    assert not {owner for owner, _ in _on(tmp_path, code, use, "go")} - {None}


def test_an_override_with_no_written_return_is_read_in_its_body(tmp_path: Path):
    code = (
        "class Two(Base):\n    def go(self): ...\n"
        "class Maker:\n    def one(self) -> Base:\n        return Base()\n"
        "class Below(Maker):\n    def one(self):\n        return Two()\n"
        "def make() -> Maker: ...\n"
    )
    found = _on(tmp_path, code, "def f():\n    make().one().go()\n", "go")
    assert found == {("app/a/Base#", "declared"), ("app/a/Two#", "syntax")}


def test_many_callers_that_may_give_none_do_not_hide_the_class(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(terms, "PATH_CAP", 4)
    code = (
        "def one(c) -> Base | None:\n    return Base() if c else None\ndef shop(it):\n    it.go()\n"
    )
    calls = "def g(it):\n    shop(it)\n"
    calls += "".join(f"def f{n}(c):\n    shop(one(c))\n" for n in range(2))
    workspace = _resolved(
        tmp_path, {"a.py": _BASE + code, "b.py": f"from app.a import one, shop\n{calls}"}
    )
    rows = _bound(workspace, _site(workspace, "app/a#shop(sig_dd69782a).", "go"))
    workspace.close()
    assert {row["owner"] for row in rows} == {None, "app/a/Base#"}
    assert "non_enumerable" not in {row["reason"] for row in rows}


def test_what_the_object_fills_answers_before_the_limit_of_a_constructor_it_shares(
    tmp_path: Path, monkeypatch
):
    """Too many classes share `Entity.__init__` for its callers to say what is given."""
    monkeypatch.setattr(terms, "PATH_CAP", 3)
    shared = (
        "from typing import Any\nclass Feed[D]:\n    def go(self): ...\n"
        "class Holder[P: Feed[Any]]:\n    def __init__(self, feed: P):\n        self.feed = feed\n"
        "class Entity[F: Feed[Any]](Holder[F]):\n    def __init__(self, feed: F):\n"
        "        super().__init__(feed)\n"
    )
    code = "from app.a import Entity, Feed\n" + "".join(
        f"class Feed{n}(Feed[int]):\n    def go(self): ...\nclass More{n}(Feed{n}): ...\n"
        f"class Entity{n}(Entity[Feed{n}]):\n    def __init__(self, feed: Feed{n}):\n"
        "        super().__init__(feed)\n    def f(self):\n        self.feed.go()\n"
        f"class Kind{n}(Entity{n}):\n    feed: Feed{n}\n"
        for n in range(6)
    )
    workspace = _resolved(tmp_path, {"a.py": shared, "b.py": code})
    rows = _bound(workspace, _site(workspace, "app/b/Entity0#f(sig_dd69782a).", "go"))
    workspace.close()
    assert {row["owner"] for row in rows} == {"app/b/Feed0#"}


def test_a_written_type_stands_once_for_every_write_that_says_no_type(tmp_path: Path):
    """Each write of `kind` is of no known type: the written types are one row each, not one each
    per write."""
    code = (
        "class Holder:\n    kind: Base\n    def __init__(self, kind):\n        self.kind = kind\n"
        "    def f(self):\n        self.kind.go()\n"
        "class Narrow(Holder):\n    kind: Sub\n"
        "from missing import Missing\nclass Plain(Missing, Holder): ...\n"
    )
    calls = "from app.a import Holder, Narrow\n" + "".join(
        f"def g{n}(given):\n    {made}(given)\n"
        for n, made in enumerate(["Holder", "Holder", "Narrow"])
    )
    workspace = _resolved(tmp_path, {"a.py": _BASE + code, "b.py": calls})
    rows = _bound(workspace, _site(workspace, "app/a/Holder#f(sig_dd69782a).", "go"))
    workspace.close()
    assert sorted(str(row["owner"]) for row in rows) == ["app/a/Base#", "app/a/Sub#"]
