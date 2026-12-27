"""What a function of a library module gives, read where its result crosses a function, an
attribute or a file: the module's `type_header` lists it as a class's header lists a method
(D00 §5). The role of a static method of a Java library class."""

import json
from pathlib import Path

import pytest
from test_receiver_binding import _resolved

_SHELF = (
    "from contextlib import contextmanager\n"
    "from typing import Any, Iterator, TypeVar, overload\n"
    "T = TypeVar('T')\n"
    "class Box:\n    def go(self): ...\n"
    "class Tin:\n    def go(self): ...\n"
    "def make(name: str) -> Box:\n    return load(name)\n"
    "def maybe(name: str) -> Box | None:\n    return load(name)\n"
    "def same(one: T) -> T:\n    return one\n"
    "def built(name):\n    box = Box()\n    return box\n"
    "def handed(name):\n    return make(name)\n"
    "def anything(name) -> Any:\n    return load(name)\n"
    "def silent(name):\n    return load(name)\n"
    "@contextmanager\ndef opened(name: str) -> Iterator[Box]:\n    yield load(name)\n"
    "@overload\ndef pick(one: int) -> Box: ...\n"
    "@overload\ndef pick(one: str) -> Tin: ...\n"
    "def pick(one):\n    return load(one)\n"
)
_BOX, _TIN = "shelf/Box#go", "shelf/Tin#go"


def _runs(tmp_path: Path, files: dict[str, str]) -> set[str]:
    """What the calls of `go` in `app/b` run."""
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": _SHELF, **files})
    sites = {
        (site["caller"], site["ordinal"])
        for site in workspace.query("call_sites")
        if " app/b" in site["caller"] and site["name"] == "go"
    }
    assert sites
    return {
        str(row["target"]).split("(")[0]
        for row in workspace.query("call_edges")
        if (row["caller"], row["ordinal"]) in sites and row["target"] is not None
    }


@pytest.mark.parametrize(
    "use",
    [
        # Returned by a function of the module.
        "def get():\n    return {call}\ndef f():\n    get().go()\n",
        # Kept in an attribute.
        (
            "class Desk:\n    def __init__(self):\n        self.held = {call}\n"
            "    def f(self):\n        self.held.go()\n"
        ),
        # Handed to a parameter.
        "def run(one):\n    one.go()\ndef f():\n    run({call})\n",
    ],
)
@pytest.mark.parametrize(
    ("call", "runs"),
    [
        ("shelf.make('a')", {_BOX}),
        ("shelf.maybe('a')", {_BOX}),
        ("shelf.same(shelf.Tin())", {_TIN}),
        # No return is written: the class the body builds, as in the body that calls it.
        ("shelf.built('a')", {_BOX}),
        # What the body returns is another function's result, `Any`, or not read.
        ("shelf.handed('a')", set()),
        ("shelf.anything('a')", set()),
        ("shelf.silent('a')", set()),
        # The overload the call's arguments choose.
        ("shelf.pick(1)", {_BOX}),
        ("shelf.pick('a')", {_TIN}),
    ],
)
def test_the_result_of_a_library_function_keeps_its_type(
    tmp_path: Path, use: str, call: str, runs: set[str]
):
    assert _runs(tmp_path, {"b.py": "import shelf\n" + use.format(call=call)}) == runs


def test_the_result_is_the_same_where_another_file_imports_it(tmp_path: Path):
    files = {
        "a.py": "from shelf import make\nHELD = make('a')\n",
        "b.py": "from app.a import HELD\ndef f():\n    HELD.go()\n",
    }
    assert _runs(tmp_path, files) == {_BOX}


def test_a_library_function_that_manages_a_context_gives_what_it_yields(tmp_path: Path):
    use = (
        "import shelf\ndef get():\n    return shelf.opened('a')\n"
        "def f():\n    with get() as one:\n        one.go()\n"
    )
    assert _runs(tmp_path, {"b.py": use}) == {_BOX}


def _listed(tmp_path: Path, files: dict[str, str]) -> set[str]:
    """The functions the header of `shelf` lists."""
    workspace = _resolved(tmp_path, {"site/shelf/__init__.py": _SHELF, **files})
    (methods,) = [
        json.loads(str(row["methods"]))
        for row in workspace.query("type_header_bodies")
        if str(row["symbol"]).endswith(" shelf#")
    ]
    return {method["name"] for method in methods}


def test_a_header_lists_only_the_functions_the_scanned_code_calls(tmp_path: Path):
    use = "import shelf\ndef f():\n    return shelf.make('a')\n"
    assert _listed(tmp_path, {"b.py": use}) == {"make"}


def test_a_function_a_read_library_body_calls_is_listed_too(tmp_path: Path):
    files = {
        "site/shelf/desk.py": (
            "from shelf import make\nclass Desk:\n    def held(self):\n        return make('a')\n"
        ),
        "b.py": "from shelf.desk import Desk\nclass Mine(Desk):\n    pass\n",
    }
    assert _listed(tmp_path, files) == {"make"}
