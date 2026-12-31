"""A call on a type no chain of a catalog can be on is not walked back from
(`shapes/chain_types.py`, spec 2026-12-30 §2): one rule, for JVM facts and for Python source.

The catalog names its last call by the method alone (`send`), as the shipped ones do, so every
`send` of the module could be its own. Each test counts the walks back that were started, and
reads the rows."""

from pathlib import Path

import pytest
from test_call_engines import _call, _declared_method, _fluent_catalog, _resolve_fluent_walked
from test_declared_receivers import _installed
from test_fastapi_routes import _resolved

from sextant.application.resolve.shapes import chains
from sextant.domain.facts import CallArgument, MethodReturnFact, SymbolFact
from sextant.domain.symbols import method_descriptor

_STEP_JVM = "(Ljava/lang/String;)Lcom/acme/chain/Step;"
_START_KIND = "virtual"
_CLIENT, _STEP = "com/acme/chain/Client#", "com/acme/chain/Step#"
_MATCHES = {
    "roots": [
        {
            "owner": "com.acme.chain.Client",
            "method": "start",
            "captures": {"http_method": "GET", "url": "arg0"},
        }
    ],
    "steps": [{"method": "tag"}],
    "terminal": ["send"],
}
_APP = "com/acme/app/App#"
_MODULE = "sextant-jvm maven com.acme:app 1.0 "


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The method each walk back starts in."""
    found: list[str] = []
    read = chains.producer_paths

    def counted(index, terminal, *rest):
        found.append(str(terminal["caller"]).split("#")[-1].split("(")[0])
        return read(index, terminal, *rest)

    monkeypatch.setattr(chains, "producer_paths", counted)
    return found


def _typed(fact, descriptor: str):
    return fact.model_copy(
        update={"target": fact.target.model_copy(update={"descriptor": descriptor})}
    )


def _start(caller: str, ordinal: int, result: int):
    path = [CallArgument(kind="string", value="/orders")]
    return _typed(
        _call(caller, _CLIENT, "start", ordinal, 90, result, path, _START_KIND), _STEP_JVM
    )


def _jvm(tmp_path: Path, owner: str, *more) -> list[str]:
    """The callers with a row, where `base()` starts the chain and returns it, `finish()` sends
    what `base()` gives on a value of the type `owner`."""
    base = _MODULE + method_descriptor(_APP, "base", "()Lcom/acme/chain/Step;")
    finish = _MODULE + method_descriptor(_APP, "finish", "()V")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _APP, construct_kind="class"),
        _declared_method(_APP, "base", "()Lcom/acme/chain/Step;"),
        _declared_method(_APP, "finish", "()V"),
        _start(base, 0, 1),
        MethodReturnFact(
            document_id="doc_1",
            method=base,
            ordinal=1,
            value=CallArgument(kind="unresolved", source=1),
        ),
        _typed(
            _call(finish, _APP, "base", 0, None, 2, invoke_kind="static"),
            "()Lcom/acme/chain/Step;",
        ),
        _call(finish, owner, "send", 1, 2, 3),
        *more,
    ]
    workspace = _resolve_fluent_walked(tmp_path, facts, _fluent_catalog(_MATCHES))
    rows = [str(row["path"]) for row in workspace.query("endpoints")]
    workspace.close()
    return rows


def test_a_jvm_call_on_the_chains_type_is_walked_back(tmp_path: Path, started: list[str]):
    assert _jvm(tmp_path, _STEP) == ["/orders"]
    assert started == ["finish"]


_CHAINLIB = {
    "chainlib/__init__.py": """
from typing import Any, Self
class Base:
    def send(self) -> int: ...
class Step(Base):
    def tag(self, name: str) -> 'Other | None': ...
    def again(self) -> Self: ...
class Below(Step): ...
class Other(Base): ...
class Client:
    def start(self, path: str) -> Step: ...
class Post:
    def send(self) -> int: ...
""",
    "chainlib/py.typed": "",
}
_CATALOG = """
id: chainlib
displayName: chainlib
style: fluent
protocol: http
direction: outbound
detect: { coordinates: [chainlib] }
measured:
  - { artifact: chainlib, versions: ["1.0"], identity: reported, by: tests }
matches:
  roots:
    - { owner: chainlib.Client, method: start, captures: { http_method: GET, url: arg0 } }
  steps: [{ method: tag }]
  terminal: [send]
"""
_APP_TEXT = """
from chainlib import Base, Below, Client, Other, Post, Step
def base() -> Step:
    return Client().start('/orders')
"""


def _python(
    tmp_path: Path,
    text: str,
    library: dict[str, str] | None = None,
    catalog: str = _CATALOG,
    app: str | None = None,
) -> list[str]:
    catalogs = tmp_path / "catalogs"
    catalogs.mkdir()
    (catalogs / "chainlib.yml").write_text(catalog, encoding="utf-8")
    root = _installed(tmp_path / "site", "chainlib", library or _CHAINLIB)
    workspace = _resolved(
        tmp_path,
        (root,),
        {"main.py": (_APP_TEXT if app is None else app) + text},
        catalogs=catalogs,
        locked={"chainlib": "1.0"},
    )
    rows = [str(row["path"]) for row in workspace.query("endpoints")]
    workspace.close()
    return rows


def test_a_call_on_another_type_is_not_walked_back(tmp_path: Path, started: list[str]):
    """`Post.send` has the name of the chain's last call and no part in the chain."""
    text = "def finish():\n    base().send()\ndef other(post: Post):\n    post.send()\n"
    assert _python(tmp_path, text) == ["/orders"]
    assert started == ["finish"]


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("def finish(b: Base):\n    b.send()\n", id="a parent"),
        pytest.param("def finish(b: Below):\n    b.send()\n", id="a class below"),
        pytest.param("def finish(b: Other):\n    b.send()\n", id="what a step gives"),
        pytest.param("def finish(b):\n    b.send()\n", id="no known type"),
    ],
)
def test_a_call_on_a_type_the_chain_can_be_on_is_walked_back(
    tmp_path: Path, started: list[str], written: str
):
    text = f"{written}def main():\n    finish(base().tag('a'))\n"
    _python(tmp_path, text)
    assert started == ["finish"]


@pytest.mark.parametrize("gives", ["", " -> Any"], ids=["not written", "Any"])
def test_a_chain_call_that_gives_no_known_type_leaves_every_call_walked(
    tmp_path: Path, started: list[str], gives: str
):
    """What `tag` gives could be any type, `Post` too."""
    library = {
        **_CHAINLIB,
        "chainlib/__init__.py": _CHAINLIB["chainlib/__init__.py"].replace(
            " -> 'Other | None'", gives
        ),
    }
    text = "def finish(p: Post):\n    p.send()\ndef main():\n    finish(base().tag('a'))\n"
    _python(tmp_path, text, library)
    assert started == ["finish"]


def test_a_type_with_a_parent_not_read_is_walked_back(tmp_path: Path, started: list[str]):
    """`Mine` may be below the chain's type: its parent is a value nothing here reads."""
    text = (
        "from elsewhere import make\nclass Mine(make()):\n    def send(self) -> int: ...\n"
        "def finish(m: Mine):\n    m.send()\ndef main():\n    base()\n"
    )
    _python(tmp_path, text)
    assert started == ["finish"]


def test_a_call_on_a_protocol_the_chains_type_has_is_walked_back(
    tmp_path: Path, started: list[str]
):
    text = (
        "from typing import Protocol\nclass Sends(Protocol):\n    def send(self) -> int: ...\n"
        "def finish(s: Sends):\n    s.send()\ndef main():\n    finish(base())\n"
    )
    _python(tmp_path, text)
    assert started == ["finish"]


def test_a_jvm_call_on_another_type_is_not_walked_back(tmp_path: Path, started: list[str]):
    """The parents of both types are read here, so neither can be the other."""
    post = "com/acme/app/Post#"
    read = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + one, construct_kind="class")
        for one in (_CLIENT, _STEP, post)
    ]
    assert _jvm(tmp_path, post, *read) == []
    assert started == []


def test_a_step_named_on_one_type_says_nothing_of_the_same_name_elsewhere(
    tmp_path: Path, started: list[str]
):
    """`tag` is a chain call on a `Client` alone, so what `Step.tag` gives is not asked."""
    library = {
        **_CHAINLIB,
        "chainlib/__init__.py": _CHAINLIB["chainlib/__init__.py"].replace(
            " -> 'Other | None'", " -> Any"
        ),
    }
    text = "def finish(p: Post):\n    p.send()\ndef main():\n    base().tag('a')\n"
    catalog = _CATALOG.replace("{ method: tag }", "{ owner: chainlib.Client, method: tag }")
    _python(tmp_path, text, library, catalog)
    assert started == []


def test_a_chain_call_that_gives_the_classs_type_variable_is_read(
    tmp_path: Path, started: list[str]
):
    library = {
        **_CHAINLIB,
        "chainlib/__init__.py": _CHAINLIB["chainlib/__init__.py"]
        .replace(
            "class Step(Base):",
            "class Rows[T]:\n    def tag(self, name: str) -> T: ...\nclass Step(Rows[Other], Base):",
        )
        .replace("    def tag(self, name: str) -> 'Other | None': ...\n", ""),
    }
    text = "def finish(p: Post, o: Other):\n    p.send()\n    o.send()\ndef main():\n    base().tag('a')\n"
    _python(tmp_path, text, library)
    assert started == ["finish"]


def test_a_jvm_step_called_through_a_parent_says_what_the_chain_gives(
    tmp_path: Path, started: list[str]
):
    """`tag` is called through `Base`, the parent of `Step`, so an `Other` is on the chain."""
    base, other = "com/acme/chain/Base#", "com/acme/chain/Other#"
    caller = _MODULE + method_descriptor(_APP, "more", "()V")
    read = [
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + one,
            construct_kind="class",
            superclass=base if one == _STEP else None,
        )
        for one in (_CLIENT, _STEP, base, other)
    ]
    tag = _typed(_call(caller, base, "tag", 0, 90, 1), "()Lcom/acme/chain/Other;")
    _jvm(tmp_path, other, *read, _declared_method(_APP, "more", "()V"), tag)
    assert started == ["finish"]


@pytest.mark.parametrize(
    ("library", "text"),
    [
        pytest.param(
            "class Step:\n    def send(self) -> int: ...\n"
            "class Later:\n    def __await__(self) -> Generator[Any, None, Step]: ...\n"
            "class Client:\n    def start(self, path: str) -> Later: ...\n",
            "async def base() -> Step:\n    return await Client().start('/orders')\n"
            "async def finish():\n    r = await base()\n    r.send()\n",
            id="its own __await__",
        ),
        pytest.param(
            "class Step:\n    def send(self) -> int: ...\n"
            "class Later(Coroutine[Any, Any, Step]): ...\n"
            "class Client:\n    def start(self, path: str) -> Later: ...\n",
            "async def base() -> Step:\n    return await Client().start('/orders')\n"
            "async def finish():\n    r = await base()\n    r.send()\n",
            id="a class below Coroutine",
        ),
        pytest.param(
            "class Step:\n    def send(self) -> int: ...\n"
            "class Client:\n    async def start(self, path: str) -> Step: ...\n",
            "async def base() -> Step:\n    return await Client().start('/orders')\n"
            "async def finish():\n    r = await base()\n    r.send()\n",
            id="an async function",
        ),
        pytest.param(
            "class Step:\n    def send(self) -> int: ...\n"
            "class Client:\n    def start(self, path: str): ...\n",
            "def base() -> Step:\n    return Client().start('/orders')\n"
            "def finish():\n    base().send()\n",
            id="a start with no written return",
        ),
        pytest.param(
            "class Step: ...\nclass Mix:\n    def send(self) -> int: ...\n"
            "class Client:\n    def start(self, path: str) -> Step: ...\n",
            "from chainlib import Mix\nclass Both(Step, Mix): ...\ndef finish(m: Mix):\n    m.send()\n"
            "def main():\n    finish(Client().start('/orders'))\n",
            id="a class below both types",
        ),
        pytest.param(
            "class Step:\n    def send(self) -> int: ...\n"
            "def dec(f: Any) -> Any: ...\n"
            "class Client:\n    @dec\n    def start(self, path: str) -> int: ...\n",
            "def base() -> Step:\n    return Client().start('/orders')\n"
            "def finish():\n    base().send()\n",
            id="a decorated start",
        ),
    ],
)
def test_a_chain_past_a_type_that_says_less_keeps_its_row(
    tmp_path: Path, started: list[str], library: str, text: str
):
    head = "from collections.abc import Coroutine, Generator\nfrom typing import Any\n"
    files = {"chainlib/__init__.py": head + library, "chainlib/py.typed": ""}
    assert _python(tmp_path, text, files, app="from chainlib import Client, Step\n") == ["/orders"]
    assert started == ["finish"]


def test_a_jvm_type_whose_parents_have_no_one_order_is_one_of_them(
    tmp_path: Path, started: list[str]
):
    """`class Step implements Sends, Taggable`, `interface Taggable extends Sends`: legal Java
    that Python's order of parents has no answer for."""
    sends, taggable = "com/acme/chain/Sends#", "com/acme/chain/Taggable#"
    parents = {_STEP: [sends, taggable], taggable: [sends], sends: [], _CLIENT: []}
    read = [
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + one, construct_kind="class", interfaces=above
        )
        for one, above in parents.items()
    ]
    assert _jvm(tmp_path, sends, *read) == ["/orders"]
    assert started == ["finish"]


def test_a_jvm_start_that_gives_no_type_leaves_every_call_walked(
    tmp_path: Path, started: list[str], monkeypatch: pytest.MonkeyPatch
):
    """The start call's facts name nothing it gives, so what the chain is on is not known."""
    monkeypatch.setitem(globals(), "_STEP_JVM", "(Ljava/lang/String;)V")
    monkeypatch.setitem(globals(), "_START_KIND", "static")
    post = "com/acme/app/Post#"
    read = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + one, construct_kind="class")
        for one in (_CLIENT, _STEP, post)
    ]
    _jvm(tmp_path, post, *read)
    assert started == ["finish"]
