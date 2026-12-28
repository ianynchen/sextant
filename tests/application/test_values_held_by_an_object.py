"""A value an object holds is read wherever the object is: `CFG.url` is what `getUrl()` on that
object gives in Java, so it is read through the same rule (`Objects.object_writes`), whichever
way the object is reached and whichever of its methods wrote the value.

Each test scans one small program with the real Python scanner and reads the address of each
function's call, as `test_environment_reads` does."""

import pytest
from test_python_outbound import _CLIENTS, _outbound

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot


@pytest.fixture(scope="module")
def libraries(orders_fastapi_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-fastapi" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _CLIENTS.items())


def _addresses(tmp_path, libraries, program: str) -> dict[str, list[str]]:
    """Each function that calls, by its name, with `address resolution` of each of its rows."""
    found: dict[str, list[str]] = {}
    text = "import os\nfrom dataclasses import dataclass\nimport requests\n" + program
    for _, peer, path, caller, resolution, _ in _outbound(tmp_path, libraries, text):
        name = str(caller).removeprefix("app/main").strip("#/")
        found.setdefault(name, []).append(f"{peer or ''}{path or ''} {resolution}".strip())
    return {name: sorted(rows) for name, rows in found.items()}


def _calls(**reads: str) -> str:
    return "".join(f"def {name}():\n    requests.get({read})\n" for name, read in reads.items())


def test_a_value_an_object_holds_is_read_where_the_object_is(tmp_path, libraries):
    program = (
        "class Config:\n    def __init__(self):\n        self.url = 'http://held/x'\n"
        "        self.key = os.getenv('KEY', 'http://default/x')\n"
        "CFG = Config()\nLATE = None\n"
        "def local():\n    config = Config()\n    requests.get(config.url)\n"
        "def inline():\n    requests.get(Config().url)\n"
        "def module_name():\n    requests.get(CFG.url)\n"
        "def key():\n    requests.get(CFG.key)\n"
        "def written_parameter(config: Config):\n    requests.get(config.url)\n"
        "written_parameter(Config())\n"
        "def parameter(config):\n    requests.get(config.url)\nparameter(Config())\n"
        "def start(config):\n    global LATE\n    LATE = config\nstart(Config())\n"
        "def late():\n    requests.get(LATE.url)\n"
        "class Holder:\n    def __init__(self):\n        self.config = Config()\n"
        "    def field(self):\n        requests.get(self.config.url)\n"
        "class Given:\n    def __init__(self, config):\n        self.config = config\n"
        "    def field(self):\n        requests.get(self.config.url)\nGiven(Config()).field()\n"
        "class Handed:\n    def __init__(self, url):\n        self.url = url\n"
        "    def field(self):\n        requests.get(self.url)\n"
        "def hand_on():\n    config = Config()\n    Handed(config.url).field()\n"
    )
    found = _addresses(tmp_path, libraries, program)
    # `LATE = None` is a value the name holds too.
    assert "held/x resolved" in found.pop("late")
    assert found.pop("key") == ["${KEY:-http://default/x} resolved"]
    assert set(found) == {"local", "inline", "module_name", "written_parameter", "parameter"} | {
        "Holder#field",
        "Given#field",
        "Handed#field",
    }
    assert all(rows == ["held/x resolved"] for rows in found.values())


def test_each_object_gives_its_own_value(tmp_path, libraries):
    """Two objects of one class, also where the class writes the type of the field; objects of
    classes below it, whatever way their constructor hands the value on."""
    program = (
        "class Plain:\n    def __init__(self, url):\n        self.url = url\n"
        "class Typed:\n    url: str\n    def __init__(self, url: str) -> None:\n"
        "        self.url = url\n"
        "class Same(Plain):\n    pass\n"
        "class Super(Plain):\n    def __init__(self, url):\n        super().__init__(url)\n"
        "class Named(Plain):\n    def __init__(self, url):\n        Plain.__init__(self, url)\n"
        "class Own(Plain):\n    def __init__(self, name):\n"
        "        super().__init__('http://own/x')\n"
        + "".join(
            f"{one.upper()}_{at} = {one}('http://{one.lower()}{at}/x')\n"
            for one in ("Plain", "Typed", "Same", "Super", "Named", "Own")
            for at in (1, 2)
        )
        + _calls(
            plain="PLAIN_1.url",
            typed="TYPED_1.url",
            same="SAME_1.url",
            by_super="SUPER_1.url",
            named="NAMED_1.url",
            own="OWN_1.url",
        )
    )
    assert _addresses(tmp_path, libraries, program) == {
        "plain": ["plain1/x resolved"],
        "typed": ["typed1/x resolved"],
        "same": ["same1/x resolved"],
        "by_super": ["super1/x resolved"],
        "named": ["named1/x resolved"],
        "own": ["own/x resolved"],
    }


def test_a_class_attribute_is_the_one_of_the_objects_class(tmp_path, libraries):
    program = (
        "class High:\n    url = 'http://high/x'\nclass Low(High):\n    url = 'http://low/x'\n"
        "HIGH = High()\nLOW = Low()\n" + _calls(high="HIGH.url", low="LOW.url")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "high": ["high/x resolved"],
        "low": ["low/x resolved"],
    }


def test_a_value_a_method_of_the_constructor_writes_is_the_objects(tmp_path, libraries):
    """The method runs on the object being built, so its write is no other object's: each arm's
    value is one row, exact."""
    program = (
        "class Config:\n    def __init__(self, cloud):\n"
        "        if cloud():\n            self.first()\n        else:\n            self.second()\n"
        "    def first(self):\n        self.url = 'http://first/x'\n"
        "    def second(self):\n        self.set('http://second/x')\n"
        "    def set(self, url):\n        self.url = url\n"
        "def call(cloud):\n    config = Config(cloud)\n    requests.get(config.url)\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "call": ["first/x resolved", "second/x resolved"]
    }


def test_a_value_not_known_on_one_path_stays_beside_the_known_one(tmp_path, libraries):
    program = (
        "class Config:\n    def __init__(self, cloud, url):\n"
        "        if cloud():\n            self.url = url()\n        else:\n"
        "            self.url = 'http://known/x'\n"
        "def call(cloud, url):\n    config = Config(cloud, url)\n    requests.get(config.url)\n"
    )
    assert _addresses(tmp_path, libraries, program) == {"call": ["known/x narrowed", "unresolved"]}


def test_a_property_gives_what_its_getter_returns(tmp_path, libraries):
    program = (
        "class Config:\n    def __init__(self, url):\n        self._url = url\n"
        "    @property\n    def url(self):\n        return self._url\n"
        "ONE = Config('http://one/x')\nTWO = Config('http://two/x')\n" + _calls(call="ONE.url")
    )
    assert _addresses(tmp_path, libraries, program) == {"call": ["one/x resolved"]}


def test_a_field_no_written_constructor_fills_is_the_one_the_object_is_built_with(
    tmp_path, libraries
):
    """A keyword names the field it fills; a field given nothing holds its default; a positional
    argument may fill it, so the default is not the answer."""
    program = (
        "@dataclass\nclass Config:\n    url: str = 'http://default/x'\n"
        "PLAIN = Config()\nGIVEN = Config(url='http://given/x')\nPLACED = Config('http://p/x')\n"
        + _calls(plain="PLAIN.url", given="GIVEN.url", placed="PLACED.url")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "plain": ["default/x resolved"],
        "given": ["given/x resolved"],
        "placed": ["unresolved"],
    }


def test_an_object_no_code_here_makes_gives_no_value(tmp_path, libraries):
    program = (
        "class Given:\n    def __init__(self, url):\n        self.url = url\n"
        "def call(config: Given):\n    requests.get(config.url)\nMADE = Given('http://a/x')\n"
    )
    assert _addresses(tmp_path, libraries, program) == {"call": ["unresolved"]}


def test_a_field_written_from_an_objects_attribute_is_that_objects(tmp_path, libraries):
    """`this.url = config.getUrl()`: each holder's value is the one of the object it was given."""
    program = (
        "class Config:\n    url: str\n    def __init__(self, url: str) -> None:\n"
        "        self.url = url\n"
        "class Holder:\n    def __init__(self, config: Config) -> None:\n"
        "        self.address = config.url\n"
        "class Local:\n    def __init__(self) -> None:\n"
        "        config = Config('http://local/x')\n        self.address = config.url\n"
        "ONE = Holder(Config('http://one/x'))\nTWO = Holder(Config('http://two/x'))\n"
        "LOCAL = Local()\n" + _calls(one="ONE.address", two="TWO.address", local="LOCAL.address")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "one": ["one/x resolved"],
        "two": ["two/x resolved"],
        "local": ["local/x resolved"],
    }


def test_an_attribute_read_of_an_object_does_not_change_it(tmp_path, libraries):
    program = (
        "import httpx\n"
        "def call():\n    client = httpx.Client(base_url='http://held')\n"
        "    print(client.headers)\n    client.get('/x')\n"
        "class Address:\n    def __init__(self, url):\n        self.url = url\n"
        "        self.seen = 0\n"
        "def own():\n    address = Address('http://own/x')\n    print(address.seen)\n"
        "    requests.get(address.url)\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "call": ["held/x resolved"],
        "own": ["own/x resolved"],
    }
