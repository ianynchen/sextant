"""Where a `single_call` row's destination is, beside one argument (D02 §2): held by the object
the call is made on (`channel_arg: receiver`), or each argument of the call
(`channel_arg: all_strings`). The library here is invented."""

import shutil
from pathlib import Path

import pytest
from test_declared_receivers import _installed
from test_fastapi_routes import _bare, _resolved

from sextant.resources import catalogs_dir

_LIBRARY = {
    "shoplib/__init__.py": "class Box:\n"
    "    def __init__(self, name): ...\n"
    "    def send(self, message): ...\n"
    "class Shop:\n"
    "    def box(self, name) -> Box: ...\n"
    "    def box_by_name(self, **options) -> Box: ...\n"
    "    def paired(self, owner, name) -> Box: ...\n"
    "class Reader:\n"
    "    def __init__(self, *names, **settings): ...\n"
    "    def subscribe(self, names): ...\n",
    "shoplib/py.typed": "",
}
_CATALOG = """
id: shoplib
displayName: shoplib
style: single_call
protocol: kafka
direction: outbound
detect:
  coordinates: [shoplib]
measured:
  - { artifact: shoplib, versions: ["1.0"], identity: reported, by: scripts/probes/shoplib.md }
matches:
  owner: shoplib.Box
  methods:
    - name: send
      channel_arg: receiver
      channel_via:
        - { owner: shoplib.Shop, method: box, arg: 0 }
        - { owner: shoplib.Shop, method: box_by_name, arg: { keyword: Name } }
        - { owner: shoplib.Shop, method: paired, arg: { arg: 1, keyword: name } }
"""
_READER = """
matches:
  owner: shoplib.Reader
  methods:
    - { name: <init>, direction: inbound, channel_arg: all_strings }
    - { name: subscribe, direction: inbound, channel_arg: 0 }
"""
_IMPORT = "import os\nfrom shoplib import Box, Reader, Shop\n"


def _rows(tmp_path: Path, body: str) -> list[tuple[object, ...]]:
    """(path, the method that calls, resolution) of each row of the invented catalog."""
    catalogs = tmp_path / "catalogs"
    # The shared models alone: no shipped catalog reads this library.
    for models in catalogs_dir().glob("*/"):
        shutil.copytree(models, catalogs / models.name)
    head = _CATALOG.partition("matches:")[0].replace("id: shoplib", "id: shoplib-reader")
    (catalogs / "shoplib.yml").write_text(_CATALOG, encoding="utf-8")
    (catalogs / "shoplib-reader.yml").write_text(head + _READER, encoding="utf-8")
    workspace = _resolved(
        tmp_path,
        (_installed(tmp_path / "site", "shoplib", _LIBRARY),),
        {"main.py": _IMPORT + body},
        catalogs=catalogs,
        locked={"shoplib": "1.0"},
    )
    rows = [
        (
            row["path"],
            str(_bare(row["handler"] or row["caller"])).split("(")[0].removeprefix("app/main"),
            row["resolution"],
        )
        for row in workspace.query("endpoints")
        if str(row["catalog_id"]).startswith("shoplib")
    ]
    workspace.close()
    return sorted(rows, key=str)


# ---- the object the call is made on holds the destination ----


@pytest.mark.parametrize(
    ("made", "path"),
    [
        ("Shop().box('orders')", "orders"),
        ("Shop().box_by_name(Name='orders')", "orders"),
        ("Shop().paired('me', 'orders')", "orders"),
        ("Shop().paired(name='orders', owner='me')", "orders"),
        ("Shop().box(os.environ['BOX'])", "${BOX}"),
    ],
)
@pytest.mark.parametrize(
    "body",
    [
        "def go():\n    box = {made}\n    box.send(1)\n",
        "def go():\n    {made}.send(1)\n",
        "BOX = {made}\ndef go():\n    BOX.send(1)\n",
        "def go(box):\n    box.send(1)\ndef call():\n    go({made})\n",
    ],
    ids=["a local", "in place", "a module name", "a parameter with a caller"],
)
def test_the_object_a_call_is_made_on_holds_its_destination(
    tmp_path: Path, body: str, made: str, path: str
):
    assert _rows(tmp_path, body.format(made=made)) == [(path, "#go", "resolved")]


def test_a_destination_held_in_a_field(tmp_path: Path):
    body = (
        "class Sender:\n    def __init__(self):\n        self.box = Shop().box('orders')\n"
        "    def go(self):\n        self.box.send(1)\n"
    )
    assert _rows(tmp_path, body) == [("orders", "/Sender#go", "resolved")]


def test_each_caller_gives_its_own_destination(tmp_path: Path):
    body = (
        "def go(box):\n    box.send(1)\n"
        "def a():\n    go(Shop().box('orders'))\ndef b():\n    go(Shop().box('audit'))\n"
    )
    assert _rows(tmp_path, body) == [("audit", "#go", "resolved"), ("orders", "#go", "resolved")]


def test_an_object_a_branch_chose_gives_one_row_for_each_destination(tmp_path: Path):
    body = (
        "def go(late):\n    if late:\n        box = Shop().box('audit')\n"
        "    else:\n        box = Shop().box('orders')\n    box.send(1)\n"
    )
    assert _rows(tmp_path, body) == [("audit", "#go", "narrowed"), ("orders", "#go", "narrowed")]


@pytest.mark.parametrize(
    "body",
    [
        "def go(box: Box):\n    box.send(1)\n",
        "def go(name):\n    Shop().box(name).send(1)\n",
        "def go(options):\n    Shop().box_by_name(**options).send(1)\n",
        "def go():\n    Shop().box_by_name().send(1)\n",
        "def go():\n    Box('orders').send(1)\n",
    ],
    ids=["no caller", "a name not known", "an unpacked mapping", "no name", "another maker"],
)
def test_a_destination_the_code_does_not_state_is_unresolved(tmp_path: Path, body: str):
    assert _rows(tmp_path, body) == [(None, "#go", "unresolved")]


# ---- each argument of the call is a destination ----


@pytest.mark.parametrize(
    ("call", "paths"),
    [
        ("Reader('a', 'b')", ["a", "b"]),
        ("Reader('a', os.environ['B'])", ["${B}", "a"]),
        ("Reader('a', group='g')", ["a"]),
        ("Reader(group='g')", []),
        ("Reader()", []),
        ("Reader(group='g').subscribe(['a', os.environ['B']])", ["${B}", "a"]),
        ("Reader().subscribe(('a', 'b'))", ["a", "b"]),
        ("names = ['a', 'b']\n    Reader().subscribe(names)", ["a", "b"]),
        ("Reader().subscribe(NAMES)", ["a", "b"]),
    ],
)
def test_each_name_a_call_gives_is_one_row(tmp_path: Path, call: str, paths: list[str]):
    body = f"NAMES = ['a', 'b']\ndef go():\n    {call}\n"
    assert _rows(tmp_path, body) == [(path, "#go", "resolved") for path in paths]


@pytest.mark.parametrize(
    ("call", "given"),
    [("Reader(names)", "'{}'"), ("Reader().subscribe(names)", "['{}']")],
    ids=["an argument", "a list"],
)
def test_each_caller_gives_the_names_it_reads(tmp_path: Path, call: str, given: str):
    body = (
        f"def go(names):\n    {call}\n"
        f"def x():\n    go({given.format('a')})\ndef y():\n    go({given.format('b')})\n"
    )
    assert _rows(tmp_path, body) == [("a", "#go", "resolved"), ("b", "#go", "resolved")]


@pytest.mark.parametrize("call", ["Reader('a', name)", "Reader().subscribe(['a', name])"])
def test_a_name_not_known_is_one_unresolved_row_beside_the_others(tmp_path: Path, call: str):
    assert _rows(tmp_path, f"def go(name):\n    {call}\n") == [
        ("a", "#go", "resolved"),
        (None, "#go", "unresolved"),
    ]
