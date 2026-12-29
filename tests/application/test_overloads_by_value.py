"""An overload chosen by the VALUE of an argument (`make("queue")`, each overload written
`kind: Literal[...]`; the role of a Java overload its argument types choose)."""

from pathlib import Path

import pytest
from test_declared_receivers import _installed, _resolved_with
from test_declared_receivers import _owners as _bound_owners
from test_receiver_binding import _PREFIX

from sextant.application.resolve.base.overloads import Overloads

_MAKERS = {
    "makelib/__init__.pyi": "from typing import Literal, overload\n"
    "class Queue:\n    def go(self) -> None: ...\n"
    "class Table:\n    def go(self) -> None: ...\n"
    "class Flag:\n    def go(self) -> None: ...\n"
    "class Maker:\n"
    "    @overload\n"
    "    def make(self, kind: Literal['queue'], size: int = ..., name: str = ...) -> Queue: ...\n"
    "    @overload\n"
    "    def make(self, kind: Literal['table'], size: int = ..., name: str = ...) -> Table: ...\n"
    "    @overload\n    def pick(self, kind: Literal[1]) -> Queue: ...\n"
    "    @overload\n    def pick(self, kind: Literal[True]) -> Flag: ...\n"
    "    @overload\n    def pick(self, kind: Literal['x'] | None) -> Table: ...\n"
    "    @overload\n    def one(self, kind: Literal['queue']) -> Queue: ...\n"
    "    @overload\n    def one(self, kind: Literal['big', 'small']) -> Queue: ...\n",
    "makelib/py.typed": "",
}
_QUEUE, _TABLE, _FLAG = "makelib/Queue#", "makelib/Table#", "makelib/Flag#"
_GO = "app/a/Holder#go(sig_dd69782a)."


def _made(tmp_path: Path, body: str, rest: str = ""):
    library = _installed(tmp_path / "site", "makelib", _MAKERS)
    lines = "".join(f"        {line}\n" for line in body.split("\n"))
    return _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from makelib import Maker\n"
            "NAME = 'table'\n"
            "class Holder:\n"
            "    def __init__(self):\n        self.kind = 'queue'\n        self.maker = Maker()\n"
            "        self.one = 1\n        self.on = True\n"
            f"    def go(self, a=None, **more):\n{lines}{rest}"
        },
        locked={"makelib": "1.0"},
    )


def _owners(workspace, caller: str) -> set[str]:
    """The classes `go` is called on in `caller`: what the scanner writes on the call, and what
    the walk binds where it writes none."""
    written = {
        str(row["owner"])
        for row in workspace.query("call_sites")
        if row["caller"] == _PREFIX + caller and row["name"] == "go" and row["owner"]
    }
    return written or set(_bound_owners(workspace, caller, "go"))


def _goes(workspace, caller: str = _GO) -> set[str]:
    owners = _owners(workspace, caller)
    workspace.close()
    return owners


@pytest.mark.parametrize(
    ("body", "owner"),
    [
        ("Maker().make('queue').go()", _QUEUE),
        ("Maker().make(kind='table').go()", _TABLE),
        ("Maker().make('table', 3).go()", _TABLE),
        ("made = self.maker.make('queue')\nmade.go()", _QUEUE),
        ("kind = 'table'\nMaker().make(kind).go()", _TABLE),
        ("Maker().make(NAME).go()", _TABLE),
        ("Maker().make(self.kind).go()", _QUEUE),
        ("self.maker.make(self.kind).go()", _QUEUE),
        ("Maker().pick(1).go()", _QUEUE),
        ("Maker().pick(True).go()", _FLAG),
        ("Maker().make(kind=self.kind, size=3).go()", _QUEUE),
        ("Maker().pick(self.one).go()", _QUEUE),
        ("Maker().pick(self.on).go()", _FLAG),
    ],
)
def test_the_value_of_an_argument_chooses_the_overload(tmp_path: Path, body: str, owner: str):
    assert _goes(_made(tmp_path, body)) == {owner}


@pytest.mark.parametrize(
    "body",
    [
        "Maker().make('queue', **more).go()",
        "self.maker.make('queue', **more).go()",
        "Maker().make(self.kind, **more).go()",
        "Maker().make(kind='queue', *a).go()",
    ],
)
def test_an_unpacked_argument_beside_the_value_keeps_the_choice(tmp_path: Path, body: str):
    """`make("queue", **options)`: what `options` gives fills other parameters, and the text
    still takes one overload alone."""
    assert _goes(_made(tmp_path, body)) == {_QUEUE}


def test_each_caller_chooses_its_own_overload(tmp_path: Path):
    """Two callers, two paths, one class on each (rule 1): the caller of `make("queue")` calls
    `Queue.go` alone."""
    rest = (
        "def build(kind):\n    return Maker().make(kind)\n"
        "def pick(kind):\n    return Maker().pick(kind)\n"
        "def nothing():\n    pick(None).go()\n"
        "def number():\n    pick(1).go()\n"
        "def queues():\n    build('queue').go()\n"
        "def tables():\n    build('table').go()\n"
    )
    workspace = _made(tmp_path, "pass", rest)
    assert _owners(workspace, "app/a#queues(sig_dd69782a).") == {_QUEUE}
    assert _owners(workspace, "app/a#nothing(sig_dd69782a).") == {_TABLE}
    assert _owners(workspace, "app/a#number(sig_dd69782a).") == {_QUEUE}
    assert _goes(workspace, "app/a#tables(sig_dd69782a).") == {_TABLE}


@pytest.mark.parametrize(
    "body",
    [
        "Maker().make(a).go()",
        "Maker().make(load()).go()",
        "import os\nMaker().make(os.environ.get('KIND', 'queue')).go()",
    ],
)
def test_a_value_not_known_chooses_no_overload(tmp_path: Path, body: str):
    assert _goes(_made(tmp_path, body)).isdisjoint({_QUEUE, _TABLE})


@pytest.mark.parametrize("body", ["Maker().make('other').go()", "Maker().make(1).go()"])
def test_a_value_no_overload_takes_chooses_none(tmp_path: Path, body: str):
    assert _goes(_made(tmp_path, body)).isdisjoint({_QUEUE, _TABLE})


@pytest.mark.parametrize(
    ("body", "asked"), [("self.maker.one(self.kind).go()", ()), ("self.maker.make(a).go()", (0,))]
)
def test_only_a_value_that_decides_is_read(tmp_path: Path, monkeypatch, body: str, asked):
    """Both overloads of `one` give a `Queue`: the class is known whatever the text is, and the
    walk reads no argument (the cost of a method with several hundred overloads)."""
    found: list[tuple[int, ...]] = []
    asks = Overloads.asks_values

    def spy(*arguments, **named):
        found.append(asks(*arguments, **named))
        return found[-1]

    monkeypatch.setattr(Overloads, "asks_values", spy)
    owners = _goes(_made(tmp_path, body))
    assert {one for one in found if one} == ({asked} if asked else set()) and found
    assert owners == ({_QUEUE} if not asked else owners - {_QUEUE, _TABLE})
