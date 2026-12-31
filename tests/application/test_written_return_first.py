"""The written type first, as Java (spec 2026-12-30-written-type-first): a call gives its written
return, its body is read only where that is not enough, and a type variable is its limit."""

from pathlib import Path

import pytest
from test_receiver_binding import _bound, _edges, _resolved, _site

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
