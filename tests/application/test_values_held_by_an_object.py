"""A value an object holds is read wherever the object is: `CFG.url` is what `getUrl()` on that
object gives in Java, so it is read through the same rule (`Objects.object_writes`), whichever
way the object is reached and whichever of its methods wrote the value.

Each test scans one small program with the real Python scanner and reads the address of each
function's call, as `test_environment_reads` does."""

import pytest
from resolving import value_index
from test_python_outbound import _CLIENTS, _outbound, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot
from sextant.application.resolve.values.class_reads import ClassReads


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


def test_an_empty_text_a_caller_gives_is_no_address(tmp_path, libraries):
    """`if not url: return` guards the call, so no request goes to the empty text: the row says
    the address of that caller is not known."""
    program = (
        "def send(url):\n    requests.get(url)\n"
        "def none():\n    send('')\n"
        "def one():\n    send('http://one/x')\n"
    )
    assert _addresses(tmp_path, libraries, program) == {"send": ["one/x resolved", "unresolved"]}


def test_an_empty_and_an_unread_address_of_one_call_are_one_row(tmp_path, libraries):
    program = (
        "def send(url):\n    requests.get(url)\n"
        "def none():\n    send('')\n"
        "def unread(given):\n    send(given.url)\n"
        "def one():\n    send('http://one/x')\n"
    )
    assert _addresses(tmp_path, libraries, program) == {"send": ["one/x resolved", "unresolved"]}


def test_an_empty_text_is_an_address_only_where_the_client_holds_a_base(tmp_path, libraries):
    given = (
        "import httpx\n"
        "def send(verb, url):\n    client = httpx.Client({})\n    client.request(verb, url)\n"
        "def one(new):\n    verb = 'GET'\n    if new():\n        verb = 'PUT'\n"
        "    send(verb, '')\n"
    )
    bare = _addresses(tmp_path / "bare", libraries, given.format(""))
    assert bare == {"send": ["unresolved", "unresolved"]}
    fixed = given.format("base_url='http://base/x'").replace("send(verb, '')", "send('GET', '')")
    based = _addresses(tmp_path / "based", libraries, fixed)
    assert based == {"send": ["base/x/ resolved"]}


def test_an_empty_text_keeps_the_verb_its_caller_gives(tmp_path, libraries):
    program = (
        "import os\nimport requests\n"
        "def send(verb, url):\n    requests.request(verb, url)\n"
        "send('GET', '')\nsend('PATCH', '')\n"
    )
    rows = _outbound(tmp_path, libraries, program)
    assert sorted((row[0], row[2], row[4]) for row in rows) == [
        ("GET", None, "unresolved"),
        ("PATCH", None, "unresolved"),
    ]


def test_a_host_read_in_part_is_not_an_empty_text(tmp_path, libraries):
    program = (
        "def send(url):\n    requests.get(f'http://local:8080{url}')\n"
        "def one(given):\n    send(given.path)\n"
    )
    assert _addresses(tmp_path, libraries, program) == {"send": ["partial"]}


def test_one_verb_and_address_two_callers_give_is_one_row(tmp_path, libraries):
    """One caller writes the verb, one chooses it: the row of `GET` is one, at the stronger word."""
    program = (
        "import requests\n"
        "def send(verb, url):\n    requests.request(verb, url)\n"
        "def one():\n    send('GET', 'http://one/x')\n"
        "def two(new):\n    verb = 'GET'\n    if new():\n        verb = 'PUT'\n"
        "    send(verb, 'http://one/x')\n"
    )
    rows = _outbound(tmp_path, libraries, program)
    assert sorted((row[0], row[4]) for row in rows) == [("GET", "resolved"), ("PUT", "narrowed")]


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


def test_a_property_a_method_reads_on_its_own_object_gives_what_the_field_does(tmp_path, libraries):
    """`self.address` in a method is `self.getAddress()`: the object is the method's own, known as
    well as in `self.url`, however many properties the read goes through."""
    program = (
        "class Client:\n    def __init__(self):\n        self.url = 'http://own/x'\n"
        "    @property\n    def address(self):\n        return self.url\n"
        "    @property\n    def outer(self):\n        return self.address\n"
        "    def method(self):\n        return self.url\n"
        "    def field(self):\n        requests.get(self.url)\n"
        "    def called(self):\n        requests.get(self.method())\n"
        "    def once(self):\n        requests.get(self.address)\n"
        "    def twice(self):\n        requests.get(self.outer)\n"
        "class Below(Client):\n"
        "    def inherited(self):\n        requests.get(self.address)\n"
    )
    found = _addresses(tmp_path, libraries, program)
    assert set(found) == {
        "Client#field",
        "Client#called",
        "Client#once",
        "Client#twice",
        "Below#inherited",
    }
    assert all(rows == ["own/x resolved"] for rows in found.values()), found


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


_PLAIN = "class Config:\n    def __init__(self, url='http://a/x'):\n        self.url = url\n"


def test_a_value_written_on_an_object_is_one_a_setter_called_on_it_writes(tmp_path, libraries):
    """`config.setUrl(v)`: the object the code writes on holds the value beside the one it was
    made with, and no other object does, whatever the code says of its class."""
    program = (
        _PLAIN + "AT = Config()\nAT.url = 'http://b/x'\nOTHER = Config('http://other/x')\n"
        "GIVEN = Config()\ndef give(c, url):\n    c.url = url\ngive(GIVEN, 'http://b/x')\n"
        "WRITTEN = Config()\ndef typed(c: Config):\n    c.url = 'http://b/x'\ntyped(WRITTEN)\n"
        "CALLED = Config()\nsetattr(CALLED, 'url', 'http://b/x')\n"
        "PLAIN = Config()\nobject.__setattr__(PLAIN, 'url', 'http://b/x')\n"
        "def local():\n    c = Config()\n    c.url = 'http://b/x'\n    requests.get(c.url)\n"
        + _calls(
            at="AT.url",
            other="OTHER.url",
            given="GIVEN.url",
            written="WRITTEN.url",
            called="CALLED.url",
            plain="PLAIN.url",
        )
    )
    both = ["a/x resolved", "b/x resolved"]
    assert _addresses(tmp_path, libraries, program) == {
        **dict.fromkeys(("at", "given", "written", "called", "plain", "local"), both),
        "other": ["other/x resolved"],
    }


def test_a_value_written_on_an_object_not_known_is_no_objects(tmp_path, libraries):
    program = (
        _PLAIN
        + "def change(c):\n    c.url = 'http://b/x'\nCFG = Config()\n"
        + _calls(held="CFG.url")
    )
    assert _addresses(tmp_path, libraries, program) == {"held": ["a/x resolved"]}


def test_a_write_whose_name_is_worked_out_gives_no_value(tmp_path, libraries):
    """`setattr(c, name, v)`: a write by reflection, which names no attribute."""
    program = (
        _PLAIN + "def fill(c, name):\n    setattr(c, name, 'http://b/x')\n"
        "FILLED = Config()\nfill(FILLED, input())\nOTHER = Config()\n"
        "def lost(c, name):\n    setattr(c, name, 'http://c/x')\n"
        + _calls(filled="FILLED.url", other="OTHER.url")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "filled": ["a/x resolved"],
        "other": ["a/x resolved"],
    }


def test_a_method_reads_what_other_code_writes_on_its_object(tmp_path, libraries):
    """`requests.get(self.url)`: each value a setter gives an object of the class, as for
    `X.set(v)`, however the write is made."""
    program = "".join(
        f"class {name}:\n    def __init__(self):\n        self.{name.lower()} = 'http://a/x'\n"
        f"    def go(self):\n        requests.get(self.{name.lower()})\n"
        f"{name.upper()} = {name}()\n" + write + f"{name.upper()}.go()\n"
        for name, write in {
            "Given": "def give(c):\n    c.given = 'http://b/x'\ngive(GIVEN)\n",
            "Typed": "def typed(c: Typed):\n    c.typed = 'http://b/x'\ntyped(TYPED)\n",
            "Called": "setattr(CALLED, 'called', 'http://b/x')\n",
            "Unknown": "def change(c):\n    c.unknown = 'http://b/x'\n",
        }.items()
    )
    both = ["a/x resolved", "b/x resolved"]
    assert _addresses(tmp_path, libraries, program) == {
        "Given#go": both,
        "Typed#go": both,
        "Called#go": both,
        "Unknown#go": ["a/x resolved"],
    }


def test_the_setter_of_a_property_is_what_a_store_calls(tmp_path, libraries):
    """`c.url = v` where the class writes `@url.setter`: that method runs, and what it writes is
    what the object holds."""
    program = (
        "class Config:\n    def __init__(self):\n        self._url = 'http://a/x'\n"
        "    @property\n    def url(self):\n        return self._url\n"
        "    @url.setter\n    def url(self, value):\n        self._url = value\n"
        "SET = Config()\nSET.url = 'http://b/x'\nOTHER = Config()\n"
        + _calls(set_="SET.url", other="OTHER.url")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "set_": ["a/x resolved", "b/x resolved"],
        "other": ["a/x resolved"],
    }


@pytest.mark.parametrize("links, expected", [(12, "a/x resolved"), (400, "unresolved")])
def test_a_value_written_through_many_objects_is_read_or_said_unknown(
    tmp_path, libraries, links, expected
):
    """`X1.a1 = X0.a0`, `X2.a2 = X1.a1`, ...: a long way ends at the walk's own limit, never at
    the interpreter's (`RecursionError`)."""
    chain = "".join(
        f"class C{at}:\n    pass\ndef put{at}(to, value):\n    to.a{at} = value\n"
        f"X{at} = C{at}()\n"
        f"put{at}(X{at}, {f'X{at - 1}.a{at - 1}' if at else repr('http://a/x')})\n"
        for at in range(links + 1)
    )
    program = chain + _calls(last=f"X{links}.a{links}")
    assert _addresses(tmp_path, libraries, program) == {"last": [expected]}


def test_a_value_written_on_an_object_of_another_class_is_not_this_ones(tmp_path, libraries):
    program = (
        _PLAIN + "class Other:\n    pass\ndef change(c):\n    c.url = 'http://b/x'\n"
        "change(Other())\nCFG = Config()\n" + _calls(held="CFG.url")
    )
    assert _addresses(tmp_path, libraries, program) == {"held": ["a/x resolved"]}


def test_a_name_of_a_module_is_not_an_attribute_of_an_object(tmp_path, libraries):
    program = "url = 'http://a/x'\ndef change(c):\n    c.url = 'http://b/x'\n" + _calls(held="url")
    assert _addresses(tmp_path, libraries, program) == {"held": ["a/x resolved"]}


def test_a_write_on_the_class_leaves_no_value_exact(tmp_path, libraries):
    program = (
        "class Shared:\n    url = 'http://a/x'\nSHARED = Shared()\nShared.url = 'http://b/x'\n"
        + _calls(shared="SHARED.url")
    )
    assert _addresses(tmp_path, libraries, program) == {"shared": ["a/x partial", "b/x partial"]}


def test_a_generated_constructor_a_class_below_calls_gives_what_that_call_gives(
    tmp_path, libraries
):
    program = (
        "@dataclass\nclass Config:\n    url: str = 'http://default/x'\n"
        "class Given(Config):\n    def __init__(self):\n        super().__init__(url='http://b/x')\n"
        "class Placed(Config):\n    def __init__(self):\n        super().__init__('http://b/x')\n"
        "class Bare(Config):\n    def __init__(self):\n        super().__init__()\n"
        "GIVEN = Given()\nPLACED = Placed()\nBARE = Bare()\n"
        + _calls(given="GIVEN.url", placed="PLACED.url", bare="BARE.url")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "given": ["b/x resolved"],
        "placed": ["unresolved"],
        "bare": ["default/x resolved"],
    }


def test_a_constructor_that_does_not_run_gives_nothing(tmp_path, libraries):
    program = (
        _PLAIN + "class Own(Config):\n    def __init__(self):\n        self.url = 'http://own/x'\n"
        "OTHER = Config('http://other/x')\nOWN = Own()\n" + _calls(own="OWN.url")
    )
    assert _addresses(tmp_path, libraries, program) == {"own": ["own/x resolved"]}


def test_a_method_the_generated_constructor_runs_writes_after_it(tmp_path, libraries):
    program = (
        "@dataclass\nclass Config:\n    url: str = 'http://default/x'\n"
        "    def __post_init__(self):\n        self.url = 'http://after/x'\n"
        "@dataclass\nclass Fallback:\n    url: str = ''\n"
        "    def __post_init__(self):\n        if not self.url:\n"
        "            self.url = 'http://after/x'\n"
        "CFG = Config()\nGIVEN = Fallback(url='http://given/x')\n"
        + _calls(after="CFG.url", given="GIVEN.url")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "after": ["after/x resolved"],
        "given": ["after/x narrowed", "given/x narrowed"],
    }


def test_an_object_made_from_another_of_its_class_never_has_the_first_ones_value(
    tmp_path, libraries
):
    program = (
        "class Url:\n    def __init__(self, url):\n        self.url = url\n"
        "    def child(self, name):\n        return Url(self.url + name)\n"
        "USERS = Url('http://a').child('/v1').child('/users')\n" + _calls(users="USERS.url")
    )
    assert "a resolved" not in _addresses(tmp_path, libraries, program)["users"]


def test_two_calls_of_a_function_that_makes_an_object_are_two_objects(tmp_path, libraries):
    program = (
        _PLAIN + "def region(name):\n    return Config('http://' + name + '.svc/x')\n"
        "US = region('us')\nEU = region('eu')\n" + _calls(us="US.url", eu="EU.url")
    )
    assert _addresses(tmp_path, libraries, program) == {
        "us": ["us.svc/x resolved"],
        "eu": ["eu.svc/x resolved"],
    }


def test_the_classes_an_object_can_be_of_cost_one_set(tmp_path, libraries):
    """Classes of one family share the set of constructors that end the walk to their objects
    (Home Assistant's entities held 3,314 copies of one set, 1.7 GB). `object` makes no family:
    `object()` builds no relative of a class nothing here builds, whose reads start no walk."""
    classes = "".join(f"class C{one}(Base):\n    pass\nC{one}()\n" for one in range(9))
    program = "MARK = object()\nclass Base:\n    pass\nclass Never:\n    pass\n" + classes
    index = value_index(_resolved(tmp_path, libraries, {"main.py": program}, locked=_CLIENTS))
    reads = index.code.fold(ClassReads)

    assert not reads.constructors_of("app/main/Never#")
    found = [reads.constructors_of(f"app/main/C{one}#") for one in range(9)]
    assert ("app/main/C1#", "<init>") in found[0]
    assert all(one is found[0] for one in found)


def test_a_library_parent_adds_no_value_to_a_field_the_class_begins_with(tmp_path, libraries):
    """`class Client(ABC)`: the parent is not read, and may write a field of its own. A field the
    class itself gives a value from the beginning is not one of those."""
    program = (
        "import abc\nLOOK = 'http://held/x'\n"
        "class Made(abc.ABC):\n    def __init__(self):\n        self.url = LOOK\n"
        "    def go(self):\n        requests.get(self.url)\nMade().go()\n"
        "class Either(requests.Session):\n    def __init__(self, url=None):\n"
        "        self.url = url or LOOK\n"
        "    def go(self):\n        requests.get(self.url)\nEither().go()\n"
        "class OnClass(abc.ABC):\n    url = LOOK\n"
        "    def go(self):\n        requests.get(self.url)\nOnClass().go()\n"
        "class Asks(abc.ABC):\n    def go(self):\n        requests.get(self.url)\n"
        "class Below(Asks):\n    url = LOOK\nBelow().go()\n"
        "@dataclass\nclass Generated(requests.Session):\n    url: str = LOOK\n"
        "def outside():\n    requests.get(Made().url)\n"
        "def generated():\n    requests.get(Generated().url)\n"
    )
    found = _addresses(tmp_path, libraries, program)
    names = ("Made#go", "Either#go", "OnClass#go", "Asks#go", "outside", "generated")
    assert found == {name: ["held/x resolved"] for name in names}


def test_a_library_parent_may_write_a_field_the_class_does_not_begin_with(tmp_path, libraries):
    program = (
        "class Later(requests.Session):\n    def open(self):\n        self.url = 'http://held/x'\n"
        "    def go(self):\n        requests.get(self.url)\nx = Later()\nx.open()\nx.go()\n"
        "class Under(requests.Session):\n    def __init__(self, a):\n        if a:\n"
        "            self.url = 'http://held/x'\n"
        "    def go(self):\n        requests.get(self.url)\nUnder(1).go()\n"
        "class Never(requests.Session):\n    def go(self):\n        requests.get(self.url)\n"
        "Never().go()\n"
    )
    found = _addresses(tmp_path, libraries, program)
    assert found == {
        "Later#go": ["held/x resolved", "unresolved"],
        "Under#go": ["held/x resolved", "unresolved"],
        "Never#go": ["unresolved"],
    }


def test_a_value_handed_through_an_inherited_method_stays_with_its_object(tmp_path, libraries):
    """`fetch` of one class is never handed the address another class gives the method both
    inherit (OI-680): one object runs every method of the path."""
    program = (
        "class Base:\n    def cached(self, url):\n        return self.fetch(url)\n"
        "    def fetch(self, url):\n        requests.get(url)\n"
        "    def own(self):\n        return self.cached('http://base/x')\n"
        "class One(Base):\n    def fetch(self, url):\n        requests.get(url)\n"
        "    def one(self):\n        return self.cached('http://one/x')\n"
        "class Two(Base):\n    def fetch(self, url):\n        requests.get(url)\n"
        "    def two(self):\n        return self.cached('http://two/x')\n"
        "class Three(Base):\n    def three(self):\n        return self.cached('http://three/x')\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "Base#fetch": ["base/x resolved", "three/x resolved"],
        "One#fetch": ["base/x resolved", "one/x resolved"],
        "Two#fetch": ["base/x resolved", "two/x resolved"],
    }


def test_two_overridden_methods_of_one_object_are_of_one_class(tmp_path, libraries):
    """`load` of `Base` runs on no object whose class overrides it, so it is never handed the
    address that class's `address` gives (OI-680)."""
    program = (
        "class Base:\n    def address(self):\n        return 'http://base/x'\n"
        "    def load(self, url):\n        requests.get(url)\n"
        "    def refresh(self):\n        url = self.address()\n        return self.load(url)\n"
        "class Own(Base):\n    def address(self):\n        return 'http://own/x'\n"
        "    def load(self, url):\n        return url\n"
        "class Named(Base):\n    def address(self):\n        return 'http://named/x'\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "Base#load": ["base/x resolved", "named/x resolved"]
    }


def test_a_method_that_calls_itself_ends(tmp_path, libraries):
    """The calls a path crosses on one object can come back to the method they started from."""
    program = (
        "class Base:\n    def walk(self, url):\n        requests.get(url)\n"
        "        self.walk(url)\n        self.other(url)\n"
        "    def other(self, url):\n        self.walk(url)\n"
        "class One(Base):\n    def one(self):\n        self.walk('http://one/x')\n"
        "class Two(Base):\n    def walk(self, url):\n        requests.get(url)\n"
        "        self.other(url)\n"
        "    def two(self):\n        self.walk('http://two/x')\n"
    )
    found = _addresses(tmp_path, libraries, program)
    assert "one/x resolved" in found["Base#walk"] and "two/x resolved" not in found["Base#walk"]
    assert "two/x resolved" in found["Two#walk"] and "one/x resolved" not in found["Two#walk"]


def test_a_chain_of_objects_longer_than_the_stack_is_said_unknown(tmp_path, libraries):
    """`f0` hands `one.below()` to `f1`, which hands its own on: each read asks whose object it
    is on in a walk inside the one before. The levels of all of them count in one `DEPTH_CAP`,
    so a chain longer than the stack is `unresolved`, never `RecursionError`."""
    length = 60
    program = (
        "class Node:\n    def __init__(self, url, below: 'Node'):\n        self.url = url\n"
        "        self._below = below\n"
        "    def address(self):\n        return self.url\n"
        "    def below(self) -> 'Node':\n        return self._below\n"
        f"def f{length}(one: Node):\n    requests.get(one.address())\n"
        + "".join(
            f"def f{at}(one: Node):\n    f{at + 1}(one.below())\n" for at in reversed(range(length))
        )
        + "Node('http://other/x', None)\n"
    )
    assert _addresses(tmp_path, libraries, program) == {f"f{length}": ["unresolved"]}


_LOAD = "    def load(self, url):\n        requests.get(url)\n"


def test_a_function_that_calls_itself_with_what_its_own_parameter_holds_ends(tmp_path, libraries):
    """`read(one.below())`: whose object `one` is depends on the read of `below` being answered,
    so that question is met again inside itself. What the function calls itself with adds no
    address, and does not hide the one a caller gives."""
    program = (
        "class Node:\n    def __init__(self, url, below):\n        self.url = url\n"
        "        self._below = below\n"
        "    def address(self):\n        return self.url\n"
        "    def below(self):\n        return self._below\n"
        "def alone(one):\n    requests.get(one.address())\n    alone(one.below())\n"
        "def given(one):\n    requests.get(one.address())\n    given(one.below())\n"
        "given(Node('http://top/x', None))\n"
        "class Reader:\n    @classmethod\n    def read(cls, one):\n"
        "        if isinstance(one, Node):\n            for child in one.below():\n"
        "                requests.get(child.address())\n                cls.read(child)\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "alone": ["unresolved"],
        "given": ["top/x resolved", "unresolved"],
        "Reader#read": ["unresolved"],
    }


@pytest.mark.parametrize(
    ("base", "below"),
    [
        ("    url = 'http://base/x'\n", "    url = 'http://{}/x'\n"),
        (
            "    def __init__(self, url):\n        self.url = url\n",
            "    def __init__(self):\n        super().__init__('http://{}/x')\n",
        ),
        (
            "    @property\n    def url(self):\n        return 'http://base/x'\n",
            "    @property\n    def url(self):\n        return 'http://{}/x'\n",
        ),
    ],
    ids=["class attribute", "field", "property"],
)
def test_what_a_method_reads_and_hands_on_is_of_one_object(tmp_path, libraries, base, below):
    """`self.load(self.url)`: the object whose `url` is read is the one whose `load` runs."""
    program = (
        f"class Base:\n{base}    def refresh(self):\n        self.through(self.url)\n"
        f"    def through(self, url):\n        self.load(url)\n{_LOAD}"
        f"class One(Base):\n{below.format('one')}{_LOAD}"
        f"class Two(Base):\n{below.format('two')}{_LOAD}"
        "Base('http://base/x').refresh()\nOne().refresh()\nTwo().refresh()\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "Base#load": ["base/x resolved"],
        "One#load": ["one/x resolved"],
        "Two#load": ["two/x resolved"],
    }


def test_a_function_made_in_a_method_is_of_that_methods_object(tmp_path, libraries):
    program = (
        "def retry(func):\n    return func()\n"
        "class Base:\n    def cached(self, url):\n"
        "        def attempt():\n            return self.load(url)\n"
        "        retry(attempt)\n"
        "    def later(self, url):\n        retry(lambda: self.load(url))\n" + _LOAD + "class One("
        "Base):\n"
        + _LOAD
        + "    def one(self):\n        self.cached('http://one/x')\n        self.later('http://one/y')\n"
        "class Two(Base):\n    def two(self):\n"
        "        self.cached('http://two/x')\n        self.later('http://two/y')\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "Base#load": ["two/x resolved", "two/y resolved"],
        "One#load": ["one/x resolved", "one/y resolved"],
    }


@pytest.mark.parametrize(("mark", "own"), [("classmethod", "cls, "), ("staticmethod", "")])
def test_a_method_of_the_class_is_run_by_the_class_that_has_it(tmp_path, libraries, mark, own):
    fetch = f"    @{mark}\n    def fetch({own}url):\n        requests.get(url)\n"
    program = (
        "class Base:\n    @classmethod\n    def cached(cls, url):\n        cls.fetch(url)\n"
        f"{fetch}class One(Base):\n{fetch}class Two(Base):\n    pass\n"
        "One.cached('http://one/x')\nTwo.cached('http://two/x')\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "Base#fetch": ["two/x resolved"],
        "One#fetch": ["one/x resolved"],
    }


def test_a_parents_method_runs_on_the_objects_whose_class_calls_it(tmp_path, libraries):
    """`super().load(url)` in `One` runs `Base.load` on a `One`, and on no `Two`."""
    program = (
        f"class Base:\n    def cached(self, url):\n        self.load(url)\n{_LOAD}"
        "class One(Base):\n    def load(self, url):\n        super().load(url)\n"
        "    def one(self):\n        self.cached('http://one/x')\n"
        f"class Two(Base):\n{_LOAD}    def two(self):\n        self.cached('http://two/x')\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "Base#load": ["one/x resolved"],
        "Two#load": ["two/x resolved"],
    }


def test_a_method_reads_no_address_of_an_override_its_object_does_not_have(tmp_path, libraries):
    program = (
        "class Base:\n    def address(self):\n        return 'http://base/x'\n"
        "    def load(self):\n        requests.get(self.address())\n"
        "class One(Base):\n    def address(self):\n        return 'http://one/x'\n"
        "    def load(self):\n        requests.get('http://own/x')\n"
        "class Two(Base):\n    def address(self):\n        return 'http://two/x'\n"
    )
    assert _addresses(tmp_path, libraries, program) == {
        "Base#load": ["base/x resolved", "two/x resolved"],
        "One#load": ["own/x resolved"],
    }
