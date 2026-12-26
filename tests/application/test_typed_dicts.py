"""An item of a `TypedDict`, read by a written key, is the type the class writes for that key."""

from pathlib import Path

import pytest
from test_attribute_types import _ONE, _TWO, _owners

_DICTS = (
    "from typing import NotRequired, Required, TypedDict\nfrom app.a import One, Two\n"
    "class Top(TypedDict):\n    top: One\n"
    "class Data(Top, total=False):\n"
    "    one: One\n    two: Two\n    must: Required[One]\n    may: NotRequired[One]\n"
    "    many: list[One]\n    either: One | Two\n    inner: 'Top'\n"
)
_READS = [
    ("d['one'].go()", [_ONE]),
    ("d['two'].go()", [_TWO]),
    ("d.get('one').go()", [_ONE]),
    ("d['top'].go()", [_ONE]),
    ("d['must'].go()", [_ONE]),
    ("d['may'].go()", [_ONE]),
    ("d['many'][0].go()", [_ONE]),
    ("for x in d['many']:\n        x.go()", [_ONE]),
    ("d['either'].go()", [_ONE, _TWO]),
    ("d['inner']['top'].go()", [_ONE]),
    ("x = d['one']\n    x.go()", [_ONE]),
    ("if x := d.get('one'):\n        x.go()", [_ONE]),
    ("d[key].go()", []),
    ("d['none'].go()", []),
]


@pytest.mark.parametrize(("body", "owners"), _READS)
def test_an_item_is_the_type_its_key_writes(tmp_path: Path, body: str, owners: list[str]):
    use = f"from app.b import Data\ndef f(d: Data, key: str):\n    {body}\n"
    assert _owners(tmp_path, _DICTS, use, "go")[0] == owners


@pytest.mark.parametrize(("body", "owners"), _READS)
def test_an_item_in_the_file_of_the_class(tmp_path: Path, body: str, owners: list[str]):
    use = f"{_DICTS}def f(d: Data, key: str):\n    {body}\n"
    assert _owners(tmp_path, "", use, "go")[0] == owners


@pytest.mark.parametrize(("body", "owners"), _READS)
def test_an_item_of_a_librarys_class(tmp_path: Path, body: str, owners: list[str]):
    library = _DICTS.replace(
        "from app.a import One, Two\n",
        "class One:\n    def go(self): ...\nclass Two:\n    def go(self): ...\n",
    )
    use = f"from shelf import Data\ndef f(d: Data, key: str):\n    {body}\n"
    expected = [one.replace("app/a/", "shelf/") for one in owners]
    assert _owners(tmp_path, "", use, "go", library=library)[0] == expected


@pytest.mark.parametrize(
    "body",
    ["hub.data['one'].go()", "hub.get()['one'].go()", "for d in hub.all:\n        d['one'].go()"],
)
def test_an_item_of_a_dict_that_a_read_or_a_call_gives(tmp_path: Path, body: str):
    hub = (
        f"{_DICTS}class Hub:\n    data: Data\n    all: list[Data]\n"
        "    def get(self) -> Data:\n        return self.data\n"
    )
    use = f"from app.b import Hub\ndef f(hub: Hub):\n    {body}\n"
    assert _owners(tmp_path, hub, use, "go")[0] == [_ONE]


def test_a_default_that_may_be_another_class_gives_no_answer(tmp_path: Path):
    use = "from app.b import Data, Two\ndef f(d: Data):\n    d.get('one', Two()).go()\n"
    assert _owners(tmp_path, _DICTS, use, "go")[0] == []


def test_an_item_of_a_class_with_its_own_lookup_is_not_its_attribute(tmp_path: Path):
    hub = (
        "class Data:\n    one: One\n    def __getitem__(self, key) -> Two:\n        return Two()\n"
    )
    use = "from app.b import Data\ndef f(d: Data):\n    d['one'].go()\n"
    assert _owners(tmp_path, hub, use, "go")[0] == [_TWO]
