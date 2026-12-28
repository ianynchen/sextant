"""`PythonScanner` part 4 (spec 2026-11-06 §3e "Libraries"): library signatures and types,
read from the project's installed environment and from the pinned typeshed copy.

Every environment is a fake one built in `tmp_path`: a `site-packages` folder with a
`*.dist-info` per distribution and the distribution's files. Nothing is installed,
imported or run."""

import sys
from pathlib import Path

import pytest

from sextant.application.ports.detector import LibraryRoot
from sextant.application.ports.scanner import ScanRequest
from sextant.domain.closed_sets import ConstructKind
from sextant.domain.factfile import read_fact_tree
from sextant.domain.facts import (
    CallArgument,
    CallSiteFact,
    SymbolFact,
    TypeHeaderFact,
)
from sextant.domain.symbols import bare_descriptor
from sextant.ingress.detect.python import PythonDetector
from sextant.ingress.extract.python.libraries import Libraries
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.scanner import PythonScanner
from sextant.resources import typeshed_dir

COMMIT = (typeshed_dir() / "COMMIT").read_text(encoding="utf-8").strip()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _install(site: Path, name: str, version: str, files: dict[str, str]) -> LibraryRoot:
    """A distribution as an installer leaves it: its files, and a `.dist-info` whose
    `RECORD` lists them."""
    info = site / f"{name}-{version}.dist-info"
    _write(info / "METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n\n")
    for relative, text in files.items():
        _write(site / relative, text)
    record = [f"{relative},sha256=x,1" for relative in files]
    record += [f"{info.name}/METADATA,,", f"{info.name}/RECORD,,"]
    _write(info / "RECORD", "\n".join(record) + "\n")
    return LibraryRoot(coordinate=name, version=version, archive=site)


def _scan(tmp_path: Path, files: dict[str, str], libraries: tuple[LibraryRoot, ...]):
    root = tmp_path / "src"
    for relative, text in files.items():
        _write(root / relative, text)
    out = tmp_path / "facts"
    report = PythonScanner().scan(
        ScanRequest(
            module_id="shop",
            coordinates="shop",
            version="1.0.0",
            classes_dir=root,
            out_dir=out,
            dependency_archives=libraries,
        )
    )
    return report, read_fact_tree(out)


def _sites(tree, method_prefix: str) -> list[CallSiteFact]:
    return [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, CallSiteFact) and bare_descriptor(fact.caller).startswith(method_prefix)
    ]


def _library_symbols(tree) -> dict[str, str | None]:
    """Each library type's header (D00 §5 `type_header`), bare, with its `origin`. A
    library writes no document and no `symbol` fact of its own: the test says so too."""
    assert not any(document.origin is not None for _, document, _ in tree)
    return {
        bare_descriptor(fact.symbol): fact.origin
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, TypeHeaderFact)
    }


def _header_document(tree):
    (found,) = [document for _, document, _ in tree if document.header_only]
    return found


_FASTAPI = {
    "fastapi/__init__.py": "from .routing import APIRouter as APIRouter\n",
    "fastapi/routing.py": (
        "class APIRouter:\n    def get(self, path: str):\n        return path\n"
    ),
    "fastapi/py.typed": "",
}


def test_reexported_name_resolves_to_defining_symbol(tmp_path: Path):
    """`fastapi.APIRouter` is a re-export of `fastapi.routing.APIRouter`: every way the
    module names it gives the defining symbol (ruling R4 spelling), and the library's own
    facts carry the distribution as their origin."""
    fastapi = _install(tmp_path / "site", "fastapi", "0.115.0", _FASTAPI)

    _, tree = _scan(
        tmp_path,
        {
            "app/main.py": (
                "import fastapi\n"
                "from fastapi import APIRouter\n"
                "a = APIRouter()\n"
                "b = fastapi.APIRouter()\n"
                "def handler(router: APIRouter):\n"
                "    return router\n"
            )
        },
        (fastapi,),
    )

    calls = [(s.target.owner, s.target.name) for s in _sites(tree, "app/main#<clinit>")]
    assert calls == [("fastapi/routing#", "APIRouter"), ("fastapi/routing#", "APIRouter")]
    (handler,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact)
        and bare_descriptor(fact.symbol).startswith("app/main#handler")
    ]
    assert handler.signature is not None
    assert handler.signature.parameters[0].type.symbol == "fastapi/routing/APIRouter#"
    library = _library_symbols(tree)
    assert library["fastapi/routing/APIRouter#"] == "fastapi"
    assert "fastapi/APIRouter#" not in library


def test_a_reexported_class_named_as_a_package_in_another_case_is_the_class(tmp_path: Path):
    """`from slackish import App` where `slackish/__init__.py` re-exports `App` from the
    package `slackish/app` (slack_bolt's shape): on a file system that ignores case (macOS),
    the folder `slackish/app` must not be found as the submodule `slackish/App`. The name is
    the class it re-exports (a fix U5 kept)."""
    slackish = _install(
        tmp_path / "site",
        "slackish",
        "1.0.0",
        {
            "slackish/__init__.py": "from .app import App\n",
            "slackish/app/__init__.py": "from .app import App\n",
            "slackish/app/app.py": "class App:\n    def dispatch(self, r):\n        return r\n",
            "slackish/py.typed": "",
        },
    )

    _, tree = _scan(
        tmp_path,
        {"app/main.py": "from slackish import App\ndef handler(a: App):\n    return a\n"},
        (slackish,),
    )

    (handler,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact)
        and bare_descriptor(fact.symbol).startswith("app/main#handler")
    ]
    assert handler.signature is not None
    assert handler.signature.parameters[0].type.symbol == "slackish/app/app/App#"


def test_a_name_the_package_binds_is_its_attribute_not_the_submodule(tmp_path: Path):
    """`from tenacity import retry`: `tenacity/__init__.py` imports from its submodule
    `retry` and then defines `def retry`, which overwrites the submodule attribute Python set
    (Python's import semantics): the name is the function. A package that binds the submodule
    itself (`from . import stop`), or assigns it (`wait = _wait`, `os`'s `path = _path`; the
    value is not followed) gives the submodule."""
    retryish = _install(
        tmp_path / "site",
        "retryish",
        "1.0.0",
        {
            "retryish/__init__.py": "from .retry import retry_base\nfrom . import stop\n"
            "from . import wait as _wait\nwait = _wait\n"
            "def retry(*a):\n    return a\n",
            "retryish/retry.py": "class retry_base:\n    pass\n",
            "retryish/stop.py": "def never():\n    return 1\n",
            "retryish/wait.py": "def fixed():\n    return 1\n",
            "retryish/py.typed": "",
        },
    )

    _, tree = _scan(
        tmp_path,
        {
            "app/main.py": "from retryish import retry, stop, wait\n"
            "def run():\n    retry(1)\n    stop.never()\n    wait.fixed()\n"
        },
        (retryish,),
    )

    calls = [(s.target.owner, s.target.name) for s in _sites(tree, "app/main#run")]
    assert calls == [
        ("retryish#", "retry"),
        ("retryish/stop#", "never"),
        ("retryish/wait#", "fixed"),
    ]


def test_a_package_attribute_follows_pythons_order_of_bindings(tmp_path: Path):
    """What `from pk import name` gives is the package's attribute after its `__init__` ran,
    each shape checked against real Python 3: a `def late` followed by `from .late import y`
    is the submodule (loading it sets the attribute last); a star import that exports `slug`
    is the function; `cfg = Cfg()` over a submodule `cfg` is that value, never the submodule
    (its type is not written, so its call names no owner); `path = _path`, `_path` the
    submodule, is the submodule (the assigned name read one step, as an alias is)."""
    pk = _install(
        tmp_path / "site",
        "pk",
        "1.0.0",
        {
            "pk/__init__.py": "from . import cfg as _c\n"
            "class Cfg:\n    def get(self):\n        return 1\n"
            "def late():\n    return 1\n"
            "from .late import y\n"
            "from .slug import *\n"
            "cfg = Cfg()\n"
            "from . import path as _path\npath = _path\n",
            "pk/late.py": "y = 1\ndef run():\n    return 1\n",
            "pk/slug.py": "__all__ = ['slug']\ndef slug(t):\n    return t\n",
            "pk/cfg.py": "def get():\n    return 1\n",
            "pk/path.py": "def join(a):\n    return a\n",
            "pk/py.typed": "",
        },
    )

    _, tree = _scan(
        tmp_path,
        {
            "app/main.py": "from pk import late, slug, cfg, path\n"
            "def run():\n    late.run()\n    slug('t')\n    cfg.get()\n    path.join('a')\n"
        },
        (pk,),
    )

    calls = [(s.target.owner, s.target.name) for s in _sites(tree, "app/main#run")]
    assert calls == [
        ("pk/late#", "run"),
        ("pk/slug#", "slug"),
        (None, "get"),
        ("pk/path#", "join"),
    ]


def test_uninstalled_library_has_no_symbols_and_is_reported(tmp_path: Path):
    """A declared library missing from the environment gives no symbols, so the name
    stays as its import line writes it, and the detector says why."""
    project = tmp_path / "project"
    _write(
        project / "pyproject.toml",
        '[project]\nname = "shop"\nversion = "1"\ndependencies = ["fastapi", "httpx"]\n',
    )
    _write(project / "shop" / "__init__.py", "from fastapi import APIRouter\nr = APIRouter()\n")
    environment = project / ".venv"
    _write(environment / "pyvenv.cfg", "home = /usr/bin\n")
    site = environment / "lib" / "python3.12" / "site-packages"
    _install(site, "httpx", "0.27.0", {"httpx/__init__.py": "", "httpx/py.typed": ""})

    model = PythonDetector().detect(project)

    assert "fastapi is not installed in the scanned environment" in model.notes
    assert not any(note.startswith("httpx") for note in model.notes)
    (module,) = model.modules
    assert [library.coordinate for library in module.dependency_archives] == ["httpx"]

    _, tree = _scan(
        tmp_path,
        {"shop/__init__.py": "from fastapi import APIRouter\nr = APIRouter()\n"},
        module.dependency_archives,
    )
    (call,) = _sites(tree, "shop#<clinit>")
    assert (call.target.owner, call.target.name) == ("fastapi#", "APIRouter")
    assert not any(origin == "fastapi" for origin in _library_symbols(tree).values())
    # `fastapi#`, the owner its import line gives, is in no library the scan holds.
    assert _header_document(tree).type_headers_unlocated >= 1


_REQUESTS = {
    "requests/__init__.py": "from .api import get\n",
    "requests/api.py": "def get(url, params=None, **kwargs):\n    pass\n",
    "requests/models.py": "class Response:\n    def json(self):\n        pass\n",
}


def test_typeshed_gives_requests_types_with_provenance(tmp_path: Path):
    """`requests` ships no types (no `py.typed`), so its typeshed stubs are read in its
    place: the re-export, the return type of `get`, and each fact's provenance."""
    requests = _install(tmp_path / "site", "requests", "2.33.1", _REQUESTS)

    _, tree = _scan(
        tmp_path,
        {
            "app/client.py": (
                "import requests\n"
                "def fetch(url: str):\n"
                "    response = requests.get(url)\n"
                "    return response.json()\n"
            )
        },
        (requests,),
    )

    get, json = _sites(tree, "app/client#fetch")
    assert (get.target.owner, get.target.name) == ("requests/api#", "get")
    assert (json.target.owner, json.target.name) == ("requests/models/Response#", "json")
    assert json.receiver == get.result
    library = _library_symbols(tree)
    stubs = f"typeshed@{COMMIT}/requests@~=2.33.0"
    assert library["requests/models/Response#"] == stubs
    assert library["requests/api#"] == stubs
    header = _header_document(tree)
    assert header.origin_tier == "dependency"
    assert header.relative_path == "<environment>"


def _argument(kind: str, value: object = None, keyword: str | None = None) -> CallArgument:
    return CallArgument(kind=kind, value=value, keyword=keyword)  # type: ignore[arg-type]


def test_overload_is_chosen_by_argument_types_else_a_closed_list(tmp_path: Path):
    """`subprocess.run` (typeshed, `@overload`): `text=True` picks the overload for text,
    as a type checker picks the first one the argument types match; an argument of
    unknown type that decides between overloads gives the closed list of what the
    matching overloads return, `narrowed`."""
    libraries = Libraries((), typeshed_dir())
    command = CallArgument(kind="array", elements=[_argument("string", "ls")])

    chosen = libraries.call_returns(
        "subprocess#", "run", [command, _argument("boolean", True, "text")]
    )
    unknown = libraries.call_returns(
        "subprocess#", "run", [command, _argument("unresolved", None, "text")]
    )

    completed = "subprocess/CompletedProcess#"
    assert chosen is not None
    assert chosen.resolution == "resolved"
    assert [(t.symbol, [a.symbol for a in t.arguments]) for t in chosen.types] == [
        (completed, ["builtins/str#"])
    ]
    assert unknown is not None
    assert unknown.resolution == "narrowed"
    assert [(t.symbol, [a.symbol for a in t.arguments]) for t in unknown.types] == [
        (completed, ["builtins/str#"]),
        (completed, ["builtins/bytes#"]),
        (completed, ["typing/Any#"]),
    ]


def test_a_read_of_a_library_class_member_is_a_read_on_the_object(tmp_path: Path):
    """The typed library writes `Enum.value` as a function below a property decorator of its own,
    and `Popen.kill` as a method: a read of either is a read on the object, whose class the resolver finds."""
    _, tree = _scan(
        tmp_path,
        {
            "app/main.py": "from enum import Enum\nfrom subprocess import Popen\n"
            "class Tone(Enum):\n    LOW = 'low'\n"
            "def g(x): ...\n"
            "def f(tone: Tone, job: Popen):\n    g(tone.value)\n    g(job.kill)\n"
        },
        (),
    )

    reads = [
        (site.target.owner, site.target.name) for site in _sites(tree, "app/main#f(") if site.read
    ]
    assert reads == [(None, "value"), (None, "kill")]


def test_a_library_call_result_names_the_owner_of_the_next_call(tmp_path: Path):
    """The one chosen overload's return type is the owner of a call on the result, as a
    compiler's return type would be; a closed list leaves the owner to the resolver."""
    _, tree = _scan(
        tmp_path,
        {
            "app/run.py": (
                "import subprocess\n"
                "def go(flag):\n"
                "    done = subprocess.run(['ls'], text=True)\n"
                "    done.check_returncode()\n"
                "    either = subprocess.run(['ls'], text=flag)\n"
                "    either.check_returncode()\n"
            )
        },
        (),
    )

    run, check, run_again, check_again = _sites(tree, "app/run#go")
    assert (run.target.owner, run.target.name) == ("subprocess#", "run")
    assert check.target.owner == "subprocess/CompletedProcess#"
    assert check.receiver == run.result
    assert check_again.target.owner is None
    assert check_again.receiver == run_again.result


# Fix round 1.


def _returns(found) -> tuple[str, list[tuple[str, list[str]]]] | None:
    if found is None:
        return None
    return found.resolution, [(t.symbol, [a.symbol for a in t.arguments]) for t in found.types]


def test_an_alias_is_read_to_its_literals_so_a_binary_mode_opens_a_binary_file():
    """`open(path, 'rb')`: the text overload's `mode: OpenTextMode` is an alias of
    `Literal[...]` unions, read through, so `'rb'` does not fit it and the binary reading
    overload is the one chosen. A mode of unknown type leaves the closed list."""
    libraries = Libraries((), typeshed_dir())

    binary = libraries.call_returns(
        "builtins#", "open", [_argument("string", "x"), _argument("string", "rb")]
    )
    text = libraries.call_returns("builtins#", "open", [_argument("string", "x")])
    unknown = libraries.call_returns(
        "builtins#", "open", [_argument("string", "x"), _argument("unresolved")]
    )

    assert _returns(binary) == ("resolved", [("_io/BufferedReader#", [])])
    assert _returns(text) == ("resolved", [("_io/TextIOWrapper#", [])])
    assert unknown is not None and unknown.resolution == "narrowed"


def _written(typed) -> object:
    """A type as nested (symbol, arguments), bare."""
    if not typed.arguments:
        return bare_descriptor(typed.symbol)
    return (bare_descriptor(typed.symbol), [_written(a) for a in typed.arguments])


_RECURSIVE = {
    "rec/__init__.py": (
        "from typing import TypeAlias, Union\n"
        "class Base: ...\n"
        "Plain: TypeAlias = Union[Base, list[Plain], dict[Plain, Plain]]\n"
        "A: TypeAlias = list[B]\n"
        "B: TypeAlias = dict[str, A]\n"
        "type Tree = list[Tree] | Base\n"
        "class Value:\n"
        "    def plain(self) -> Plain: ...\n"
        "    def a(self) -> A: ...\n"
        "    def tree(self) -> Tree: ...\n"
    ),
    "rec/py.typed": "",
}


def test_a_recursive_alias_is_written_as_its_name_where_it_names_itself(tmp_path: Path):
    """`Plain = Union[Base, list[Plain], ...]` (cel-expr-python's `PlainValue`): read through
    once, and where the alias names itself again it is written as the code writes it, its
    name. So are aliases that name each other (`A = list[B]; B = dict[str, A]`) and the
    `type` statement. The header stays the size of what the stub writes."""
    rec = _install(tmp_path / "site", "rec", "1.0", _RECURSIVE)
    _, tree = _scan(
        tmp_path,
        {"app/main.py": "from rec import Value\ndef use(v: Value):\n    return v.a()\n"},
        (rec,),
    )
    (header,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, TypeHeaderFact) and bare_descriptor(fact.symbol) == "rec/Value#"
    ]
    returns = {method.name: _written(method.returns) for method in header.methods}

    assert len(header.model_dump_json()) < 4000
    assert returns["plain"] == (
        "typing/Union#",
        [
            "rec/Base#",
            ("builtins/list#", ["rec/Plain#"]),
            ("builtins/dict#", ["rec/Plain#", "rec/Plain#"]),
        ],
    )
    assert returns["a"] == ("builtins/list#", [("builtins/dict#", ["builtins/str#", "rec/A#"])])
    assert returns["tree"] == ("typing/Union#", [("builtins/list#", ["rec/Tree#"]), "rec/Base#"])


_NON_RECURSIVE = {
    "nr/__init__.py": (
        "from typing import TypeAlias, Union\n"
        "NR: TypeAlias = list[int]\n"
        "C: TypeAlias = list[str]\n"
        "A: TypeAlias = list[C]\n"
        "B: TypeAlias = dict[str, C]\n"
        "X: TypeAlias = Union[A, B]\n"
        "class Value:\n"
        "    def twice(self, a: NR, b: NR) -> dict[NR, NR]: ...\n"
        "    def diamond(self) -> X: ...\n"
    ),
    "nr/py.typed": "",
}


def _non_recursive_methods(tmp_path: Path) -> dict:
    nr = _install(tmp_path / "site", "nr", "1.0", _NON_RECURSIVE)
    _, tree = _scan(
        tmp_path,
        {"app/main.py": "from nr import Value\ndef use(v: Value):\n    return v.diamond()\n"},
        (nr,),
    )
    (header,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, TypeHeaderFact) and bare_descriptor(fact.symbol) == "nr/Value#"
    ]
    return {method.name: method for method in header.methods}


def test_a_non_recursive_alias_used_twice_at_one_level_is_read_through_both_times(tmp_path: Path):
    """The recursion guard fires only on an alias already on the current path: `NR` as two
    parameters and as both arguments of one `dict` is not recursion."""
    twice = _non_recursive_methods(tmp_path)["twice"]
    listed = ("builtins/list#", ["builtins/int#"])

    assert [_written(p.type) for p in twice.parameters] == [listed, listed]
    assert _written(twice.returns) == ("builtins/dict#", [listed, listed])


def test_a_non_recursive_alias_reached_by_both_arms_of_a_diamond_is_read_on_both(tmp_path: Path):
    """`A = list[C]; B = dict[str, C]; X = Union[A, B]`: `C` is reached twice, on two arms,
    never on its own path."""
    diamond = _non_recursive_methods(tmp_path)["diamond"]
    inner = ("builtins/list#", ["builtins/str#"])

    assert _written(diamond.returns) == (
        "typing/Union#",
        [("builtins/list#", [inner]), ("builtins/dict#", ["builtins/str#", inner])],
    )


def test_a_parameter_type_the_rule_cannot_read_leaves_the_closed_list(tmp_path: Path):
    """The first overload's `Shape` is a protocol: whether `5` fits it is not decided
    here, so the first overload is not taken as certain."""
    shapes = _install(
        tmp_path / "site",
        "shapes",
        "1.0",
        {
            "shapes/py.typed": "",
            "shapes/__init__.py": (
                "from typing import Protocol, overload\n"
                "class Shape(Protocol):\n    def area(self) -> float: ...\n"
                "class A: ...\nclass B: ...\n"
                "@overload\ndef make(x: Shape) -> A: ...\n"
                "@overload\ndef make(x: int) -> B: ...\n"
                "def make(x): ...\n"
            ),
        },
    )
    libraries = Libraries((shapes,), typeshed_dir())

    found = libraries.call_returns("shapes#", "make", [_argument("number", 5)])

    assert _returns(found) == ("narrowed", [("shapes/A#", []), ("shapes/B#", [])])


_OBSERVERS = {
    "obslib/py.typed": "",
    "obslib/__init__.py": (
        "import sys\n"
        "if sys.platform.startswith('linux'):\n    from .inotify import Observer\n"
        "elif sys.platform == 'darwin':\n    from .fsevents import Observer\n"
        "else:\n    from .polling import Observer\n"
        "try:\n    from ._speedups import parse\nexcept ImportError:\n    from ._pure import parse\n"
        "if sys.platform == 'win32':\n    def watch() -> int: ...\n"
        "else:\n    def watch() -> str: ...\n"
    ),
    "obslib/inotify.py": "class Observer:\n    def start(self) -> None: ...\n",
    "obslib/fsevents.py": "class Observer:\n    def start(self) -> None: ...\n",
    "obslib/polling.py": "class Observer:\n    def start(self) -> None: ...\n",
    "obslib/_speedups.py": "def parse(text): ...\n",
    "obslib/_pure.py": "def parse(text): ...\n",
}


def test_a_name_a_library_binds_in_several_branches_is_a_closed_list(tmp_path: Path):
    """`Observer` is imported from one of three modules by platform, `parse` from one of
    two by `ImportError`: each is the closed list of its bindings, never the last one;
    and a function defined in both branches returns the closed list of their types."""
    observers = _install(tmp_path / "site", "obslib", "1.0", _OBSERVERS)

    _, tree = _scan(
        tmp_path,
        {
            "app/w.py": (
                "from obslib import Observer, parse\n"
                "def h(o: Observer):\n    o.start()\n    parse('x')\n"
            )
        },
        (observers,),
    )
    libraries = Libraries((observers,), typeshed_dir())

    (handler,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact) and bare_descriptor(fact.symbol).startswith("app/w#h")
    ]
    assert handler.signature is not None
    written = handler.signature.parameters[0].type
    assert written.symbol == "typing/Union#"
    assert [a.symbol for a in written.arguments] == [
        "obslib/inotify/Observer#",
        "obslib/fsevents/Observer#",
        "obslib/polling/Observer#",
    ]
    start, parse = _sites(tree, "app/w#h")
    assert start.target.owner is None
    assert parse.target.owner != "obslib/_pure#"
    assert _returns(libraries.call_returns("obslib#", "watch", [])) == (
        "narrowed",
        [("builtins/int#", []), ("builtins/str#", [])],
    )


def test_a_reexport_is_followed_into_an_installed_distribution_not_declared(tmp_path: Path):
    """`fapi.Request` is `starlite.requests.Request`: starlite is installed (fapi needs
    it) but not declared, and the chain is followed into it. Where the defining
    distribution is not installed, the name is the one the library's import gives, and
    the scan says the definition is not read."""
    site = tmp_path / "site"
    fapi = _install(
        site,
        "fapi",
        "1.0",
        {
            "fapi/py.typed": "",
            "fapi/__init__.py": (
                "from starlite.requests import Request as Request\n"
                "from gone.things import Thing as Thing\n"
            ),
        },
    )
    _install(
        site,
        "starlite",
        "1.0",
        {
            "starlite/py.typed": "",
            "starlite/__init__.py": "",
            "starlite/requests.py": "class Request:\n    pass\n",
        },
    )

    report, tree = _scan(
        tmp_path,
        {"app/w.py": "from fapi import Request, Thing\ndef h(r: Request, t: Thing): ...\n"},
        (fapi,),
    )

    (handler,) = [
        fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, SymbolFact) and bare_descriptor(fact.symbol).startswith("app/w#h")
    ]
    assert handler.signature is not None
    assert [p.type.symbol for p in handler.signature.parameters] == [
        "starlite/requests/Request#",
        "gone/things/Thing#",
    ]
    assert _library_symbols(tree)["starlite/requests/Request#"] == "starlite"
    assert (
        "fapi.Thing: defined in gone, which is not installed in the scanned environment"
        in report.uncovered
    )


def test_a_library_asked_first_for_a_second_name_still_reads_what_it_imports(tmp_path: Path):
    """`Item`'s parent comes from a distribution the project does not declare. The first question
    is whether `Item` is a second name for a type: the names of its file are bound then, and the
    parent is still read, so the class `Item` inherits `size` from is known."""
    site = tmp_path / "site"
    shelf = _install(
        site,
        "shelf",
        "1.0",
        {
            "shelf/py.typed": "",
            "shelf/__init__.py": ("from mixins import Sized\nclass Item(Sized): ...\nBox = Item\n"),
        },
    )
    _install(
        site,
        "mixins",
        "1.0",
        {
            "mixins/py.typed": "",
            "mixins/__init__.py": "from .sized import Sized\n",
            "mixins/sized.py": "class Sized:\n    size: int\n",
        },
    )
    libraries = Libraries((shelf,), typeshed_dir())

    second = libraries.alias(Target("shelf", "Box"))

    assert second is not None and second.typed.symbol == "shelf/Item#"
    found = libraries.attribute_type(second.typed, "size")
    assert found is not None and found[0] == "mixins/sized/Sized#"


def test_an_unpacked_argument_list_leaves_the_closed_list(tmp_path: Path):
    """`*args` and `**options` make the arguments' number and names unknown, so the
    overloads the count would choose between are all left."""
    _, tree = _scan(
        tmp_path,
        {
            "app/r.py": (
                "import subprocess\n"
                "def go(options, args):\n"
                "    a = subprocess.run(['ls'], **options)\n"
                "    a.check_returncode()\n"
                "    b = subprocess.run(*args)\n"
                "    b.check_returncode()\n"
            )
        },
        (),
    )

    _, check, _, check_again = _sites(tree, "app/r#go")
    assert check.target.owner is None
    assert check_again.target.owner is None


def test_the_environments_python_decides_the_standard_library(tmp_path: Path):
    """An environment on Python 3.11 with no declared library installed: `distutils`
    (removed in 3.12) is its standard library, read by the environment's version."""
    environment = tmp_path / "env"
    _write(environment / "pyvenv.cfg", "home = /usr/bin\nversion_info = 3.11.9\n")
    (environment / "lib" / "python3.11" / "site-packages").mkdir(parents=True)

    libraries = Libraries((), typeshed_dir(), environment)

    assert libraries.member(Target("distutils"), "core") == (Target("distutils/core"),)


_MICRO_TESTS = [
    # (test, full version 3.12.4 known, only 3.12 known)
    ("sys.version_info >= (3, 12, 1)", True, None),
    ("sys.version_info > (3, 12)", True, True),
    ("sys.version_info <= (3, 12)", False, False),
    ("sys.version_info < (3, 12, 1)", False, None),
    ("sys.version_info >= (3, 12)", True, True),
    ("sys.version_info < (3, 13)", True, True),
]


@pytest.mark.parametrize(("test", "full", "partial"), _MICRO_TESTS)
def test_a_version_test_compares_the_full_version_or_reads_both_arms(
    test: str, full: bool, partial: bool | None
):
    """A test is read as CPython reads it, against the whole `sys.version_info` (task 4e
    review): on 3.12.4 `> (3, 12)` holds, as a longer tuple is the greater. Where only 3.12
    is known, a test is decided only where every 3.12 release gives one answer; else both
    arms are read (None), never a guessed one."""
    import ast

    from sextant.ingress.extract.python.version_tests import VersionTests, version_test

    written = ast.parse(test, mode="eval").body
    names = frozenset({"sys"})
    known = VersionTests((3, 12), names, frozenset(), release=(3, 12, 4, "final", 0))
    assert version_test(written, known) is full
    assert version_test(written, VersionTests((3, 12), names, frozenset())) is partial


@pytest.mark.parametrize(("stated", "base"), [("3.12.0", "B"), ("3.12.4", "A")])
def test_the_environments_full_version_decides_a_micro_version_test(
    tmp_path: Path, stated: str, base: str
):
    """`pyvenv.cfg` states the micro version, so `>= (3, 12, 1)` is decided by it."""
    environment = tmp_path / "env"
    _write(environment / "pyvenv.cfg", f"home = /usr/bin\nversion_info = {stated}\n")
    site = environment / "lib" / "python3.12" / "site-packages"
    vers = _install(
        site,
        "vers",
        "1.0",
        {
            "vers/py.typed": "",
            "vers/__init__.py": (
                "import sys\n"
                "class A: ...\n"
                "class B: ...\n"
                "if sys.version_info >= (3, 12, 1):\n"
                "    class X(A): ...\n"
                "else:\n"
                "    class X(B): ...\n"
            ),
        },
    )

    libraries = Libraries((vers,), typeshed_dir(), environment)
    headers, _, _ = libraries.headers({"vers/X#"}, set(), "d")

    (x,) = [fact for fact in headers if bare_descriptor(fact.symbol) == "vers/X#"]
    assert bare_descriptor(str(x.superclass)) == f"vers/{base}#"


def test_the_full_version_is_in_the_libraries_fingerprint(tmp_path: Path):
    """Two environments on one minor version but two micro versions decide a micro test
    differently, so a reuse key must tell them apart."""
    prints = []
    for stated in ("3.12.0", "3.12.4"):
        environment = tmp_path / stated
        _write(environment / "pyvenv.cfg", f"home = /usr/bin\nversion_info = {stated}\n")
        (environment / "lib" / "python3.12" / "site-packages").mkdir(parents=True)
        prints.append(Libraries((), typeshed_dir(), environment).fingerprint)
    assert prints[0] != prints[1]


def test_a_star_import_honours_all_and_skips_private_names(tmp_path: Path):
    """`from .impl import *` re-exports what `impl.__all__` lists, or with no `__all__`
    every name not starting with `_`."""
    stars = _install(
        tmp_path / "site",
        "stars",
        "1.0",
        {
            "stars/py.typed": "",
            "stars/__init__.py": "from .listed import *\nfrom .plain import *\n",
            "stars/listed.py": "__all__ = ['Shown']\nclass Shown: ...\nclass Hidden: ...\n",
            "stars/plain.py": "class Public: ...\nclass _Private: ...\n",
        },
    )
    libraries = Libraries((stars,), typeshed_dir())

    assert libraries.member(Target("stars"), "Shown") == (Target("stars/listed", "Shown"),)
    assert libraries.member(Target("stars"), "Public") == (Target("stars/plain", "Public"),)
    assert libraries.member(Target("stars"), "Hidden") is None
    assert libraries.member(Target("stars"), "_Private") is None


# Fix round 2: library types are type headers, as on the JVM (ruling A).


def test_library_types_are_headers_up_their_bases_and_nothing_else(tmp_path: Path):
    """Every library type the module names gets one `type_header` in the one
    `header_only` document, then each of its bases transitively, with the written bases
    mapped as a module class's are (first `superclass`, the rest `interfaces`). No
    member, no library document, no library `symbol`. `object` is the boundary, and a
    named type no library holds is counted as not located."""
    shapes = _install(
        tmp_path / "site",
        "shapes",
        "1.0",
        {
            "shapes/py.typed": "",
            "shapes/__init__.py": "from .child import Child as Child\n",
            "shapes/child.py": (
                "from .base import Base, Mixin\n"
                "class Child(Base, Mixin):\n    def area(self) -> float: ...\n"
            ),
            "shapes/base.py": "class Root: ...\nclass Base(Root): ...\nclass Mixin: ...\n",
        },
    )

    report, tree = _scan(
        tmp_path,
        {
            "app/main.py": (
                "from shapes import Child\n"
                "from missing import Gone\n"
                "class Mine(Child): ...\n"
                "def f(g: Gone): ...\n"
            )
        },
        (shapes,),
    )

    headers = {
        bare_descriptor(fact.symbol): fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, TypeHeaderFact)
    }
    child = headers["shapes/child/Child#"]
    assert child.origin == "shapes" and child.version == "1.0"
    assert child.construct_kind == "class"
    assert child.annotations == []
    assert bare_descriptor(str(child.superclass)) == "shapes/base/Base#"
    assert [bare_descriptor(i) for i in child.interfaces] == ["shapes/base/Mixin#"]
    assert bare_descriptor(str(headers["shapes/base/Base#"].superclass)) == "shapes/base/Root#"
    assert headers["shapes/base/Root#"].superclass is None
    assert "builtins/object#" not in headers
    assert not any(bare_descriptor(s).startswith("shapes/child/Child#area") for s in headers)
    assert not any(document.origin is not None for _, document, _ in tree)
    # Beside the headers, the header document holds only the bodies a header read (fact schema
    # 12, task 9c review C2): field and `<clinit>` symbols, their writes and the body's calls;
    # and the methods of the library classes in a module class's lookup order (`Mine(Child)`:
    # `Child.area`, fact schema 22). Never a class, nor a method of any other class.
    assert [
        bare_descriptor(fact.symbol).split("(")[0]
        for _, document, facts in tree
        if document.header_only
        for fact in facts
        if isinstance(fact, SymbolFact)
        and fact.construct_kind != "field"
        and "#<clinit>(" not in fact.symbol
    ] == ["shapes/child/Child#area"]
    assert _header_document(tree).type_headers_unlocated >= 1
    assert report.documents == 1


# A library whose classes take every shape a type header reads (ruling R20): bases through
# a re-export and a module attribute, a nested class, a protocol, an enum, a generic base,
# PEP 695 parameters, classes inside `if` and `try`, a base that is a value, a name defined
# twice, a name also defined inside a function, and (ruling R22) a class each arm of a
# version test defines, a base imported later in the file, a base through an `as` alias, and
# a base through a star import that `__all__` lists, or does not.
_KINDS = {
    "kinds/py.typed": "",
    "kinds/__init__.py": "from .shapes import Box as Box\n",
    "kinds/impl.py": "__all__ = ['Exported']\nclass Exported: ...\nclass Hidden: ...\n",
    "kinds/base.py": (
        "from typing import Generic, Protocol, TypeVar\n"
        "T = TypeVar('T')\n"
        "class Root: ...\n"
        "class Holder(Generic[T]): ...\n"
        "class Speaks(Protocol): ...\n"
    ),
    "kinds/shapes.py": (
        "import enum\n"
        "import typing\n"
        "from . import base\n"
        "from .base import Holder, Root, Speaks\n"
        "class Box(Root, base.Speaks):\n"
        "    class Lid(Holder[int]):\n"
        "        class Hinge(Root): ...\n"
        "class Colour(enum.Enum):\n"
        "    RED = 1\n"
        "if typing.TYPE_CHECKING:\n"
        "    class Typed(Root): ...\n"
        "try:\n"
        "    class Tried(Speaks): ...\n"
        "except ImportError:\n"
        "    pass\n"
        "class Twice(Root): ...\n"
        "class Twice(Holder[str]): ...\n"
        "def make():\n"
        "    class Local(Root): ...\n"
        "    return Local\n"
        "class Local(Holder[int]): ...\n"
        "Made = make()\n"
        "class FromCall(Made): ...\n"
        "class Paired[U](Holder[U]): ...\n"
        "import sys\n"
        "import typing as t\n"
        "from . import base as b\n"
        "if sys.version_info >= (3, 99):\n"
        "    class Branchy(b.Speaks): ...\n"
        "    class Future(Root): ...\n"
        "else:\n"
        "    class Branchy(b.Root, t.Protocol): ...\n"
        "class UsesLate(Late): ...\n"
        "class ViaStar(Exported): ...\n"
        "class ViaHidden(Hidden): ...\n"
        "from .base import Root as Late\n"
        "from .impl import *\n"
        # `sys` under another name, and `version_info` imported from it (task 4e follow-up):
        # the test is decided by what the name is bound to, not by how it is spelled.
        "import sys as _sys\n"
        "from sys import version_info as _vi\n"
        "if _sys.version_info >= (3, 99):\n"
        "    from .base import Speaks as Picked\n"
        "else:\n"
        "    from .base import Root as Picked\n"
        "class ByModuleAlias(Picked): ...\n"
        "if _vi >= (3, 99):\n"
        "    class ByValue(b.Speaks): ...\n"
        "else:\n"
        "    class ByValue(b.Root): ...\n"
        "if _sys.version_info >= (3, 99):\n"
        "    def pick() -> Speaks: ...\n"
        "else:\n"
        "    def pick() -> Root: ...\n"
    ),
}
_SINGLE = (
    "Box, Box.Lid, Box.Lid.Hinge, Colour, Typed, Tried, FromCall, Paired, Branchy, UsesLate, "
    "ViaStar, ViaHidden, Future, ByModuleAlias, ByValue, Local"
)
_AMBIGUOUS = "Twice"


def _kinds_app(names: str) -> dict[str, str]:
    parameters = ", ".join(
        f"p{position}: shapes.{name}" for position, name in enumerate(names.split(", "))
    )
    return {
        "app/main.py": (
            f"from kinds import shapes\ndef use({parameters}):\n    return shapes.make()\n"
        )
    }


def _header_output(tmp_path: Path, names: str):
    kinds = _install(tmp_path / "site", "kinds", "1.0", _KINDS)
    report, tree = _scan(tmp_path, _kinds_app(names), (kinds,))
    ((document, facts),) = [
        (document, facts) for _, document, facts in tree if document.header_only
    ]
    return document, facts, report.uncovered


def test_type_headers_from_class_statements_equal_a_whole_module_read(tmp_path: Path, monkeypatch):
    """The header pass reads only the class statements a header needs (ruling R20), and
    what it writes is what a read of every whole library module writes: every header, the
    document record, and every line the scan reports. A header's class body (`fields`,
    `methods`, fact schema 12, task 9c) is read from the class statement alone: a whole-module
    read leaves it unread (None), so the two are compared without it."""
    from sextant.ingress.extract.python import library_headers

    names = f"{_SINGLE}, {_AMBIGUOUS}"
    statements = _header_output(tmp_path / "statements", names)
    monkeypatch.setattr(
        library_headers.LibraryHeaders,
        "_class_declaration",
        lambda self, table, target, symbol: library_headers.WHOLE_MODULE,
    )
    whole = _header_output(tmp_path / "whole", names)

    def without_body(output):
        document, facts, uncovered = output
        return (
            document,
            [
                fact.model_copy(update={"methods": None, "keywords": None})
                for fact in facts
                if isinstance(fact, TypeHeaderFact)
            ],
            uncovered,
        )

    # A class a read body calls gets a header too (`T = TypeVar("T")`, used by `Typed`), and
    # so does a class a read body declares a field to hold (ruling R28: `enum.Enum`'s
    # `_name_: str`, `_value_: Any`, `_ignore_: str | list[str]`, with `list`'s parents) or a
    # function to return (U1: `list.__iter__ -> Iterator[_T]`), which a whole-module read,
    # reading no body, does not reach. `typing`'s protocols (`Collection`, `Reversible`) have
    # every parent read: `Protocol[...]` is no parent in `typing` either (U1).
    whole_symbols = {bare_descriptor(fact.symbol) for fact in without_body(whole)[1]}
    document, kept, uncovered = without_body(statements)
    assert (
        document,
        [fact for fact in kept if bare_descriptor(fact.symbol) in whole_symbols],
        uncovered,
    ) == without_body(whole)
    # The closure through `typing`'s protocols and the classes the read functions return (U1),
    # the 6 classes R28 gave, and the type a decorated name of a read body holds (U4:
    # `enum.Enum`'s `@_magic_enum_attr def name` holds an `enum.property`). typeshed decides
    # some names by `sys.version_info`, which is read for the Python running the scan, so the
    # set has a part per Python: 3.12 takes `TypeVar`/`deprecated` from `typing_extensions`,
    # and only 3.14's stubs reach the coroutine and generator classes.
    # `ReadableBuffer: TypeAlias = Buffer` is `Buffer`, which `bytes`' written methods take.
    # The modules are those whose functions the read bodies' functions call or are given to
    # (`@overload`).
    common = {
        "typing#",
        "typing_extensions#",
        "_collections_abc/Buffer#",
        "_collections_abc/dict_items#",
        "_collections_abc/dict_keys#",
        "_collections_abc/dict_values#",
        "builtins/BaseException#",
        "builtins/Exception#",
        "builtins/Warning#",
        "builtins/bool#",
        "builtins/bytes#",
        "builtins/complex#",
        "builtins/dict#",
        "builtins/float#",
        "builtins/frozenset#",
        "builtins/int#",
        "builtins/list#",
        "builtins/memoryview#",
        "builtins/property#",
        "builtins/set#",
        "builtins/str#",
        "builtins/tuple#",
        "builtins/type#",
        "enum/property#",
        "types/CodeType#",
        "types/DynamicClassAttribute#",
        "types/FrameType#",
        "types/GenericAlias#",
        "types/MappingProxyType#",
        "types/TracebackType#",
        "types/UnionType#",
        "typing/AbstractSet#",
        "typing/Any#",
        "typing/Collection#",
        "typing/Container#",
        "typing/ItemsView#",
        "typing/Iterable#",
        "typing/Iterator#",
        "typing/KeysView#",
        "typing/Mapping#",
        "typing/MappingView#",
        "typing/MutableMapping#",
        "typing/MutableSequence#",
        "typing/MutableSet#",
        "typing/ParamSpec#",
        "typing/ParamSpecArgs#",
        "typing/ParamSpecKwargs#",
        "typing/Reversible#",
        "typing/Sequence#",
        "typing/Sized#",
        "typing/TypeVar#",
        "typing/ValuesView#",
        "typing/_Final#",
        "typing/_SpecialForm#",
        "typing_extensions/TypeVarTuple#",
    }
    by_python = {
        (3, 12): {
            "typing_extensions/ParamSpec#",
            "typing_extensions/TypeAliasType#",
            "typing_extensions/TypeVar#",
            "typing_extensions/deprecated#",
        },
        (3, 13): {
            "typing_extensions/TypeAliasType#",
            "warnings/deprecated#",
        },
        (3, 14): {
            # What a listed callable takes (`__annotate__: Callable[[Format], ...]`).
            "annotationlib/Format#",
            "enum/IntEnum#",
            "enum/ReprEnum#",
            "types/CoroutineType#",
            "types/GeneratorType#",
            "typing/Awaitable#",
            "typing/Coroutine#",
            "typing/Generator#",
            "typing/TypeAliasType#",
            "typing/TypeVarTuple#",
            "warnings/deprecated#",
        },
    }
    python = sys.version_info[:2]
    if python not in by_python:
        pytest.fail(f"record this closure for Python {python}: typeshed reads it by version")
    extra = {bare_descriptor(fact.symbol) for fact in kept} - whole_symbols
    assert extra == common | by_python[python]
    assert all(
        fact.methods is None
        for fact in whole[1]
        if isinstance(fact, TypeHeaderFact) and fact.construct_kind != ConstructKind.MODULE
    )
    bodies = {
        bare_descriptor(fact.symbol): fact.methods
        for fact in statements[1]
        if isinstance(fact, TypeHeaderFact)
    }
    assert bodies["kinds/shapes/Box#"] is not None
    symbols = {
        bare_descriptor(fact.symbol) for fact in statements[1] if isinstance(fact, TypeHeaderFact)
    }
    assert {
        "kinds/shapes/Box#",
        "kinds/shapes/Box$Lid#",
        "kinds/shapes/Box$Lid$Hinge#",
        "kinds/shapes/Colour#",
        "kinds/shapes/Typed#",
        "kinds/shapes/Tried#",
        "kinds/shapes/Paired#",
        "kinds/shapes/Twice#",
        "kinds/shapes/Local#",
        "kinds/shapes#",
        "kinds/base/Root#",
        "kinds/base/Holder#",
        "kinds/base/Speaks#",
        "kinds/shapes/Branchy#",
        "kinds/shapes/UsesLate#",
    } <= symbols
    # A base a star import gives is a name the file does not bind (`external`), listed in
    # `__all__` or not: neither class gets a header.
    assert not {"kinds/shapes/FromCall#", "kinds/shapes/ViaStar#", "kinds/shapes/ViaHidden#"} & (
        symbols
    )
    headers = {
        bare_descriptor(fact.symbol): fact
        for fact in statements[1]
        if isinstance(fact, TypeHeaderFact)
    }
    # The live arm of the version test (ruling R22): never the dead one's class or bases.
    assert "kinds/shapes/Future#" not in symbols
    branchy = headers["kinds/shapes/Branchy#"]
    assert branchy.construct_kind == "protocol"
    assert bare_descriptor(str(branchy.superclass)) == "kinds/base/Root#"
    assert bare_descriptor(str(headers["kinds/shapes/UsesLate#"].superclass)) == "kinds/base/Root#"
    for name in ("ByModuleAlias", "ByValue"):
        assert bare_descriptor(str(headers[f"kinds/shapes/{name}#"].superclass)) == (
            "kinds/base/Root#"
        )


def test_a_type_header_runs_no_whole_module_read_for_a_class_named_once(
    tmp_path: Path, monkeypatch
):
    """A class whose name one class statement of its file holds, at module or class-body
    level, is read from that statement: no library module is read whole for it. A name
    two statements hold is read whole, as before, since which one the facts keep is the
    whole file's question."""
    from sextant.ingress.extract.python import library_headers

    read: list[str] = []
    real = library_headers.LibraryHeaders._module_symbols

    def counted(self, table):
        if table.source.module not in self._symbols:
            read.append(table.source.module)
        return real(self, table)

    monkeypatch.setattr(library_headers.LibraryHeaders, "_module_symbols", counted)

    _header_output(tmp_path / "single", _SINGLE)
    assert [module for module in read if module.startswith("kinds")] == []

    read.clear()
    _header_output(tmp_path / "ambiguous", _AMBIGUOUS)
    assert [module for module in read if module.startswith("kinds")] == ["kinds/shapes"]


def test_a_library_function_written_per_version_returns_the_live_arms_type(tmp_path: Path):
    """`pick` is defined once per arm of `if _sys.version_info >= (3, 99)`, `sys` imported
    as `_sys`: the call on its result is owned by the live arm's return, never a closed list
    of both."""
    kinds = _install(tmp_path / "site", "kinds", "1.0", _KINDS)
    _, tree = _scan(
        tmp_path,
        {"app/main.py": "from kinds import shapes\ndef use():\n    return shapes.pick().go()\n"},
        (kinds,),
    )

    (go,) = [site for site in _sites(tree, "app/main#use") if site.target.name == "go"]
    assert go.target.owner == "kinds/base/Root#"


def _library_index(here: str):
    from sextant.ingress.extract.python.imports import ModuleIndex
    from sextant.ingress.extract.python.version_tests import version_tests

    def index_for(tree):
        tests = version_tests(tree, (3, 12))
        return ModuleIndex(frozenset(), None, versions=lambda module: tests)

    return index_for


_PER_VERSION = (
    "import sys\n"
    "class A:\n    def go(self) -> None: ...\n"
    "class B:\n    def go(self) -> None: ...\n"
    "if sys.version_info >= (3, 99):\n"
    "    def f() -> A: ...\n"
    "    import json as codec\n"
    "else:\n"
    "    def f() -> B: ...\n"
    "    codec = B()\n"
    "def use():\n"
    "    codec.go()\n"
)


def test_a_library_files_declared_returns_read_only_the_live_arm():
    """`declared_types` of a library file read for 3.12 sees the `def` of the live arm, and
    only it; the module's own files, read for no one Python, see neither, as before."""
    import ast

    from sextant.ingress.extract.python.declared_types import declared_types
    from sextant.ingress.extract.python.imports import ModuleIndex, bind_names
    from sextant.ingress.extract.python.typing_rules import TypeScope

    tree = ast.parse(_PER_VERSION)
    found = {}
    for index in (_library_index("lib/m")(tree), ModuleIndex(frozenset())):
        names = bind_names(tree.body, "lib/m", is_package=False, index=index)
        types = TypeScope(names=names, here="lib/m", index=index)
        returns, _ = declared_types(tree.body, "lib/m", types, is_package=False, index=index)
        found[index.versions is not None] = {
            key: value.symbol for key, value in returns.items() if "#f(" in key
        }
    assert list(found[True].values()) == ["lib/m/B#"]
    assert found[False] == {}


def test_a_library_files_module_names_are_typed_from_the_live_arm_only():
    """`codec` is imported in the dead arm and written `B()` in the live one: read for 3.12,
    its one write types it, so `codec.go()` is owned by `B`."""
    import ast

    from sextant.domain.facts import CallSiteFact
    from sextant.ingress.extract.python.calls import FileContext
    from sextant.ingress.extract.python.structure import file_facts

    tree = ast.parse(_PER_VERSION)
    index = _library_index("lib/m")(tree)
    read = file_facts(tree, FileContext("lib/m", False, index, "p ", "d"), 20)
    owners = [
        fact.target.owner
        for fact in read.facts
        if isinstance(fact, CallSiteFact)
        and fact.target.name == "go"
        and bare_descriptor(fact.caller).startswith("lib/m#use")
    ]
    assert owners == ["lib/m/B#"]


def test_int_enum_and_int_flag_headers_follow_the_running_python(tmp_path: Path):
    """typeshed's `enum.pyi` defines `IntEnum` and `IntFlag` once per Python version range:
    the headers are the arm the environment's Python runs (ruling R22), never the last arm
    written. With no environment that is the running Python."""
    import sys

    report, tree = _scan(
        tmp_path,
        {"app/main.py": "import enum\nclass S(enum.IntEnum): ...\nclass F(enum.IntFlag): ...\n"},
        (),
    )

    headers = {
        bare_descriptor(fact.symbol): fact
        for _, _, facts in tree
        for fact in facts
        if isinstance(fact, TypeHeaderFact)
    }
    parents = {
        name: [
            bare_descriptor(parent)
            for parent in [headers[name].superclass, *headers[name].interfaces]
            if parent is not None
        ]
        for name in ("enum/IntEnum#", "enum/IntFlag#")
        if name in headers
    }
    assert sys.version_info >= (3, 12)
    assert parents == {
        "enum/IntEnum#": ["builtins/int#", "enum/ReprEnum#"],
        "enum/IntFlag#": ["builtins/int#", "enum/ReprEnum#", "enum/Flag#"],
    }
    assert not [line for line in report.uncovered if line.startswith("enum.")]


@pytest.mark.parametrize(
    "bases", ["Base[Fan]", "Other, Base[Fan]", "Base[list[Fan]]", "Base['Fan']", "Base[Fan | None]"]
)
def test_a_type_argument_of_a_written_base_gets_a_header(tmp_path: Path, bases: str):
    """`class Mine(Base[Fan])` names `Fan` as `def f(x: Fan)` does."""
    models = _install(
        tmp_path / "site",
        "models",
        "1.0",
        {
            "models/py.typed": "",
            "models/__init__.py": "from .model import *\n",
            "models/model.py": "class Info: ...\nclass Fan(Info):\n    speed: int = 0\n",
        },
    )
    text = (
        "from typing import Generic, TypeVar\nfrom models import Fan\nT = TypeVar('T')\n"
        "class Other: ...\nclass Base(Generic[T]):\n    info: T\n"
        f"class Mine({bases}): ...\n"
    )

    _, tree = _scan(tmp_path, {"app/m.py": text}, (models,))

    assert {"models/model/Fan#", "models/model/Info#"} <= _library_symbols(tree).keys()


def test_a_library_class_whose_bases_are_not_all_read_gets_no_header(tmp_path: Path):
    """`class Model(Base)` where `Base = declarative_base()`: the class's parents are not
    all read (Task 5b's rule), and `type_header` has no key to say so, so no header is
    written for it — a lookup reaching it ends there with `external` — and the scan
    names why."""
    orm = _install(
        tmp_path / "site",
        "orm",
        "1.0",
        {
            "orm/py.typed": "",
            "orm/__init__.py": "Base = make_base()\nclass Model(Base): ...\n",
        },
    )

    report, tree = _scan(
        tmp_path, {"app/m.py": "from orm import Model\nclass Mine(Model): ...\n"}, (orm,)
    )

    assert "orm/Model#" not in _library_symbols(tree)
    assert any(note.startswith("orm.Model: ") for note in report.uncovered)


def test_a_call_into_a_library_method_is_external_and_coverage_counts_module_files(
    tmp_path: Path,
):
    """The module's own documents are what `coverage.documents` counts, the header
    document aside; the `symbols` view holds no library type or method, only the names and
    `<clinit>` of a class body a header read (fact schema 12, task 9c review C2); and a call
    into a library method answers `external` in `method_resolution`, as for an unscanned jar
    type."""
    from sextant.application.resolve.passes.call_edges import record_call_edges
    from sextant.storage.duckdb.workspace import DuckDbWorkspace

    requests = _install(tmp_path / "site", "requests", "2.33.1", _REQUESTS)
    _scan(
        tmp_path,
        {"app/client.py": "import requests\ndef fetch(url):\n    return requests.get(url)\n"},
        (requests,),
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    record_call_edges(workspace)
    (coverage,) = workspace.query("coverage")
    symbols = {bare_descriptor(str(row["symbol"])) for row in workspace.query("declared_symbols")}
    resolutions = [row for row in workspace.query("method_resolution") if row["name"] == "get"]
    headers = workspace.query("type_headers")
    workspace.close()

    assert coverage["documents"] == 1
    assert coverage["type_headers"] == len(headers) > 0
    assert all(
        symbol.startswith("app/") or symbol.endswith(".") or "#<clinit>(" in symbol
        for symbol in symbols
    )
    (get,) = resolutions
    assert get["reason"] == "external"


def _opting(tmp_path: Path, extract: str | None):
    project = tmp_path / "project"
    _write(
        project / "pyproject.toml",
        '[project]\nname = "shop"\nversion = "1"\ndependencies = ["fastapi", "httpx"]\n',
    )
    _write(project / "shop" / "__init__.py", "")
    if extract is not None:
        _write(project / ".sextant.yml", extract)
    environment = project / ".venv"
    _write(environment / "pyvenv.cfg", "home = /usr/bin\n")
    site = environment / "lib" / "python3.12" / "site-packages"
    _install(site, "fastapi", "0.115.0", _FASTAPI)
    _install(site, "httpx", "0.27.0", {"httpx/__init__.py": "def get(u): return u\n"})
    return PythonDetector().detect(project).modules[0], site


def test_a_library_opted_into_is_scanned_whole(tmp_path: Path):
    """R21, D04 §2a: `extract_libraries: [fastapi]` gives the module a library root, and
    the library's own scan reads its files (bodies included) and no other
    distribution's, every document with `origin: fastapi` in the dependency tier."""
    module, site = _opting(tmp_path, "extract_libraries:\n  - fastapi\n")

    (library,) = module.library_roots
    assert (library.coordinate, library.version, library.archive) == ("fastapi", "0.115.0", site)

    out = tmp_path / "lib-facts"
    PythonScanner().scan(
        ScanRequest(
            module_id="shop",
            coordinates=library.coordinate,
            version=library.version,
            classes_dir=library.archive,
            out_dir=out,
            origin=library.coordinate,
        )
    )
    tree = read_fact_tree(out)
    assert sorted(document.relative_path for _, document, _ in tree) == [
        "fastapi/__init__.py",
        "fastapi/routing.py",
    ]
    assert {(document.origin, document.origin_tier) for _, document, _ in tree} == {
        ("fastapi", "dependency")
    }
    assert any(fact.kind == "method_return" for _, _, facts in tree for fact in facts)


def test_a_library_not_opted_into_has_no_root(tmp_path: Path):
    """Without `extract_libraries`, nothing of a library's bodies is read: only its
    headers (above)."""
    module, _ = _opting(tmp_path, None)
    assert module.library_roots == ()
    module, _ = _opting(tmp_path / "other", "extract_libraries:\n  - flask\n")
    assert module.library_roots == ()
    assert module.libraries_not_resolved == ("flask: the module declares no such dependency",)


# Fix round 3.


def test_an_opted_in_library_reads_only_its_own_record_files(tmp_path: Path):
    """Two distributions share the namespace folder `ns/` (as `google-api-core` and
    `protobuf` share `google/`): opting into one reads exactly the `.py` files its
    `RECORD` lists, never the other's file in the same folder. A distribution whose
    `RECORD` is missing is not resolved, with the reason, and nothing is guessed."""
    project = tmp_path / "project"
    _write(
        project / "pyproject.toml",
        '[project]\nname = "shop"\nversion = "1"\ndependencies = ["ns-core", "ns-proto", "bare"]\n',
    )
    _write(project / "shop" / "__init__.py", "")
    _write(project / ".sextant.yml", "extract_libraries:\n  - ns-core\n  - bare\n")
    environment = project / ".venv"
    _write(environment / "pyvenv.cfg", "home = /usr/bin\n")
    site = environment / "lib" / "python3.12" / "site-packages"
    _install(site, "ns-core", "1.0", {"ns/core/__init__.py": "def a():\n    return 1\n"})
    _install(site, "ns-proto", "2.0", {"ns/proto/__init__.py": "def b():\n    return 2\n"})
    _install(site, "bare", "3.0", {"bare/__init__.py": ""})
    (site / "bare-3.0.dist-info" / "RECORD").unlink()

    (module,) = PythonDetector().detect(project).modules
    (library,) = module.library_roots
    out = tmp_path / "lib-facts"
    PythonScanner().scan(
        ScanRequest(
            module_id="shop",
            coordinates=library.coordinate,
            version=library.version,
            classes_dir=library.archive,
            out_dir=out,
            origin=library.coordinate,
        )
    )

    assert library.coordinate == "ns-core"
    assert [document.relative_path for _, document, _ in read_fact_tree(out)] == [
        "ns/core/__init__.py"
    ]
    assert module.libraries_not_resolved == (
        "bare: its installed RECORD is missing or unreadable, so its files are not known",
    )


# Task 9a: decorator-factory types (design 2026-11-06-reading-decorators §3b, gap 2).

# click 8.5.0's own written signatures (`decorators.py`, `core.py`), cut to what is read.
_CLICK = {
    "click/__init__.py": (
        "from .core import Command as Command\n"
        "from .core import Group as Group\n"
        "from .decorators import argument as argument\n"
        "from .decorators import command as command\n"
        "from .decorators import group as group\n"
        "from .decorators import option as option\n"
    ),
    "click/core.py": (
        "import typing as t\n"
        "class Command:\n"
        "    def main(self) -> None: ...\n"
        "class Group(Command):\n"
        "    @t.overload\n"
        "    def command(self, __func: t.Callable[..., t.Any]) -> Command: ...\n"
        "    @t.overload\n"
        "    def command(\n"
        "        self, *args: t.Any, **kwargs: t.Any\n"
        "    ) -> t.Callable[[t.Callable[..., t.Any]], Command]: ...\n"
        "    def command(\n"
        "        self, *args: t.Any, **kwargs: t.Any\n"
        "    ) -> t.Callable[[t.Callable[..., t.Any]], Command] | Command:\n"
        "        return Command()\n"
        "    @t.overload\n"
        "    def group(self, __func: t.Callable[..., t.Any]) -> 'Group': ...\n"
        "    @t.overload\n"
        "    def group(\n"
        "        self, *args: t.Any, **kwargs: t.Any\n"
        "    ) -> t.Callable[[t.Callable[..., t.Any]], 'Group']: ...\n"
        "    def group(\n"
        "        self, *args: t.Any, **kwargs: t.Any\n"
        "    ) -> 't.Callable[[t.Callable[..., t.Any]], Group] | Group':\n"
        "        return Group()\n"
    ),
    "click/decorators.py": (
        "import typing as t\n"
        "from .core import Command, Group\n"
        "_AnyCallable = t.Callable[..., t.Any]\n"
        "FC = t.TypeVar('FC', bound='_AnyCallable | Command')\n"
        "GrpType = t.TypeVar('GrpType', bound=Group)\n"
        "@t.overload\n"
        "def group(name: _AnyCallable) -> Group: ...\n"
        "@t.overload\n"
        "def group(\n"
        "    name: str | None, cls: type[GrpType], **attrs: t.Any\n"
        ") -> t.Callable[[_AnyCallable], GrpType]: ...\n"
        "@t.overload\n"
        "def group(\n"
        "    name: None = None, *, cls: type[GrpType], **attrs: t.Any\n"
        ") -> t.Callable[[_AnyCallable], GrpType]: ...\n"
        "@t.overload\n"
        "def group(\n"
        "    name: str | None = ..., cls: None = None, **attrs: t.Any\n"
        ") -> t.Callable[[_AnyCallable], Group]: ...\n"
        "def group(name=None, cls=None, **attrs):\n"
        "    return Group()\n"
        "def option(\n"
        "    *param_decls: str, cls: type | None = None, **attrs: t.Any\n"
        ") -> t.Callable[[FC], FC]:\n"
        "    return lambda f: f\n"
        "def argument(\n"
        "    *param_decls: str, cls: type | None = None, **attrs: t.Any\n"
        ") -> t.Callable[[FC], FC]:\n"
        "    return lambda f: f\n"
    ),
    "click/py.typed": "",
}


def _click(tmp_path: Path, text: str):
    click = _install(tmp_path / "site", "click", "8.5.0", _CLICK)
    _, tree = _scan(tmp_path, {"app/cli.py": text}, (click,))
    return tree


def _owners(tree, caller: str) -> list[tuple[str | None, str | None]]:
    return [(site.target.owner, site.target.name) for site in _sites(tree, caller)]


def test_calling_a_callable_result_gives_its_return_type(tmp_path: Path):
    """`click.group()` returns `Callable[[F], Group]`: calling it with `cli` gives a
    `Group`, so `cli.group()` has owner `click/core/Group#`; its result is called with
    `module`, so `module.command("analyze")` has that owner too. A string is not callable,
    so `command("analyze")` takes the overload that returns a callable, and the name it
    decorates is a `Command`."""
    tree = _click(
        tmp_path,
        "import click\n"
        "@click.group()\n"
        "def cli():\n    pass\n"
        "@cli.group()\n"
        "def module():\n    pass\n"
        "@module.command('analyze')\n"
        "def analyze():\n    pass\n"
        "analyze.main()\n",
    )

    owners = _owners(tree, "app/cli#<clinit>")
    group = "click/core/Group#"
    assert owners == [
        ("click/decorators#", "group"),
        (None, "__call__"),
        (group, "group"),
        (None, "__call__"),
        (group, "command"),
        (None, "__call__"),
        ("click/core/Command#", "main"),
    ]


def test_an_applied_option_stays_untyped(tmp_path: Path):
    """`option(...)` returns `Callable[[FC], FC]`: applied to a function, `FC` is that
    function, which is not a class, so the result has no type, and neither does the name
    it decorates. Applied to a `Group`, `FC` takes the `Group`."""
    tree = _click(
        tmp_path,
        "import click\n"
        "@click.option('--x')\n"
        "def plain():\n    pass\n"
        "plain.main()\n"
        "@click.option('--y')\n"
        "@click.group()\n"
        "def grouped():\n    pass\n"
        "grouped.main()\n",
    )

    owners = _owners(tree, "app/cli#<clinit>")
    assert owners[2] == (None, "main")
    assert owners[-1] == ("click/core/Group#", "main")


def test_a_module_level_name_has_the_types_written_to_it_in_its_file(tmp_path: Path):
    """One type over every write in the file is the name's type, also where it is read
    before the write (in a function) and in a function body. Two types, or a write whose
    type is not known (a loop, an import), leave the owner to the resolver: a closed list
    is never narrowed to one."""
    tree = _click(
        tmp_path,
        "import click\n"
        "class Shop:\n"
        "    def open(self):\n        pass\n"
        "class Other:\n"
        "    def open(self):\n        pass\n"
        "def early():\n"
        "    shop.open()\n"
        "shop = Shop()\n"
        "shop.open()\n"
        "either = Shop()\n"
        "if shop:\n"
        "    either = Other()\n"
        "either.open()\n"
        "looped = Shop()\n"
        "for looped in []:\n"
        "    pass\n"
        "looped.open()\n"
        "grp = click.group()\n"
        "@grp\n"
        "def named():\n    pass\n"
        "named.main()\n",
    )

    clinit = [s for s in _owners(tree, "app/cli#<clinit>") if s[1] in ("open", "main")]
    assert _owners(tree, "app/cli#early") == [("app/cli/Shop#", "open")]
    assert clinit == [
        ("app/cli/Shop#", "open"),
        (None, "open"),
        (None, "open"),
        ("click/core/Group#", "main"),
    ]


def test_group_command_with_a_name_chooses_the_overload_that_returns_a_callable(
    tmp_path: Path,
):
    """A string literal is not callable, so it does not fit `__func: Callable[..., Any]`:
    the overload with `*args` is the one chosen, and its return is a callable."""
    click = Libraries((_install(tmp_path, "click", "8.5.0", _CLICK),), typeshed_dir())

    found = click.call_returns("click/core/Group#", "command", [_argument("string", "analyze")])

    assert found is not None and found.resolution == "resolved"
    (returned,) = found.types
    assert returned.returns.symbol == "click/core/Command#"


def test_a_nested_checkout_under_an_import_root_is_not_scanned(tmp_path: Path):
    _, tree = _scan(
        tmp_path,
        {"app/a.py": "x = 1\n", "vendored/.git": "gitdir: elsewhere\n", "vendored/b.py": ""},
        (),
    )

    assert [d.relative_path for _, d, _ in tree if not d.header_only] == ["app/a.py"]


def test_a_bare_group_command_decorator_takes_the_callable_overload(tmp_path: Path):
    """`@cli.command` with no parentheses: a function is callable, so it fits
    `__func: Callable[..., Any]` and not `*args` alone deciding nothing: the name is a
    `Command`."""
    tree = _click(
        tmp_path,
        "import click\n"
        "@click.group()\n"
        "def cli():\n    pass\n"
        "@cli.command\n"
        "def bare():\n    pass\n"
        "bare.main()\n"
        "@click.group\n"
        "def top():\n    pass\n"
        "top.main()\n",
    )

    mains = [s for s in _owners(tree, "app/cli#<clinit>") if s[1] == "main"]
    assert mains == [("click/core/Command#", "main"), ("click/core/Group#", "main")]


# Task 9a fix round 3: a function or class argument fits only an open Callable or type.

_PICK = {
    "pick/__init__.py": (
        "import typing as t\n"
        "class A: ...\nclass B: ...\nclass X: ...\nclass Y: ...\n"
        "@t.overload\ndef make(c: type[A]) -> X: ...\n"
        "@t.overload\ndef make(c: type[B]) -> Y: ...\n"
        "def make(c): ...\n"
        "@t.overload\ndef cb(f: t.Callable[[int], str]) -> X: ...\n"
        "@t.overload\ndef cb(f: t.Callable[[str], int]) -> Y: ...\n"
        "def cb(f): ...\n"
        "@t.overload\ndef fx(f: t.Callable[..., t.Awaitable[int]]) -> X: ...\n"
        "@t.overload\ndef fx(f: t.Callable[..., int]) -> Y: ...\n"
        "def fx(f): ...\n"
        "@t.overload\ndef anyc(f: t.Callable[..., t.Any]) -> X: ...\n"
        "@t.overload\ndef anyc(f: str) -> Y: ...\n"
        "def anyc(f): ...\n"
        "@t.overload\ndef anyt(c: type[t.Any]) -> X: ...\n"
        "@t.overload\ndef anyt(c: str) -> Y: ...\n"
        "def anyt(c): ...\n"
    ),
    "pick/py.typed": "",
}


def test_a_function_or_class_fits_only_an_open_callable_or_type(tmp_path: Path):
    """A class fits `type[Any]` and a function `Callable[..., Any]`, and neither fits `str`.
    Whether a class is a `type[A]` or a `type[B]`, or a function a `Callable[[int], str]` or
    one returning an `Awaitable`, is not read here: the overloads stay a closed list."""
    libraries = Libraries((_install(tmp_path, "pick", "1.0", _PICK),), typeshed_dir())
    cls = CallArgument(kind="class", symbol="pick/B#")
    fn = CallArgument(kind="lambda", symbol="app/a#f(sig).", captures=0)

    def returned(name: str, argument: CallArgument):
        return _returns(libraries.call_returns("pick#", name, [argument]))

    assert returned("make", cls) == ("narrowed", [("pick/X#", []), ("pick/Y#", [])])
    assert returned("cb", fn) == ("narrowed", [("pick/X#", []), ("pick/Y#", [])])
    assert returned("fx", fn) == ("narrowed", [("pick/X#", []), ("pick/Y#", [])])
    assert returned("anyc", fn) == ("resolved", [("pick/X#", [])])
    assert returned("anyt", cls) == ("resolved", [("pick/X#", [])])


_WEB = {
    "web/__init__.py": "from .globals import request as request\n",
    "web/py.typed": "",
    "web/globals.py": "from .req import Request\n\nrequest: Request\n",
    "web/req.py": (
        "from .maps import Bag, Names\n\n"
        "class Base:\n"
        "    names: Names\n"
        "    def __init__(self, headers: Bag):\n"
        "        self.headers = headers\n"
        "    @property\n"
        "    def args(self) -> Bag:\n"
        "        ...\n"
        "    def method(self) -> Bag:\n"
        "        ...\n\n"
        "class Request(Base):\n"
        "    pass\n"
    ),
    "web/maps.py": "class Bag:\n    def get(self, key: str): ...\n\nclass Names(Bag): ...\n",
}


def test_an_attribute_of_a_library_variable_is_a_call_on_its_defining_class(tmp_path: Path):
    """`request.args` (a property), `request.names` (a class-body annotation) and
    `request.headers` (the annotated parameter `__init__` assigns) are each a call named for the
    attribute on `Base`, the class whose file declares it, giving the type its file writes; the
    `.get` on the result has that call's result as its receiver. A method is no attribute: no
    producer."""
    web = _install(tmp_path / "site", "web", "1.0.0", _WEB)

    _, tree = _scan(
        tmp_path,
        {
            "app/main.py": (
                "from web import request\n"
                "def handler():\n"
                "    request.args.get('a')\n"
                "    request.headers.get('h')\n"
                "    request.names.get('n')\n"
                "    request.method.get('m')\n"
            )
        },
        (web,),
    )

    calls = [
        (s.target.owner, s.target.name, s.receiver, s.result)
        for s in _sites(tree, "app/main#handler")
    ]
    base = "web/req/Base#"
    assert calls[:2] == [(base, "args", 0, 1), ("web/maps/Bag#", "get", 1, 2)]
    assert calls[2:4] == [(base, "headers", 3, 4), ("web/maps/Bag#", "get", 4, 5)]
    assert calls[4:6] == [(base, "names", 6, 7), ("web/maps/Names#", "get", 7, 8)]
    assert all(name != "method" or owner != base for owner, name, _, _ in calls)


def test_a_library_attribute_read_in_an_if_test_is_written_once(tmp_path: Path):
    """`if request.args:` with an early `return`: the test's guard reads it again for each arm
    and for what follows (`_fields`), and writes no call of its own: one `args` call (OI-542)."""
    web = _install(tmp_path / "site", "web", "1.0.0", _WEB)

    _, tree = _scan(
        tmp_path,
        {
            "app/main.py": (
                "from web import request\n"
                "def handler():\n"
                "    if request.args:\n"
                "        return None\n"
                "    print('x')\n"
            )
        },
        (web,),
    )

    assert [s.target.name for s in _sites(tree, "app/main#handler")].count("args") == 1


def _bad_library(tmp_path: Path, table_cap: int | None = None) -> Libraries:
    broken = _install(tmp_path / "site", "broken", "1.0", {"broken/__init__.py": "def (:\n"})
    return Libraries((broken,), typeshed_dir(), tmp_path / "site", table_cap=table_cap)


def test_the_table_cache_evicts_past_the_cap():
    libraries = Libraries((), typeshed_dir(), table_cap=2)

    for module in ("subprocess", "os", "json"):
        libraries.table(module)

    assert len(libraries._tables) == 2
    assert "subprocess" not in libraries._tables


def test_eviction_then_reparse_answers_identically():
    libraries = Libraries((), typeshed_dir(), table_cap=1)
    command = CallArgument(kind="array", elements=[_argument("string", "ls")])

    first = _returns(libraries.call_returns("subprocess#", "run", [command]))
    libraries.table("os")
    assert "subprocess" not in libraries._tables
    again = _returns(libraries.call_returns("subprocess#", "run", [command]))

    assert first is not None
    assert again == first


def test_a_failed_parse_stays_failed_after_eviction(tmp_path: Path):
    libraries = _bad_library(tmp_path, table_cap=1)

    assert libraries.table("broken") is None
    libraries.table("os")
    assert "broken" not in libraries._tables
    assert libraries.table("broken") is None


def test_no_cap_means_no_eviction():
    libraries = Libraries((), typeshed_dir())

    for module in ("subprocess", "os", "json"):
        libraries.table(module)

    assert len(libraries._tables) == 3


def test_the_version_tests_of_an_evicted_module_are_read_again():
    capped = Libraries((), typeshed_dir(), table_cap=1)
    plain = Libraries((), typeshed_dir())
    capped.table("subprocess")
    plain.table("subprocess")
    capped.table("os")
    assert "subprocess" not in capped._tables

    assert capped._version_tests("subprocess") == plain._version_tests("subprocess")
    assert capped._version_tests("subprocess") is not None


# A library class a module class has in its lookup order has its functions' bodies read as a
# module method's are (ruling 2026-11-23, option B): what `super().dispatch(...)` in a library
# `dispatch` is, is read off the body's own call sites.
_VIEWS = {
    "views/py.typed": "",
    "views/__init__.py": "",
    "views/base.py": (
        "class Guard:\n"
        "    def dispatch(self, request, *args):\n"
        "        if request.user is None:\n"
        "            return None\n"
        "        return super().dispatch(request, *args)\n"
        "class Typed:\n"
        "    def dispatch(self, request):\n"
        "        return request.method.lower()\n"
    ),
}


def _shape(fact: CallSiteFact) -> dict[str, object]:
    """A call site as the facts hold it, without where it was written and by which file."""
    held = fact.model_dump(exclude={"document_id", "caller", "line", "column"})
    return {**held, "target": {**held["target"], "owner": None}}


def test_a_library_class_in_a_lookup_order_has_its_method_bodies_read(tmp_path: Path):
    """`Mine(Guard)`: `Guard.dispatch` is a method `symbol` of the header document, and its
    call sites are the ones the same class written in the module gets, `super().dispatch(...)`
    a `special` call of `dispatch`. `Typed` is only a parameter's type, in no class's lookup
    order: its methods stay unread."""
    views = _install(tmp_path / "site", "views", "1.0", _VIEWS)
    _, tree = _scan(
        tmp_path,
        {
            "app/main.py": (
                "from views.base import Guard, Typed\n"
                "class Mine(Guard): ...\n"
                "def use(t: Typed): ...\n"
            ),
            "app/copy.py": _VIEWS["views/base.py"],
        },
        (views,),
    )

    header_methods = [
        bare_descriptor(fact.symbol).split("(")[0]
        for _, document, facts in tree
        if document.header_only
        for fact in facts
        if isinstance(fact, SymbolFact)
        and fact.construct_kind == "method"
        and "#<clinit>(" not in fact.symbol
    ]
    assert "views/base/Guard#dispatch" in header_methods
    assert not [one for one in header_methods if one.startswith("views/base/Typed#")]
    library = _sites(tree, "views/base/Guard#dispatch(")
    module = _sites(tree, "app/copy/Guard#dispatch(")
    assert [_shape(fact) for fact in library] == [_shape(fact) for fact in module]
    assert [
        (fact.invoke_kind, fact.target.name) for fact in library if fact.invoke_kind == "special"
    ] == [("special", "dispatch")]
    assert not _sites(tree, "views/base/Typed#")


def test_a_nested_library_class_in_a_lookup_order_has_its_method_bodies_read(tmp_path: Path):
    """OI-545: `Mine(Outer.Inner)`: the nested class's method bodies are read as a top-level
    one's are; `Outer`'s own methods, in no lookup order, stay unread."""
    nested = {
        "views/py.typed": "",
        "views/__init__.py": "",
        "views/base.py": (
            "class Outer:\n"
            "    def own(self):\n        return self.x()\n"
            "    class Inner:\n"
            "        def dispatch(self, request, *args):\n"
            "            return super().dispatch(request, *args)\n"
        ),
    }
    views = _install(tmp_path / "site", "views", "1.0", nested)
    _, tree = _scan(
        tmp_path,
        {"app/main.py": "from views.base import Outer\nclass Mine(Outer.Inner): ...\n"},
        (views,),
    )

    library = _sites(tree, "views/base/Outer$Inner#dispatch(")
    assert [
        (fact.invoke_kind, fact.target.name) for fact in library if fact.invoke_kind == "special"
    ] == [("special", "dispatch")]
    assert not _sites(tree, "views/base/Outer#own(")


def test_a_library_function_with_no_return_type_returns_the_class_it_builds(tmp_path: Path):
    """`def make(self): thing = Thing(); return thing` states no return type: the class it
    builds and hands back is the owner of a call on the result (Flask-RESTX's
    `Api.namespace`). A body that hands back something else on some path says nothing."""
    site = tmp_path / "site-packages"
    library = _install(
        site,
        "kit",
        "1.0",
        {
            "kit/__init__.py": (
                "class Thing:\n"
                "    def use(self):\n"
                "        return 1\n"
                "class Maker:\n"
                "    def make(self, *args):\n"
                "        thing = Thing(*args)\n"
                "        self.keep(thing)\n"
                "        return thing\n"
                "    def direct(self):\n"
                "        return Thing()\n"
                "    def either(self, flag):\n"
                "        if flag:\n"
                "            return None\n"
                "        return Thing()\n"
                "    def given(self, thing=None):\n"
                "        if thing is None:\n"
                "            thing = Thing()\n"
                "        return thing\n"
                "    def keep(self, thing):\n"
                "        self.kept = thing\n"
            )
        },
    )
    _, tree = _scan(
        tmp_path,
        {
            "app/run.py": (
                "from kit import Maker\n"
                "def go():\n"
                "    maker = Maker()\n"
                "    maker.make('a').use()\n"
                "    maker.direct().use()\n"
                "    maker.either(True).use()\n"
                "    maker.given().use()\n"
            )
        },
        (library,),
    )

    owners = [site.target.owner for site in _sites(tree, "app/run#go") if site.target.name == "use"]
    assert owners == ["kit/Thing#", "kit/Thing#", None, None]


def test_a_library_property_with_no_return_type_is_still_a_call(tmp_path: Path):
    """`router.urls` on a library class whose `urls` is a `@property` that writes no return
    type: the read is a call of the property on the class that defines it, as a typed one is
    (a value model may state what it gives). So too on a class of the module that takes the
    property from the library class. A plain attribute runs no property: its read names no class."""
    site = tmp_path / "site-packages"
    library = _install(
        site,
        "kit",
        "1.0",
        {
            "kit/__init__.py": (
                "class Base:\n"
                "    plain = 1\n"
                "    @property\n"
                "    def urls(self):\n"
                "        return []\n"
                "class Router(Base):\n"
                "    pass\n"
            )
        },
    )
    _, tree = _scan(
        tmp_path,
        {
            "app/run.py": (
                "from kit import Router\n"
                "class Mine(Router):\n"
                "    def extra(self):\n"
                "        return 1\n"
                "router = Router()\n"
                "mine = Mine()\n"
                "first = router.urls\n"
                "second = mine.urls\n"
                "third = router.plain\n"
            )
        },
        (library,),
    )

    reads = [
        (site.target.owner, site.target.name)
        for site in _sites(tree, "app/run#<clinit>")
        if site.target.name in ("urls", "plain")
    ]
    assert reads == [("kit/Base#", "urls"), ("kit/Base#", "urls"), (None, "plain")]
