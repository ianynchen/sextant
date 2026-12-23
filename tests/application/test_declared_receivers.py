"""Receiver binding with declared types (OI-324 part 2): what the module's own code declares
answers where the code it runs does not.

The walk follows a call's result into its callee's body first, path by path; on a return path
the body answers with no type, and for a method with no body (a `Protocol`'s, an abstract
one), the method's declared return type answers, with `declared` evidence. Each test scans a
small tree with the real scanner and runs the real pipeline (`test_receiver_binding`)."""

import json
from pathlib import Path

import pytest
from resolving import resolve_site
from test_fastapi_routes import _resolved as _resolved_with
from test_receiver_binding import _A, _CLIENT, _PREFIX, _SESSION, _bound, _edges, _resolved, _site

from sextant.application.ports.detector import LibraryRoot
from sextant.domain.symbols import bare_descriptor
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_USER = "app/a/User#"
_MODELS = (
    "from typing import Protocol\n"
    "class User:\n"
    "    def save(self):\n"
    "        return 1\n"
    "class Admin(User):\n"
    "    def save(self):\n"
    "        return 2\n"
)
_F = "app/b#f(sig_dd69782a)."


def _rows(workspace, site):
    return [(row["owner"], row["evidence"], row["reason"]) for row in _bound(workspace, site)]


def test_a_declared_return_answers_for_a_library_value_the_body_returns(tmp_path: Path):
    """`load() -> User` returns what an unread library call gives (`json.loads`, or a
    `Mock()`): the declared `User` answers, `declared`, with edges to `User.save` and its
    override. The written return is the result's type for the owner of a call (ruled
    2026-12-02), so the body's `external` no longer stands beside it (round 1, item 6)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS + "import json\ndef load() -> User:\n    return json.loads('x')\n",
            "b.py": "from app.a import load\ndef f():\n    load().save()\n",
        },
    )
    site = _site(workspace, _F, "save")
    assert sorted(_rows(workspace, site), key=str) == [(_USER, "declared", None)]
    assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    assert sorted(str(row["callee"]) for row in _edges(workspace, site) if row["callee"]) == [
        _PREFIX + "app/a/Admin#save(sig_dd69782a).",
        _PREFIX + "app/a/User#save(sig_dd69782a).",
    ]
    workspace.close()


def test_the_bodys_own_type_stays_the_answer_on_its_path(tmp_path: Path):
    """`make() -> User` returning `Admin()`: the body's `Admin` is what runs, `syntax`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS + "def make() -> User:\n    return Admin()\n",
            "b.py": "from app.a import make\ndef f():\n    make().save()\n",
        },
    )
    assert _rows(workspace, _site(workspace, _F, "save")) == [("app/a/Admin#", "syntax", None)]
    workspace.close()


def test_a_protocol_method_with_no_body_answers_with_its_declaration(tmp_path: Path):
    """A `Protocol` method has no body: its declared `User` is the only answer."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS + "class Store(Protocol):\n    def get(self) -> User: ...\n",
            "b.py": "from app.a import Store\ndef f(store: Store):\n    store.get().save()\n",
        },
    )
    assert _rows(workspace, _site(workspace, _F, "save")) == [(_USER, "declared", None)]
    workspace.close()


def test_a_declared_union_is_each_of_its_classes(tmp_path: Path):
    """`-> User | Store` is a closed list: one row per class, the site `narrowed`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS
            + "class Store:\n    def save(self):\n        return 3\n"
            + "def pick() -> User | Store | None:\n    return unknown()\n",
            "b.py": "from app.a import pick\ndef f():\n    pick().save()\n",
        },
    )
    rows = _bound(workspace, _site(workspace, _F, "save"))
    assert sorted((row["owner"], row["evidence"], row["resolution"]) for row in rows) == [
        ("app/a/Store#", "declared", "narrowed"),
        (_USER, "declared", "narrowed"),
    ]
    workspace.close()


def test_a_call_of_a_declared_class_object_constructs_it(tmp_path: Path):
    """A declared `-> type[User]` is the class (A11; the facts keep `type[...]`), so
    `m.kind()()`, with `m` bound by the resolver, constructs a `User`: never `User.__call__`.
    No constructor of `User` is written, so no edge, and the row says why."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS
            + "class Maker:\n    def kind(self) -> type[User]:\n        return unknown()\n",
            "b.py": "from app.a import Maker\ndef f(m):\n    m.kind()()\n"
            "def g():\n    f(Maker())\n",
        },
    )
    site = _site(workspace, "app/b#f(sig_dd69782a).", "__call__")
    ((owner, _, reason),) = _rows(workspace, site)
    assert (owner, reason) == (None, "not_readable")
    (row,) = _bound(workspace, site)
    assert "calling it constructs it" in str(row["detail"])
    assert not [row for row in _edges(workspace, site) if row["callee"]]
    workspace.close()


def test_an_unannotated_callee_is_followed_as_before(tmp_path: Path):
    """No declaration, no new answer: the body's unread result stays a reason."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS + "import json\ndef load():\n    return json.loads('x')\n",
            "b.py": "from app.a import load\ndef f():\n    load().save()\n",
        },
    )
    ((owner, _, reason),) = _rows(workspace, _site(workspace, _F, "save"))
    assert owner is None and reason is not None
    workspace.close()


def test_a_decorated_function_declares_nothing_for_its_call(tmp_path: Path):
    """`@contextmanager`-shaped: the name holds what the decorator made, so a call of it is
    that value's, which `load`'s own `-> User` does not describe."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS
            + "import json, functools\n"
            + "def deco(f):\n    return functools.partial(f)\n"
            + "@deco\ndef load() -> User:\n    return json.loads('x')\n",
            "b.py": "from app.a import load\ndef f():\n    load().save()\n",
        },
    )
    assert not [row for row in _bound(workspace, _site(workspace, _F, "save")) if row["owner"]]
    workspace.close()


def test_a_call_in_the_callees_own_file_takes_its_declaration_too(tmp_path: Path):
    """The call on the result of a same-file function keeps its owner to the resolver, which
    answers as for a call from another file."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _MODELS
            + "import json\ndef load() -> User:\n    return json.loads('x')\n"
            + "def f():\n    load().save()\n",
        },
    )
    assert sorted(
        _rows(workspace, _site(workspace, "app/a#f(sig_dd69782a).", "save")), key=str
    ) == [(_USER, "declared", None)]
    workspace.close()


# -- attributes declared in a class body (step 3) ------------------------------------------

_CLIENTS = (
    "class HttpClient:\n"
    "    def get(self):\n"
    "        return 1\n"
    "class FastClient(HttpClient):\n"
    "    def get(self):\n"
    "        return 2\n"
)


def test_an_attribute_no_code_writes_is_its_declaration(tmp_path: Path):
    """A dataclass's `client: HttpClient`: its generated `__init__` is not code we read, so
    the declaration answers, `declared`, and the edges reach the override too."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _CLIENTS
            + "from dataclasses import dataclass\n@dataclass\nclass Service:\n"
            + "    client: HttpClient\n    def run(self):\n        self.client.get()\n",
        },
    )
    site = _site(workspace, "app/a/Service#run(sig_dd69782a).", "get")
    assert _rows(workspace, site) == [("app/a/HttpClient#", "declared", None)]
    assert len(_edges(workspace, site)) == 2
    workspace.close()


def test_a_subclass_redeclaring_the_attribute_is_one_more_class(tmp_path: Path):
    """Ruling R33: a read in `Service` takes `Service`'s declaration and each subtype's, here
    `Fast`'s narrower `client: FastClient` in another file: a closed list, one row each."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _CLIENTS
            + "class Service:\n    client: HttpClient\n"
            + "    def run(self):\n        self.client.get()\n",
            "b.py": "from app.a import Service, FastClient\n"
            "class Fast(Service):\n    client: FastClient\n",
        },
    )
    site = _site(workspace, "app/a/Service#run(sig_dd69782a).", "get")
    assert sorted(_rows(workspace, site)) == [
        ("app/a/FastClient#", "declared", None),
        ("app/a/HttpClient#", "declared", None),
    ]
    workspace.close()


def test_a_write_the_walk_reads_a_type_of_stays_the_answer(tmp_path: Path):
    """`self.client = FastClient()` is what the object holds: `syntax`, the declaration aside."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _CLIENTS
            + "class Service:\n    client: HttpClient\n"
            + "    def __init__(self):\n        self.client = FastClient()\n"
            + "    def run(self):\n        self.client.get()\n",
        },
    )
    site = _site(workspace, "app/a/Service#run(sig_dd69782a).", "get")
    assert _rows(workspace, site) == [("app/a/FastClient#", "syntax", None)]
    workspace.close()


def test_a_declaration_naming_another_files_alias_is_the_aliased_class(tmp_path: Path):
    """`Alias = HttpClient` in `a.py` is a field there; `c: Alias` in `b.py` names the class
    the alias is (round 1, item 3, read off `a.py`'s header), never the path `app/a/Alias#`,
    which no class carries."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _CLIENTS + "Alias = HttpClient\n",
            "b.py": "from app.a import Alias\nclass S:\n    c: Alias\n"
            "    def run(self):\n        self.c.get()\n",
        },
    )
    site = _site(workspace, "app/b/S#run(sig_dd69782a).", "get")
    assert [row["owner"] for row in _bound(workspace, site) if row["owner"]] == [
        "app/a/HttpClient#"
    ]
    workspace.close()


# -- a generic class from another file (step 6) --------------------------------------------

_REPO = (
    _MODELS
    + "from typing import Generic, TypeVar\n"
    + "T = TypeVar('T')\n"
    + "class Repo[M]:\n"
    + "    def get(self) -> M:\n"
    + "        return unknown()\n"
    + "class Old(Generic[T]):\n"
    + "    def first(self) -> T | None:\n        return unknown()\n"
    + "class Mid[X](Repo[X]):\n"
    + "    pass\n"
)


def test_a_subclass_in_another_file_fills_its_generic_parents_parameters(tmp_path: Path):
    """`UserRepo(Repo[User])`: `get`'s declared `M` is `User` on a `UserRepo`, through the
    parent's written type arguments, PEP 695 or `Generic[T]`, one hop or two."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _REPO,
            "b.py": "from app.a import Repo, Old, Mid, User\n"
            "class UserRepo(Repo[User]):\n    pass\n"
            "class OldRepo(Old[User]):\n    pass\n"
            "class Leaf(Mid[User]):\n    pass\n"
            "def f(r: UserRepo, o: OldRepo, l: Leaf):\n"
            "    r.get().save()\n"
            "    o.first().save()\n"
            "    l.get().save()\n",
        },
    )
    saves = sorted(
        (int(str(row["ordinal"])), row["owner"], row["evidence"])
        for row in workspace.query("bound_receivers")
        if str(row["caller"]).endswith(_F) and row["owner"]
    )
    assert [(owner, evidence) for _, owner, evidence in saves] == [(_USER, "declared")] * 3
    workspace.close()


def test_a_generic_parent_itself_leaves_its_parameter_unfilled(tmp_path: Path):
    """On a bare `Repo` nothing fills `M`: no answer, never a guessed one."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _REPO,
            "b.py": "from app.a import Repo\ndef f(r: Repo):\n    r.get().save()\n",
        },
    )
    assert not [row for row in _bound(workspace, _site(workspace, _F, "save")) if row["owner"]]
    workspace.close()


# -- `Self` (round 1, item 1) ------------------------------------------------------------

_FACTORY = (
    "from typing import Self\n"
    "class Repo:\n"
    "    @classmethod\n    def make(cls) -> Self:\n        return cls()\n"
    "    def find(self):\n        return 0\n"
    "    def again(self):\n        return self.make()\n"
    "class Other(Repo):\n    def find(self):\n        return 1\n"
)


def test_self_is_the_class_the_call_was_made_through(tmp_path: Path):
    """`UserRepo.make()`, `make` on `Repo` declared `-> Self`: the result is a `UserRepo`,
    exactly, though `UserRepo` is another file's class the resolver binds."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _FACTORY,
            "b.py": "from app.a import Repo\nclass UserRepo(Repo):\n"
            "    def find(self):\n        return 2\n"
            "def f():\n    UserRepo.make().find()\n",
        },
    )
    site = _site(workspace, _F, "find")
    assert [(r["owner"], r["evidence"], r["resolution"]) for r in _bound(workspace, site)] == [
        ("app/b/UserRepo#", "declared", "resolved")
    ]
    workspace.close()


def test_self_through_the_methods_own_receiver_is_the_class_or_a_subclass(tmp_path: Path):
    """`self.make()` inside `Repo`: the receiver is a `Repo` or any subclass, one row each."""
    workspace = _resolved(
        tmp_path,
        {"a.py": _FACTORY + "def f(r: Repo):\n    r.again().find()\n"},
    )
    site = _site(workspace, "app/a#f(sig_dd69782a).", "find")
    assert sorted(str(r["owner"]) for r in _bound(workspace, site)) == [
        "app/a/Other#",
        "app/a/Repo#",
    ]
    workspace.close()


def test_a_class_a_package_re_exports_is_named_by_where_it_is_defined(tmp_path: Path):
    """`from app.pkg import Order`, `app/pkg/__init__.py` re-exporting it from `.order`: the
    call names `app/pkg/order/Order#`, the class, and reaches its body (round 1, item 3)."""
    workspace = _resolved(
        tmp_path,
        {
            "pkg/__init__.py": "from .order import Order\n",
            "pkg/order.py": "class Order:\n    def total(self):\n        return 1\n",
            "b.py": "from app.pkg import Order\ndef f(o: Order):\n    o.total()\n",
        },
    )
    site = _site(workspace, _F, "total")
    assert [row["callee"] for row in _edges(workspace, site)] == [
        _PREFIX + "app/pkg/order/Order#total(sig_dd69782a)."
    ]
    workspace.close()


def test_a_written_parameter_type_fills_the_paths_its_callers_leave_open(
    tmp_path: Path,
):
    """`self.session` written from `__init__`'s `session: Session`, called with a value that
    comes from outside (`f(s)`, nothing calls `f`): the callers' path ends `external`, and the
    written type answers in its place, `declared` (round 2, item 2; ruled 2026-12-02)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class Session:\n    def run(self):\n        return 1\n"
            "class Repo:\n"
            "    def __init__(self, session: Session):\n        self.session = session\n"
            "    def go(self):\n        self.session.run()\n",
            "b.py": "from app.a import Repo\ndef f(s):\n    Repo(s).go()\n",
        },
    )
    site = _site(workspace, "app/a/Repo#go(sig_dd69782a).", "run")
    assert sorted(_rows(workspace, site), key=str) == [("app/a/Session#", "declared", None)]
    workspace.close()


_INJECTED = (
    "from typing import Protocol\n"
    "class Repo(Protocol):\n    def get(self) -> int: ...\n"
    "class Base:\n    def get(self):\n        return 0\n"
    "class Sub(Base):\n    def get(self):\n        return 1\n"
    "class Other(Base):\n    def get(self):\n        return 2\n"
    "class SqlRepo:\n    def get(self):\n        return 3\n"
    "class Svc:\n"
    "    def __init__(self, repo: Repo, base: Base):\n"
    "        self.repo = repo\n        self.base = base\n"
    "    def run(self):\n        self.repo.get()\n        self.base.get()\n"
)


def test_the_callers_value_answers_before_the_written_parameter_type(tmp_path: Path):
    """The reviewer's shapes: a `Protocol` parameter given a `SqlRepo()` is a `SqlRepo`, and a
    `Base` parameter given a `Sub()` is a `Sub`, each `syntax`, with an edge to that class's
    method only; the written type is never the answer where a caller states the value."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _INJECTED,
            "b.py": "from app.a import Svc, SqlRepo, Sub\ndef main():\n    Svc(SqlRepo(), Sub()).run()\n",
        },
    )
    run = "app/a/Svc#run(sig_dd69782a)."
    repo, base = [
        (str(row["caller"]), int(str(row["ordinal"])))
        for row in workspace.query("call_sites")
        if row["caller"] == _PREFIX + run and row["name"] == "get"
    ]
    assert _rows(workspace, repo) == [("app/a/SqlRepo#", "syntax", None)]
    assert _rows(workspace, base) == [("app/a/Sub#", "syntax", None)]
    assert [row["callee"] for row in _edges(workspace, base)] == [
        _PREFIX + "app/a/Sub#get(sig_dd69782a)."
    ]
    workspace.close()


def test_a_library_value_passed_for_a_written_parameter_type_is_the_written_type(
    tmp_path: Path,
):
    """`Svc(json.loads(a), json.loads(b))`: the callers' value comes from a library call that
    returns `Any` (`external`), and the written type answers in its place: for the owner of
    a call the written type is the type (ruled 2026-12-02, reversing round 2's `partial`). A
    library class's construction (`Mock()`) is no such value: the code fixes its class
    (ruling R17)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _INJECTED,
            "b.py": "import json\nfrom app.a import Svc\n"
            "def main():\n    Svc(json.loads('{}'), json.loads('[]')).run()\n",
        },
    )
    run = "app/a/Svc#run(sig_dd69782a)."
    for site in [
        (str(row["caller"]), int(str(row["ordinal"])))
        for row in workspace.query("call_sites")
        if row["caller"] == _PREFIX + run and row["name"] == "get"
    ]:
        rows = _bound(workspace, site)
        assert {row["resolution"] for row in rows} == {"resolved"}
        assert all(row["evidence"] == "declared" for row in rows)
    workspace.close()


def test_a_library_methods_written_return_is_the_type_past_the_body_that_called_it(
    tmp_path: Path,
):
    """`get()` returns `Logger.getChild()`, written `-> Self` in the library's type file: the
    written return is the result's type (ruled 2026-12-02) where the value leaves the body
    that made the call, as it is inside it; `Self` is the class the call was made on."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "import logging\ndef get():\n    return logging.Logger('a').getChild('b')\n",
            "b.py": "from app.a import get\ndef f():\n    get().info('x')\n",
        },
    )
    assert _rows(workspace, _site(workspace, _F, "info")) == [("logging/Logger#", "declared", None)]
    workspace.close()


def test_a_library_method_whose_overloads_return_different_types_gives_none(tmp_path: Path):
    """`Connection.cursor()`'s overloads return a `Cursor`, or the `factory` argument's class:
    which one runs is not read here, so no written return is taken (never the first one's
    `Cursor`, which a `cursor(Mine)` call does not return)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "import sqlite3\n"
            "class Mine(sqlite3.Cursor):\n"
            "    pass\n"
            "def get(conn: sqlite3.Connection):\n"
            "    return conn.cursor(Mine)\n",
            "b.py": "from app.a import get\ndef f(conn):\n    get(conn).fetchone()\n",
        },
    )
    assert [owner for owner, _, _ in _rows(workspace, _site(workspace, _F, "fetchone"))] == [None]
    workspace.close()


# -- the walk over a lattice of callers (round 2, ruling R39) ------------------------------


def _lattice(width: int, depth: int) -> dict[str, str]:
    """A session handed down `depth` levels of `width` services, every service calling every
    service of the next level, the last one building a `Repo` that reads `self.session`:
    `width ** depth` paths over `width * depth` parameters (polar's repository shape)."""
    lines = ["from app.repo import Repo\n"]
    for level in range(depth):
        for one in range(width):
            lines.append(f"def s{level}_{one}(session):\n")
            if level == depth - 1:
                lines.append("    return Repo(session).get()\n")
            else:
                lines.extend(f"    s{level + 1}_{k}(session)\n" for k in range(width))
    lines.append("def main(session):\n" + "".join(f"    s0_{k}(session)\n" for k in range(width)))
    return {
        "repo.py": "class Repo:\n    def __init__(self, session):\n        self.session = session\n"
        "    def get(self):\n        return self.session.execute('select 1')\n",
        "service.py": "".join(lines),
    }


_GET = "app/repo/Repo#get(sig_dd69782a)."


def test_a_lattice_of_callers_is_walked_once_per_parameter(tmp_path: Path):
    """2 x 18 is 262,144 paths over 36 parameters: the walk works out each parameter's paths
    upward once and stops enumerating at the path cap, so it ends at once, `non_enumerable`."""
    import time

    started = time.perf_counter()
    workspace = _resolved(tmp_path, _lattice(2, 18))
    elapsed = time.perf_counter() - started
    rows = _bound(workspace, _site(workspace, _GET, "execute"))
    assert {row["reason"] for row in rows} == {"non_enumerable"}
    assert elapsed < 5
    workspace.close()


def test_the_paths_of_a_small_lattice_are_each_their_own_row(tmp_path: Path):
    """2 x 4 is 16 paths, under the cap: one row per path, each `external` (`main` has no
    caller), exactly the product of the choices at each level, never combined."""
    workspace = _resolved(tmp_path, _lattice(2, 4))
    rows = _bound(workspace, _site(workspace, _GET, "execute"))
    prefix = _PREFIX + "app/service#"
    expected = {
        " > ".join(
            [f"{prefix}main(sig_dd69782a).@{a}"]
            + [
                f"{prefix}s{level}_{choice}(sig_dd69782a).@{nxt}"
                for level, (choice, nxt) in enumerate(zip((a, b, c, d), (b, c, d, 0), strict=True))
            ]
        )
        for a in (0, 1)
        for b in (0, 1)
        for c in (0, 1)
        for d in (0, 1)
    }
    assert {str(row["path_id"]) for row in rows} == expected
    assert {(row["owner"], row["reason"]) for row in rows} == {(None, "external")}
    workspace.close()


# -- the written type beside every path with no value (round 3, ruling R40) ----------------

_NODE = (
    "class Node:\n    def visit(self):\n        return 1\n"
    "class Leaf(Node):\n    def visit(self):\n        return 2\n"
    "class Holder:\n"
    "    def __init__(self, n: Node):\n        self.n = n\n"
    "    def go(self):\n        self.n.visit()\n"
)
_GO = "app/a/Holder#go(sig_dd69782a)."


def _rows_at(workspace, site) -> set[tuple]:
    return {(row["owner"], row["evidence"], row["reason"]) for row in _bound(workspace, site)}


def test_the_written_type_replaces_a_path_the_walk_could_not_read(tmp_path: Path):
    """A caller passes a value the walk cannot read (`not_readable`, a dict literal): the
    written `dict` answers in its place, `declared` (ruled 2026-12-02)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class Box:\n    def __init__(self, d: dict):\n        self.d = d\n"
            "    def go(self):\n        self.d.get('x')\n"
            "def main():\n    Box({'a': 1}).go()\n"
        },
    )
    rows = _rows_at(workspace, _site(workspace, "app/a/Box#go(sig_dd69782a).", "get"))
    assert ("builtins/dict#", "declared", None) in rows
    assert (None, "syntax", "not_readable") not in rows
    workspace.close()


def test_the_written_type_replaces_a_cycle_and_a_capped_set(tmp_path: Path):
    """A `Holder` built only from inside a recursion ends in `cycle`; a `Node` handed down a
    2 x 10 lattice ends `non_enumerable` past the cap. The written `Node` answers in place of
    each (ruled 2026-12-02)."""
    walk = "def walk(n):\n    Holder(n).go()\n    walk(n)\n"
    workspace = _resolved(tmp_path, {"a.py": _NODE + walk})
    rows = _rows_at(workspace, _site(workspace, _GO, "visit"))
    assert ("app/a/Node#", "declared", None) in rows
    assert (None, "syntax", "cycle") not in rows
    workspace.close()

    files = _lattice(2, 10)
    files["repo.py"] = (
        files["repo.py"]
        .replace("def __init__(self, session):", "def __init__(self, session: Node):")
        .replace("self.session.execute('select 1')", "self.session.visit()")
        .replace("class Repo:", "class Node:\n    def visit(self):\n        return 1\nclass Repo:")
    )
    workspace = _resolved(tmp_path / "lattice", files)
    rows = _rows_at(workspace, _site(workspace, _GET, "visit"))
    assert ("app/repo/Node#", "declared", None) in rows
    assert (None, "syntax", "non_enumerable") not in rows
    workspace.close()


def test_the_written_type_does_not_sit_beside_a_value_that_escaped(tmp_path: Path):
    """`make` is handed on as a value, so its parameter may also come from callers the module
    does not show: that path `escapes`. It has a value, whichever caller made it, so the
    written type is not added beside it."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _NODE + "def make(n: Node):\n    Holder(n).go()\n"
            "CALLBACKS = [make]\n"
            "def main():\n    make(Leaf())\n",
        },
    )
    rows = _rows_at(workspace, _site(workspace, _GO, "visit"))
    assert any(reason == "escapes" for _, _, reason in rows), rows
    assert ("app/a/Node#", "declared", None) not in rows
    workspace.close()


# -- written types, part 1 (plan 2026-12-06 Task 8: A6, A7, A8) ----------------------------


def _installed(site: Path, name: str, files: dict[str, str]) -> LibraryRoot:
    """A distribution as an installer leaves it: its files, and a `.dist-info` whose `RECORD`
    lists them (`tests/ingress/extract/python/test_libraries._install`)."""
    info = site / f"{name}-1.0.dist-info"
    written = {**files, f"{info.name}/METADATA": f"Metadata-Version: 2.1\nName: {name}\n"}
    for relative, text in written.items():
        (site / relative).parent.mkdir(parents=True, exist_ok=True)
        (site / relative).write_text(text, encoding="utf-8")
    record = [f"{relative},sha256=x,1" for relative in files] + [f"{info.name}/RECORD,,"]
    (info / "RECORD").write_text("\n".join(record) + "\n", encoding="utf-8")
    return LibraryRoot(coordinate=name, version="1.0", archive=site)


_LIB = {
    "stublib/__init__.py": "class Session:\n    def get(self, url): ...\n"
    "class LibBase:\n    session: Session\n",
    "stublib/py.typed": "",
}


@pytest.mark.parametrize(
    "init",
    ["", "    def __init__(self, blob):\n        self.session = pickle.loads(blob)\n"],
    ids=["no write", "an external write"],
)
def test_a_library_class_body_annotation_is_the_type(tmp_path: Path, init: str):
    """A6: `LibBase` (a library class, read through its header) declares `session: Session`,
    and `Session`'s lookup order, read through its header, defines no `__get__`: `self.session`
    in a module subclass is a `Session`, `declared`, as the scanner reads the same declaration
    on a parameter. The module never names `Session`: a header-read field's declared type gets
    its header too (ruling R28). A write by code nothing scanned (`pickle.loads`) does not stand
    beside the written type (ruled 2026-12-02, trust the written type)."""
    library = _installed(tmp_path / "site", "stublib", _LIB)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "import pickle\nfrom stublib import LibBase\n"
            "class C(LibBase):\n" + init + "    def run(self, u):\n        self.session.get(u)\n"
        },
        locked={"stublib": "1.0"},
    )
    site = _site(workspace, "app/a/C#run(sig_dd69782a).", "get")
    assert _rows(workspace, site) == [("stublib/Session#", "declared", None)]
    assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    workspace.close()


def test_self_annotated_write_is_the_field_type(tmp_path: Path):
    """A7: `self.s: Session = make()` in a method declares the attribute as a class-body
    `s: Session` does (PEP 526): the write's unread value takes the declared `Session`; an
    empty `{}` written `dict[str, Client]` is the declared `dict`. The declaration is the
    method's (`method_fields`), never a field of the class's wire shape (ruling R27)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "class W:\n"
            "    def __init__(self):\n"
            "        self.s: Session = make()\n"
            "        self.items: dict[str, Client] = {}\n"
            "    def run(self, u):\n"
            "        self.s.get(u)\n"
            "        self.items.values()\n"
        },
    )
    run = "app/a/W#run(sig_dd69782a)."
    assert _rows(workspace, _site(workspace, run, "get")) == [(_SESSION, "declared", None)]
    assert [owner for owner, _, _ in _rows(workspace, _site(workspace, run, "values"))] == [
        "builtins/dict#"
    ]
    # The method declares them: attributes for the call graph, never wire fields (R27).
    assert not [row for row in workspace.query("fields") if "W#" in str(row["symbol"])]
    fields = {
        bare_descriptor(str(row["symbol"])): json.loads(str(row["returns"]))
        for row in workspace.query("method_fields")
    }
    assert fields["app/a/W#items."]["symbol"] == "builtins/dict#"
    assert [one["symbol"] for one in fields["app/a/W#items."]["arguments"]] == [
        "builtins/str#",
        _CLIENT,
    ]
    workspace.close()


def test_a_field_from_a_typed_parameter_on_an_outside_object(tmp_path: Path):
    """A8: `W(s: Session)` keeps `s` on `self.s`, and no code of the module builds a `W`: the
    object comes from outside. The parameter's written `Session` is the type of every object
    the constructor builds, so `self.s.get(u)` is a `Session`, `declared`; the value reader
    still reads the field as `external` (OI-222)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "class W:\n"
            "    def __init__(self, s: Session):\n        self.s = s\n"
            "    def run(self, u):\n        self.s.get(u)\n"
        },
    )
    site = _site(workspace, "app/a/W#run(sig_dd69782a).", "get")
    assert _rows(workspace, site) == [(_SESSION, "declared", None)]
    assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    workspace.close()


def test_a_field_read_on_an_object_from_outside_is_its_parameters_written_type(tmp_path: Path):
    """A8, the research's `A8_outside` shape through a getter the code writes no return for:
    `handle(w: W)` is called by nothing here, so `w` is an object from outside, and the
    getters' reads drop `__init__`'s parameter writes for it (OI-222). The parameter's written
    `Session` holds for every object `W(...)` builds: `w.session.get(...)` is a `Session`,
    `declared`. The value reader still drops the write: `w.url()` is `external`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "class W:\n"
            "    def __init__(self, s: Session, url: str):\n"
            "        self._s = s\n        self._url = url\n"
            "    @property\n    def session(self):\n        return self._s\n"
            "    def url(self):\n        return self._url\n"
            "def handle(w: W):\n    w.session.get(w.url())\n"
        },
    )
    site = _site(workspace, "app/a#handle(sig_dd69782a).", "get")
    assert _rows(workspace, site) == [(_SESSION, "declared", None)]
    assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    (row,) = [
        row for row in workspace.query("call_sites") if (row["caller"], row["ordinal"]) == site
    ]
    assert [b.slots[0].reason for b in resolve_site(workspace, dict(row))] == ["external"]
    workspace.close()


_FIELDS = {
    "fieldlib/__init__.py": "class Field:\n    def clean(self, value):\n        return value\n"
    "class CharField(Field):\n    def strip(self, value):\n        return value\n",
    "fieldlib/py.typed": "",
}


def test_a_method_a_header_class_does_not_list_is_its_parents(tmp_path: Path):
    """Concern 1 (fix round 2): `CharField` is a library class known by its header alone (no
    module class has it in its lookup order, so its bodies are not read), and its header lists
    its methods: `clean` is not among them. A call of `clean` on a `CharField` runs the first
    class up its order that defines it, `Field`, whose body is read (a module class extends
    it), as dispatch reads a module class's order."""
    library = _installed(tmp_path / "site", "fieldlib", _FIELDS)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from fieldlib import CharField, Field\n"
            "class Mine(Field):\n    pass\n"
            "def run(v):\n    CharField().clean(v)\n"
        },
        locked={"fieldlib": "1.0"},
    )
    site = _site(workspace, "app/a#run(sig_dd69782a).", "clean")
    assert [str(e["callee"]).split(" ")[-1] for e in _edges(workspace, site)] == [
        "fieldlib/Field#clean(sig_dd69782a)."
    ]
    workspace.close()


_ALIASES = {
    "aliaslib/__init__.py": "class Base:\n    def run(self):\n        return 1\n"
    "class Leaf(Base):\n    def fast(self):\n        return 3\n    run = fast\n",
    "aliaslib/py.typed": "",
}


def test_a_class_body_alias_in_a_header_class_ends_the_lookup(tmp_path: Path):
    """`Leaf.run = fast` is a class attribute the header's `methods` does not list: a call
    of `run` on a `Leaf` runs that attribute's value, never `Base.run` up the order (review 2,
    as `_Walk._listed` stops at a written attribute)."""
    library = _installed(tmp_path / "site", "aliaslib", _ALIASES)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from aliaslib import Base, Leaf\nclass Mine(Base):\n    pass\n"
            "def g():\n    Leaf().run()\n"
        },
        locked={"aliaslib": "1.0"},
    )
    site = _site(workspace, "app/a#g(sig_dd69782a).", "run")
    assert "aliaslib/Base#run(sig_dd69782a)." not in [
        str(e["callee"]).split(" ")[-1] for e in _edges(workspace, site)
    ]
    workspace.close()


_BOXES = {
    "boxlib/__init__.py": "class Box[T]:\n    def get(self) -> T: ...\n"
    "class TextBox(Box[str]):\n    pass\n",
    "boxlib/py.typed": "",
}


def test_a_header_with_generic_parents_and_no_parameters_fills_them(tmp_path: Path):
    """`TextBox(Box[str])` declares no type parameter of its own; its header still writes the
    generic parent, so `get -> T` on a `TextBox` is a `str` (review 2, Minor 2: typeshed's
    `SimpleCookie(BaseCookie[str])`)."""
    library = _installed(tmp_path / "site", "boxlib", _BOXES)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from boxlib import TextBox\n"
            "def named(text: str):\n    return text\n"
            "class Holder:\n"
            "    def __init__(self):\n        self.box: TextBox = make()\n"
            "    def go(self):\n        self.box.get().upper()\n"
        },
        locked={"boxlib": "1.0"},
    )
    assert _rows(workspace, _site(workspace, "app/a/Holder#go(sig_dd69782a).", "upper")) == [
        ("builtins/str#", "declared", None)
    ]
    workspace.close()


# -- written types, part 2 (plan 2026-12-06 Task 9: A3, A5, A4) ----------------------------

_G = "app/b#g(sig_dd69782a)."


def test_a_library_decorator_factory_keeps_the_return(tmp_path: Path):
    """A3 (a): typeshed writes `lru_cache(maxsize) -> Callable[[Callable[..., _T]],
    _lru_cache_wrapper[_T]]` and `_lru_cache_wrapper[_T].__call__ -> _T`: the decorated
    `client`'s written `-> Session` fills `_T`, so `client()` is a `Session`. The file that
    reads the decorator's signature writes the owner itself (`compiler`). (Another file's
    call of `client` is not read: no fact carries the library decorator's signature.)"""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "import functools\n@functools.lru_cache(maxsize=1)\n"
            "def client() -> Session:\n    ...\n"
            "def h():\n    client().get('u')\n"
        },
    )
    site = _site(workspace, "app/a#h(sig_dd69782a).", "get")
    (row,) = [r for r in workspace.query("call_sites") if (r["caller"], r["ordinal"]) == site]
    assert row["owner"] == _SESSION
    assert [str(e["callee"]) for e in _edges(workspace, site)] == [
        _PREFIX + "app/a/Session#get(sig_dd69782a)."
    ]
    workspace.close()


def test_another_files_call_of_a_library_decorated_name_keeps_the_return(tmp_path: Path):
    """U4: the decorated name's FIELD fact carries the solved wrapper type
    (`functools/_lru_cache_wrapper[Session]`) in `signature.returns`, and the header closure
    reads `_lru_cache_wrapper.__call__ -> _T`: another file's `client()` is a `Session`. The
    same for `functools.cache`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "import functools\n@functools.lru_cache(maxsize=1)\n"
            "def client() -> Session:\n    return unknown()\n"
            "@functools.cache\ndef cached() -> Session:\n    return unknown()\n",
            "b.py": "from app.a import client, cached\n"
            "def g():\n    client().get('u')\n"
            "def k():\n    cached().get('u')\n",
        },
    )
    for caller in (_G, "app/b#k(sig_dd69782a)."):
        site = _site(workspace, caller, "get")
        assert [owner for owner, _, _ in _rows(workspace, site)] == [_SESSION]
        assert [str(e["callee"]) for e in _edges(workspace, site)] == [
            _PREFIX + "app/a/Session#get(sig_dd69782a)."
        ]
    workspace.close()


# tenacity's own written signatures (9.x `tenacity/__init__.py`), the parts a call reads; its
# `__init__` imports from its submodule `retry` before it defines `def retry`.
_TENACITY = {
    "tenacity/retry.py": "class retry_base:\n    pass\n"
    "def retry_if_exception_type() -> retry_base:\n    return retry_base()\n",
    "tenacity/__init__.py": "import typing as t\n"
    "from .retry import retry_base, retry_if_exception_type\n"
    "P = t.ParamSpec('P')\nR = t.TypeVar('R')\n"
    "class stop_after_attempt:\n    def __init__(self, max_attempt_number: int) -> None: ...\n"
    "class _RetryDecorated(t.Protocol[P, R]):\n"
    "    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R: ...\n"
    "class _AsyncRetryDecorator(t.Protocol):\n"
    "    def __call__(self, fn: t.Callable[P, t.Awaitable[R]])"
    " -> '_RetryDecorated[P, t.Awaitable[R]]': ...\n"
    "@t.overload\ndef retry(func: t.Callable[P, R]) -> _RetryDecorated[P, R]: ...\n"
    "@t.overload\ndef retry(*, sleep: t.Callable[[int | float], t.Awaitable[None]],"
    " stop: t.Any = ...) -> _AsyncRetryDecorator: ...\n"
    "@t.overload\ndef retry(sleep: t.Callable[[int | float], None] = ..., stop: t.Any = ...)"
    " -> t.Callable[[t.Callable[P, R]], _RetryDecorated[P, R]]: ...\n"
    "def retry(*dargs: t.Any, **dkw: t.Any) -> t.Any:\n    return dargs\n",
    "tenacity/py.typed": "",
}


def test_another_files_call_of_a_tenacity_retried_name_keeps_the_return(tmp_path: Path):
    """U4: tenacity writes `retry(stop=...) -> Callable[[Callable[P, R]], _RetryDecorated[P,
    R]]` and `_RetryDecorated.__call__ -> R`: the decorated `make_call`'s written
    `-> Session` fills `R` (the `ParamSpec` `P` nothing fills stays open), so another file's
    `make_call(...)` is a `Session`; so is a retried method's call, and the same file's call.
    tenacity's `__init__` imports from its submodule `retry` before it defines `def retry`."""
    library = _installed(tmp_path / "site", "tenacity", _TENACITY)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": _A + "from tenacity import retry, retry_if_exception_type, stop_after_attempt\n"
            "RETRIED = retry_if_exception_type()\n"
            "@retry(stop=stop_after_attempt(3))\n"
            "def make_call(endpoint: str) -> Session:\n    return unknown(endpoint)\n"
            "def h():\n    make_call('e').get('u')\n"
            "class Plugin:\n    @retry(stop=stop_after_attempt(3))\n"
            "    def fetch(self) -> Session:\n        return unknown()\n",
            "b.py": "from app.a import make_call, Plugin\n"
            "def g():\n    make_call('e').get('u')\n"
            "def k(p: Plugin):\n    p.fetch().get('u')\n",
        },
        locked={"tenacity": "1.0"},
    )
    # `retry(...)` is the function `__init__` defines, never the submodule `tenacity/retry`,
    # whose header (the module is a type) no call constructs.
    assert "tenacity/retry#" not in {row["owner"] for row in workspace.query("bound_receivers")}
    for caller in (_G, "app/b#k(sig_dd69782a).", "app/a#h(sig_dd69782a)."):
        site = _site(workspace, caller, "get")
        assert [str(e["callee"]) for e in _edges(workspace, site)] == [
            _PREFIX + "app/a/Session#get(sig_dd69782a)."
        ]
    for caller in (_G, "app/b#k(sig_dd69782a)."):
        site = _site(workspace, caller, "get")
        assert [owner for owner, _, _ in _rows(workspace, site)] == [_SESSION]
        assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    workspace.close()


_UNKEPT = {
    "unkept/__init__.py": "from typing import Any, Callable\n"
    "def logged(f: Callable[..., Any]) -> Callable[..., Any]:\n    return f\n"
    "def traced(f):\n    return f\n",
    "unkept/py.typed": "",
}


def test_a_library_decorator_that_does_not_keep_the_return_gives_none(tmp_path: Path):
    """U4: a library decorator written `-> Callable[..., Any]`, or written with no types,
    gives the name no type a call can read: another file's call of it has no `Session`
    owner from the function's own `-> Session` (never a guess)."""
    library = _installed(tmp_path / "site", "unkept", _UNKEPT)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": _A + "from unkept import logged, traced\n"
            "@logged\ndef one() -> Session:\n    return unknown()\n"
            "@traced\ndef two() -> Session:\n    return unknown()\n",
            "b.py": "from app.a import one, two\n"
            "def g():\n    one().get('u')\n"
            "def k():\n    two().get('u')\n",
        },
        locked={"unkept": "1.0"},
    )
    for caller in (_G, "app/b#k(sig_dd69782a)."):
        site = _site(workspace, caller, "get")
        assert _SESSION not in [owner for owner, _, _ in _rows(workspace, site)]
    workspace.close()


def test_a_decorated_names_type_does_not_answer_a_read_of_it(tmp_path: Path):
    """U4: `@property @override def session` holds a `property` (its field's type), and a
    read `self.session` runs the getter: the field's type answers a call of the name, not a
    read, so the parent's declared `session: Session` still answers (HA zha `hass`)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "from typing import override\n"
            "class Base:\n    session: Session\n"
            "class Flow(Base):\n"
            "    @property\n    @override\n"
            "    def session(self) -> Session:\n        return self._session\n"
            "    def go(self):\n        self.session.get('u')\n"
        },
    )
    site = _site(workspace, "app/a/Flow#go(sig_dd69782a).", "get")
    assert [owner for owner, _, _ in _rows(workspace, site)] == [_SESSION]
    workspace.close()


def test_a_project_decorator_factory_keeps_the_return(tmp_path: Path):
    """A3 (b) and A5: `singleton(key)` is written to return a decorator `(f: Callable[P, T])
    -> Callable[P, T]`; the decorated `client`'s written `-> Session` fills `T`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "from typing import Callable\n"
            "def singleton(key):\n"
            "    def deco[**P, T](f: Callable[P, T]) -> Callable[P, T]:\n"
            "        return f\n"
            "    return deco\n"
            "@singleton('k')\ndef client() -> Session:\n    return make()\n",
            "b.py": "from app.a import client\ndef g():\n    client().get('u')\n",
        },
    )
    site = _site(workspace, _G, "get")
    assert [owner for owner, _, _ in _rows(workspace, site)] == [_SESSION]
    assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    workspace.close()


def test_a_module_function_type_variable_is_filled(tmp_path: Path):
    """A5: `first[T](xs: list[T]) -> T` given a `list[Session]` gives a `Session`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "def first[T](xs: list[T]) -> T:\n    return unknown(xs)\n",
            "b.py": "from app.a import first, Session\ndef g():\n    first([Session()]).get('u')\n",
        },
    )
    site = _site(workspace, _G, "get")
    assert [owner for owner, _, _ in _rows(workspace, site)] == [_SESSION]
    assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    workspace.close()


def test_a_wrapper_a_value_model_states_keeps_its_value_model_through_a_value(tmp_path: Path):
    """A4's guard, with the shipped value models: `f = opened; f()`, `opened` a
    `@contextmanager` `def` written (wrongly) `-> Session`. The `result_calls` model makes the
    call reach `opened`'s body, but the call gives the manager, so its written return is not
    the type: no `Session` owner."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "import contextlib\n"
            "@contextlib.contextmanager\ndef opened() -> Session:\n    yield unknown()\n",
            "b.py": "from app.a import opened\ndef g():\n    f = opened\n    f().get('u')\n",
        },
        YamlCatalogSource(catalogs_dir()),
    )
    site = _site(workspace, _G, "get")
    assert _SESSION not in [owner for owner, _, _ in _rows(workspace, site)]
    workspace.close()


def test_a_function_called_through_a_value_gives_its_written_return(tmp_path: Path):
    """A4: `f = make_client; f()` runs `make_client`, whose written `-> Session` is the
    result's type where its body gives none. A `@contextmanager` function called by its
    name gives no `Session`: the name holds the decorator's result, whose call the `def`'s
    (wrongly) written `-> Session` does not describe. (The guard on a value model's wrapper is
    `test_a_wrapper_a_value_model_states_keeps_its_value_model_through_a_value`.)"""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "import contextlib\n"
            "def make_client() -> Session:\n    return unknown()\n"
            "@contextlib.contextmanager\ndef opened() -> Session:\n    yield unknown()\n",
            "b.py": "from app.a import make_client, opened\n"
            "def g():\n    f = make_client\n    f().get('u')\n"
            "def k():\n    opened().get('u')\n",
        },
    )
    site = _site(workspace, _G, "get")
    assert [owner for owner, _, _ in _rows(workspace, site)] == [_SESSION]
    assert {row["resolution"] for row in _bound(workspace, site)} == {"resolved"}
    managed = _site(workspace, "app/b#k(sig_dd69782a).", "get")
    assert _SESSION not in [owner for owner, _, _ in _rows(workspace, managed)]
    workspace.close()


# -- written types, part 3 (plan 2026-12-06 Task 10: A11, A12) -----------------------------

_HOLDER = "app/b/Holder#"
_HANDLED = (
    "class Handler:\n    def __call__(self, m):\n        return m\n"
    "class Model:\n"
    "    def __init__(self):\n        self.n = 0\n"
    "    def get(self, url):\n        return url\n"
    "class Special(Model):\n    def __init__(self):\n        self.n = 1\n"
)


def _owners(workspace, caller, name) -> list[str]:
    return sorted(str(owner) for owner, _, _ in _rows(workspace, _site(workspace, caller, name)))


def _callees_of(workspace, caller) -> set[str]:
    return {
        str(row["callee"]).replace(_PREFIX, "")
        for row in workspace.query("call_edges")
        if row["caller"] == _PREFIX + caller and row["callee"]
    }


def test_a_syntax_call_on_a_type_of_value_reads_its_class(tmp_path: Path):
    """A11: a written `type[Model]` keeps its form (`TYPE_OF[Model]`), so a call syntax makes
    on the value reads the class: `c().get(u)` and `m = self.model; m().get(u)` construct a
    `Model` or a subclass (both constructors) and bind `get` on `Model`; a union `type[Model] |
    type[Handler]` constructs each. A written plain `Handler` is an object for certain, so `h =
    self.handler; h(m)` runs `Handler.__call__`, and `for v in self.values` over a written
    `list[Model]` binds `__iter__` on `list`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED,
            "b.py": "from app.a import Handler, Model\n"
            "def f(c: type[Model], u):\n    c().get(u)\n"
            "class Holder:\n"
            "    def __init__(self, model: type[Model], c: type[Model] | type[Handler],"
            " handler: Handler, values: list[Model]):\n"
            "        self.model = model\n        self.c = c\n"
            "        self.handler = handler\n        self.values = values\n"
            "    def build(self, u):\n        m = self.model\n        m().get(u)\n"
            "    def either(self):\n        k = self.c\n        k()\n"
            "    def on(self, m):\n        h = self.handler\n        h(m)\n"
            "    def each(self, u):\n        for v in self.values:\n            v.get(u)\n",
        },
    )
    model_get = "app/a/Model#get(sig_dd69782a)."
    inits = {"app/a/Model#<init>(sig_dd69782a).", "app/a/Special#<init>(sig_dd69782a)."}
    assert {model_get} | inits <= _callees_of(workspace, _F)
    build = _HOLDER + "build(sig_dd69782a)."
    assert _owners(workspace, build, "get") == ["app/a/Model#"]
    assert {model_get} | inits <= _callees_of(workspace, build)
    assert inits <= _callees_of(workspace, _HOLDER + "either(sig_dd69782a).")
    on = _HOLDER + "on(sig_dd69782a)."
    assert _rows(workspace, _site(workspace, on, "__call__")) == [
        ("app/a/Handler#", "declared", None)
    ]
    assert _callees_of(workspace, on) == {"app/a/Handler#__call__(sig_dd69782a)."}
    each = _site(workspace, _HOLDER + "each(sig_dd69782a).", "__iter__")
    assert _rows(workspace, each) == [("builtins/list#", "declared", None)]
    workspace.close()


def test_a_class_argument_fills_a_type_variable_as_the_class(tmp_path: Path):
    """A class the file binds, passed as an argument, is the class object (`type[Model]`,
    A11): `make(cls: type[T]) -> T` given `Model` gives a `Model`, and `ident(x: T) -> T` given
    `Model` gives the class, whose call constructs it (or a subclass), never
    `Model.__call__`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "def make[T](cls: type[T]) -> T:\n    return unknown()\n"
            "def ident[T](x: T) -> T:\n    return unknown()\n"
            "def g(u):\n    make(Model).get(u)\n"
            "def k():\n    ident(Model)()\n",
        },
    )
    assert _owners(workspace, "app/a#g(sig_dd69782a).", "get") == ["app/a/Model#"]
    k = "app/a#k(sig_dd69782a)."
    assert "app/a/Model#__call__(sig_dd69782a)." not in _callees_of(workspace, k)
    assert {"app/a/Model#<init>(sig_dd69782a).", "app/a/Special#<init>(sig_dd69782a)."} <= (
        _callees_of(workspace, k)
    )
    workspace.close()


def test_a_class_of_another_file_fills_a_type_variable(tmp_path: Path):
    """The argument `Model`, a class `b.py` imports, is the class object as a class of the
    calling file is: `make(cls: type[T]) -> T` given it gives a `Model`, by place and by name."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "def make[T](cls: type[T]) -> T:\n    return unknown()\n",
            "b.py": "from app import a\nfrom app.a import Model, make\n"
            "def g(u):\n    make(Model).get(u)\n"
            "def h(u):\n    make(cls=Model).get(u)\n"
            "def k(u):\n    make(a.Model).get(u)\n",
        },
    )
    for caller in ("g", "h", "k"):
        assert _owners(workspace, f"app/b#{caller}(sig_dd69782a).", "get") == ["app/a/Model#"]
    workspace.close()


def test_a_name_of_another_file_that_is_not_only_a_class_fills_nothing(tmp_path: Path):
    """`Model = pick()` after `class Model` makes the name a variable: what it holds is not
    the class, so it fills no type variable."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "Model = pick()\n"
            "def make[T](cls: type[T]) -> T:\n    return unknown()\n",
            "b.py": "from app.a import Model, make\ndef g(u):\n    make(Model).get(u)\n",
        },
    )
    assert _owners(workspace, "app/b#g(sig_dd69782a).", "get") != ["app/a/Model#"]
    workspace.close()


def test_an_argument_fills_a_type_variable_through_the_union_member_it_fits(tmp_path: Path):
    """Django's `get_object_or_404(klass: type[T] | Manager[T] | QuerySet[T]) -> T`: the class,
    or a box of its objects (what a function or a parameter is written to be), fills `T` with
    the class; what a decorator not read makes of a function fills nothing. `type[T] | T` given the class has two
    answers, `str | T` given a text has a member with no variable that takes it, and neither
    gives a type."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "class Box[T]: pass\nclass Bag[T]: pass\n"
            "def boxed() -> Box[Model]:\n    return unknown()\n"
            "@unknown\ndef replaced() -> Box[Model]:\n    return unknown()\n"
            "def pick[T](k: type[T] | Box[T] | Bag[T]) -> T:\n    return unknown()\n"
            "def either[T](k: type[T] | T) -> T:\n    return unknown()\n"
            "def text[T](k: Model | T) -> T:\n    return unknown()\n",
            "b.py": "from app.a import Box, Model, boxed, either, pick, replaced, text\n"
            "def g(u):\n    pick(Model).get(u)\n"
            "def h(u):\n    pick(boxed()).get(u)\n"
            "def p(b: Box[Model], u):\n    pick(b).get(u)\n"
            "def r(u):\n    pick(replaced()).get(u)\n"
            "def e(u):\n    either(Model).get(u)\n"
            "def t(u):\n    text(Model()).get(u)\n",
        },
    )
    for caller in ("g", "h", "p"):
        assert _owners(workspace, f"app/b#{caller}(sig_dd69782a).", "get") == ["app/a/Model#"]
    for caller in ("e", "t", "r"):
        assert _owners(workspace, f"app/b#{caller}(sig_dd69782a).", "get") != ["app/a/Model#"]
    workspace.close()


@pytest.mark.parametrize(
    "written",
    [
        "collections.abc import Generator",
        "collections.abc import Iterator",
        "typing import Iterator",
    ],
)
def test_what_a_context_manager_function_yields_is_typed_in_its_own_and_another_file(
    tmp_path: Path, written: str
):
    """`with opened() as m: m.get(u)`: `opened` holds `contextmanager`'s written `Callable[P,
    _GeneratorContextManager[T]]`, `T` what the function's written generator yields, so its
    call is that manager and `__enter__` gives a `Model`. The overload is the one the written
    return fits (`Generator[T, None, object]` or `Iterator[T]`)."""
    with_it = "    with opened() as m:\n        m.get(u)\n"
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "from contextlib import contextmanager\n"
            f"from {written}\n"
            f"@contextmanager\ndef opened() -> {written.split()[-1]}[Model]:\n    yield unknown()\n"
            "def g(u):\n" + with_it,
            "b.py": "from app.a import opened\ndef g(u):\n" + with_it,
        },
    )
    for file in ("a", "b"):
        assert "app/a/Model#get(sig_dd69782a)." in _callees_of(
            workspace, f"app/{file}#g(sig_dd69782a)."
        )
    workspace.close()


def test_a_type_parameter_left_out_takes_its_written_default(tmp_path: Path):
    """PEP 696: `Box[Model]` of `Box(Generic[T, Q])`, `Q`'s default `Bag[T]`, is `Box[Model,
    Bag[Model]]`; `Box[Model, Handler]` keeps `Handler`; a bare `Box` fills nothing."""
    calls = (
        "def left_out(b: Box[Model], u):\n    b.all().one().get(u)\n"
        "def given(b: Box[Model, Handler], u):\n    b.all()(u)\n"
        "def bare(b: Box, u):\n    b.all().one().get(u)\n"
    )
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "from typing import Generic, TypeVar\n"
            'T = TypeVar("T")\n'
            "class Bag(Generic[T]):\n    def one(self) -> T:\n        return unknown()\n"
            'Q = TypeVar("Q", default=Bag[T])\n'
            "class Box(Generic[T, Q]):\n    def all(self) -> Q:\n        return unknown()\n"
            + calls,
            "b.py": "from app.a import Box, Handler, Model\n" + calls,
        },
    )
    for file in ("a", "b"):
        at = f"app/{file}#%s(sig_dd69782a)."
        assert _owners(workspace, at % "left_out", "get") == ["app/a/Model#"]
        assert "app/a/Handler#__call__(sig_dd69782a)." in _callees_of(workspace, at % "given")
        assert _owners(workspace, at % "bare", "get") != ["app/a/Model#"]
    workspace.close()


def test_async_iteration_gives_the_awaited_element(tmp_path: Path):
    """A12: `async for m in self.stream` over an `AsyncIterator[Model]` is `__aiter__`, then
    `__anext__ -> Awaitable[_T_co]`, which `async for` awaits: `m` is a `Model`, never an
    `Awaitable` (polar `async for order in repository.stream(...)`)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED,
            "b.py": "from collections.abc import AsyncIterator\nfrom app.a import Model\n"
            "class Holder:\n"
            "    def __init__(self):\n        self.stream: AsyncIterator[Model] = make()\n"
            "    async def each(self, u):\n"
            "        async for m in self.stream:\n            m.get(u)\n",
        },
    )
    assert _owners(workspace, _HOLDER + "each(sig_dd69782a).", "get") == ["app/a/Model#"]
    workspace.close()


def test_a_call_of_an_attribute_holding_a_class_object_constructs_it(tmp_path: Path):
    """Task 3's carried shape (U2): `self.model()` where `Holder` defines no method `model`
    is a call of the attribute's value, as Python looks it up. A `type[Model]` there is the
    class: the call constructs `Model` or `Special`, and `get` binds on `Model`; a union
    `type[Model] | type[Special]` constructs each; a `Handler` object runs its `__call__`;
    a function value runs its body. A method of the class stays a method call."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "def helper(m):\n    return m\n",
            "b.py": "from app.a import Handler, Model, Special, helper\n"
            "class Holder:\n"
            "    def __init__(self, model: type[Model], c: type[Model] | type[Special],"
            " handler: Handler):\n"
            "        self.model = model\n        self.c = c\n        self.handler = handler\n"
            "        self.cb = helper\n"
            "    def build(self, u):\n        self.model().get(u)\n"
            "    def either(self):\n        self.c()\n"
            "    def on(self, m):\n        self.handler(m)\n        self.cb(m)\n"
            "        self.run(m)\n"
            "    def run(self, m):\n        return m\n",
        },
    )
    inits = {"app/a/Model#<init>(sig_dd69782a).", "app/a/Special#<init>(sig_dd69782a)."}
    assert {"app/a/Model#get(sig_dd69782a).", *inits} <= _callees_of(
        workspace, _HOLDER + "build(sig_dd69782a)."
    )
    assert inits <= _callees_of(workspace, _HOLDER + "either(sig_dd69782a).")
    assert _callees_of(workspace, _HOLDER + "on(sig_dd69782a).") == {
        "app/a/Handler#__call__(sig_dd69782a).",
        "app/a#helper(sig_dd69782a).",
        "app/b/Holder#run(sig_dd69782a).",
    }
    workspace.close()


_HOLDING = (
    "from app.a import Model\n"
    "class Holder:\n"
    "    def __init__(self):\n"
    "        self.models: dict[str, Model] = make()\n"
    "        self.listed: list[Model] = make()\n"
    "        self.kinds: dict[str, type[Model]] = make()\n"
    "    def keyed(self, u):\n        self.models['a'].get(u)\n"
    "    def kind(self, u):\n        self.kinds['x']().get(u)\n"
    "    def first(self, u):\n        self.listed[0].get(u)\n"
    "    def each(self, u):\n        for c in self.listed:\n            c.get(u)\n"
)


def test_a_dict_value_type_is_carried(tmp_path: Path):
    """A12: the walk carries a written type's arguments, and the type header writes `dict`'s
    type parameters (U1), so `__getitem__ -> _VT` on a `dict[str, Model]` is a `Model`:
    `self.models['a'].get(u)`. A `dict[str, type[Model]]` gives the class `Model`, whose call
    constructs it (Task 3's carried shape)."""
    workspace = _resolved(tmp_path, {"a.py": _HANDLED, "b.py": _HOLDING})
    assert _owners(workspace, _HOLDER + "keyed(sig_dd69782a).", "get") == ["app/a/Model#"]
    assert _owners(workspace, _HOLDER + "kind(sig_dd69782a).", "get") == ["app/a/Model#"]
    workspace.close()


def test_values_of_one_class_with_other_type_arguments_are_that_class(tmp_path: Path):
    """`[{"x": u.any()}, {"x": m.name}]` holds dicts, and a name that is a `dict[str, str]` on one
    path and a `dict` of a type not known on the other is a dict. `[M, N]` holds two classes."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class M:\n    name: str\n"
            "def listed(m: M, u):\n    for one in [{'x': u.any()}, {'x': m.name}]:\n"
            "        one.get('x')\n"
            "def after(m: M, u):\n    d = {'x': m.name}\n    if u:\n        d['v'] = m.name\n"
            "    else:\n        d['v'] = u.any()\n    d.get('x')\n"
            "def other(m: M, u):\n    if u:\n        d = {'x': m.name}\n"
            "    else:\n        d = {m.name}\n    d.pop()\n"
            "class N:\n    pass\n"
            "def classes():\n    for one in [M, N]:\n        one()\n"
            "def paired(m: M, u):\n    for one in ({'x': 1}, {'x': m.name}):\n"
            "        one.get('x')\n"
            "def keyed(m: M, u):\n    held = {'a': {'x': 1}, 'b': {'x': m.name}}\n"
            "    held['a'].get('x')\n",
        },
    )
    for caller, name, wanted in (
        ("listed", "get", ["builtins/dict#"]),
        ("after", "get", ["builtins/dict#"]),
        ("other", "pop", [None]),
        ("classes", "<init>", [None]),
        ("paired", "get", ["builtins/dict#"]),
        ("keyed", "get", ["builtins/dict#"]),
    ):
        site = _site(workspace, f"app/a#{caller}(sig_dd69782a).", name)
        found = {(row["target"] or "#").split("#")[0] + "#" for row in _edges(workspace, site)}
        assert found == {one or "#" for one in wanted}, caller
    workspace.close()


def test_a_type_file_body_never_runs(tmp_path: Path):
    """A function of a type file (`.pyi`, typeshed's `dict`) has a body that never runs:
    where a module class extends `dict`, so `dict`'s functions are read, `__getitem__`'s `...`
    returns no `None`, and `CONVERTERS[k]` on a `dict[str, type[Model]]` is still the class
    `Model` (HA `_get_unit_converter`)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED,
            "b.py": "from app.a import Model\n"
            "class Cache(dict):\n    pass\n"
            "CONVERTERS: dict[str, type[Model]] = make()\n"
            "def g(k, u):\n    CONVERTERS[k]().get(u)\n",
        },
    )
    assert _owners(workspace, _G, "get") == ["app/a/Model#"]
    workspace.close()


_PRICES = {
    "models.py": "class ProductPrice:\n    price_currency: str\n"
    "class TieredPrice:\n    pass\n"
    "class ProductPriceSeatUnit(TieredPrice, ProductPrice):\n"
    "    def get_maximum_seats(self) -> int | None:\n        return None\n",
    "guard.py": "from typing import TypeIs\n"
    "from app.models import ProductPrice, ProductPriceSeatUnit\n"
    "type SeatPrice = ProductPriceSeatUnit\n"
    "def is_seat_price(price: ProductPrice) -> TypeIs[SeatPrice]:\n"
    "    return isinstance(price, ProductPriceSeatUnit)\n",
    "price_set.py": "from collections.abc import Sequence\nfrom typing import Self\n"
    "from app.guard import SeatPrice, is_seat_price\n"
    "from app.models import ProductPrice\n"
    "class PriceSet:\n"
    "    def __init__(self, currency: str, prices: Sequence[ProductPrice]) -> None:\n"
    "        self.currency = currency\n        self.prices = prices\n"
    "    @classmethod\n"
    "    def from_prices(cls, prices: Sequence[ProductPrice], *currencies: str) -> Self:\n"
    "        for currency in currencies:\n"
    "            currency_prices = [p for p in prices if p.price_currency == currency]\n"
    "            if currency_prices:\n"
    "                return cls(currency=currency, prices=currency_prices)\n"
    "        raise ValueError(currencies)\n"
    "    def get_seat_price(self) -> SeatPrice | None:\n"
    "        for price in self.prices:\n"
    "            if is_seat_price(price):\n                return price\n"
    "        return None\n",
    "filters.py": "from collections.abc import Sequence\n"
    "class MultipleQueryFilter[Q](Sequence[Q]):\n    pass\n",
    "service.py": "from collections.abc import Sequence\n"
    "from app.models import ProductPrice\nfrom app.price_set import PriceSet\n"
    "def link(prices: Sequence[ProductPrice]):\n"
    "    seat_price = PriceSet('usd', prices).get_seat_price()\n"
    "    if seat_price is not None:\n        seat_price.get_maximum_seats()\n",
}


def test_a_narrower_written_return_wins_over_a_declared_element(tmp_path: Path):
    """polar's `get_seat_price`, reduced: `for price in self.prices` over a written
    `Sequence[ProductPrice]` gives a `ProductPrice` (A12), and the function is written `->
    SeatPrice | None` (`type SeatPrice = ProductPriceSeatUnit`, chosen by a `TypeIs` test the
    walk does not read). A module class extends `Sequence` (polar's `MultipleQueryFilter`).
    Both written types hold, so the narrower `ProductPriceSeatUnit` is the result, and
    `get_maximum_seats` binds no `ProductPrice` (fix round 2). A guard: this reduction binds
    `ProductPriceSeatUnit` before the fix too; on polar itself the walk gave `ProductPrice`."""
    workspace = _resolved(tmp_path, _PRICES)
    link = "app/service#link(sig_dd69782a)."
    assert set(_owners(workspace, link, "get_maximum_seats")) == {
        "None",
        "app/models/ProductPriceSeatUnit#",
    }
    workspace.close()


def test_a_keyword_argument_whose_fit_is_not_decided_chooses_no_overload(tmp_path: Path):
    """`Path.open` is written as overloads chosen by `mode`; `open(mode='rb')` binds `'rb'` to
    each overload's `mode`, but whether it fits `OpenTextMode` (a `Literal` alias) is not
    decided by the walk's fit rule: no overload is chosen, and `read` on it gets no owner (it
    is a `BufferedReader` at run time, never the first overload's `TextIOWrapper`). `open()`
    binds the first overload, every parameter left to its default, and keeps it (review 2;
    fix round 4: the header now names the parameters)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED,
            "b.py": "from pathlib import Path\n"
            "class Holder:\n"
            "    def __init__(self):\n        self.p: Path = make()\n"
            "    def binary(self):\n        self.p.open(mode='rb').read()\n"
            "    def text(self):\n        self.p.open().read()\n",
        },
    )
    assert "_io/TextIOWrapper#" not in _owners(workspace, _HOLDER + "binary(sig_dd69782a).", "read")
    assert _owners(workspace, _HOLDER + "text(sig_dd69782a).", "read") == ["_io/TextIOWrapper#"]
    workspace.close()


_PICKERS = {
    "picklib/__init__.pyi": "from typing import TypeVar, overload\nT = TypeVar('T')\n"
    "class A:\n    def a(self): ...\n"
    "class B:\n    def b(self): ...\n"
    "class Config:\n"
    "    @overload\n"
    "    def __call__(self, key: str, *, default: None) -> str | None: ...\n"
    "    @overload\n"
    "    def __call__(self, key: str, cast: type[A], default: A = ...) -> A: ...\n"
    "    @overload\n"
    "    def __call__(self, key: str, cast: type[str] = ..., default: str = ...) -> str: ...\n"
    "    @overload\n"
    "    def __call__(self, key: str, cast: type[str] = ..., default: T = ...) -> T | str: ...\n"
    "class Picker:\n"
    "    @overload\n    def pick(self, x: int) -> A: ...\n"
    "    @overload\n    def pick(self, x: str, y: int) -> B: ...\n"
    "    @overload\n    def take(self, x: int) -> A: ...\n"
    "    @overload\n    def take(self) -> B: ...\n",
    "picklib/py.typed": "",
}


def _picked(tmp_path: Path, body: str):
    library = _installed(tmp_path / "site", "picklib", _PICKERS)
    return _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from picklib import Config, Picker\n"
            "class Holder:\n"
            "    def __init__(self):\n"
            "        self.config: Config = make()\n        self.p: Picker = make()\n"
            f"    def go(self, a):\n        {body}\n"
        },
        locked={"picklib": "1.0"},
    )


def test_a_keyword_argument_binds_to_the_parameter_it_names(tmp_path: Path):
    """starlette's `config("KEY", default=None)`: the keyword binds to the `default`
    parameter of each overload (the header writes each parameter's name and kind, U1), so the
    first overload, `default: None`, fits (`None` fits a type that holds `None`, as the
    scanner's rule reads a written `None`) and `.split()` runs on its `str`; the last,
    `default: T`, fits too but comes later (dispatch `config(..., default=None).split`, fix
    round 4)."""
    workspace = _picked(tmp_path, 'self.config("KEY", default=None).split(",")')
    assert _owners(workspace, "app/a/Holder#go(sig_dd69782a).", "split") == ["builtins/str#"]
    workspace.close()


def test_an_unpacked_argument_leaves_every_overload(tmp_path: Path):
    """`pick(*a, 0)`: how many arguments `*a` gives is not known, so the `0` is no argument
    of parameter 0 and no overload is chosen by it; the overloads return `A` and `B`, so the
    result has no one type (never the first overload's `A`; review 3)."""
    workspace = _picked(tmp_path, "self.p.pick(*a, 0).b()")
    assert "picklib/A#" not in _owners(workspace, "app/a/Holder#go(sig_dd69782a).", "b")
    workspace.close()


def test_a_call_with_no_arguments_takes_no_overload_with_a_required_parameter(tmp_path: Path):
    """`take()`: the first overload requires `x`, which the call leaves out, so it is no
    match (`bind_arguments`); the second, `take(self) -> B`, is (review 2, out of scope)."""
    workspace = _picked(tmp_path, "self.p.take().b()")
    assert _owners(workspace, "app/a/Holder#go(sig_dd69782a).", "b") == ["picklib/B#"]
    workspace.close()


def test_overloads_that_return_one_class_answer_with_keywords(tmp_path: Path):
    """`datetime.now(tz=tz)`: `tz` binds to both overloads (`tz: None`, `tz: _TzInfo`) and its
    type is not read, so both stay; they return a `datetime` with other type arguments, one
    class either way, and the class decides dispatch: `now(...).date()` binds `datetime`
    (mealie `get_today`; Option A, fix round 5)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "from datetime import UTC, datetime\n"
            "def today(tz=UTC):\n    return datetime.now(tz=tz).date()\n",
        },
    )
    assert _owners(workspace, "app/a#today(sig_dd69782a).", "date") == ["datetime/datetime#"]
    workspace.close()


def test_a_written_return_fills_what_the_body_leaves_open(tmp_path: Path):
    """`Repo[M].get_all() -> list[M]` returns `self.box.all()`, a `list[T]` whose `T`
    nothing fills (`self.box` is a bare `Box`): the body names the class the written return
    names and leaves its argument open, so the written `list[M]`, on a `ModelRepo` a
    `list[Model]`, is the result (polar `repository.get_all` over
    `Result.scalars().all()`, fix round 3)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _HANDLED + "class Box[T]:\n    def all(self) -> list[T]:\n"
            "        return unknown()\n"
            "class Repo[M]:\n"
            "    def __init__(self):\n        self.box: Box = make()\n"
            "    def get_all(self) -> list[M]:\n        return self.box.all()\n"
            "class ModelRepo(Repo[Model]):\n    pass\n",
            "b.py": "from app.a import ModelRepo\n"
            "class Holder:\n"
            "    def __init__(self):\n        self.repo: ModelRepo = make()\n"
            "    def each(self, u):\n"
            "        for m in self.repo.get_all():\n            m.get(u)\n",
        },
    )
    assert _owners(workspace, _HOLDER + "each(sig_dd69782a).", "get") == ["app/a/Model#"]
    workspace.close()


def test_overloads_returning_self_or_their_class_answer_with_keywords(tmp_path: Path):
    """`stamp.replace(tzinfo=None)` on a `datetime` binds to the overloads that write
    `tzinfo: _TzInfo` and `tzinfo: None` (`None` against `tzinfo` is not decided); both return
    a `datetime` of other type arguments, so `.strftime` binds `datetime` (radio
    `_parse_filename_timestamp`; Option A, fix round 5)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "from datetime import datetime\n"
            "class Holder:\n"
            "    def __init__(self):\n        self.stamp: datetime = make()\n"
            "    def go(self):\n        return self.stamp.replace(tzinfo=None).strftime('%Y')\n",
        },
    )
    assert _owners(workspace, "app/a/Holder#go(sig_dd69782a).", "strftime") == [
        "datetime/datetime#"
    ]
    workspace.close()


_SOCKETS = {
    "wslib/__init__.pyi": "from typing import Any, Coroutine, Generator, Generic, Literal, "
    "TypeVar, overload\n"
    "_T = TypeVar('_T')\n_D = TypeVar('_D')\n"
    "class Response(Generic[_D]):\n    def send_json(self, data: Any) -> None: ...\n"
    "class Manager(Coroutine[Any, Any, _T], Generic[_T]):\n"
    "    def __await__(self) -> Generator[Any, None, _T]: ...\n"
    "    async def __aenter__(self) -> _T: ...\n"
    "class Session:\n"
    "    @overload\n"
    "    def ws_connect(self, url: str, *, decode_text: Literal[True] = ..., **kwargs: Any)"
    " -> Manager[Response[Literal[True]]]: ...\n"
    "    @overload\n"
    "    def ws_connect(self, url: str, *, decode_text: Literal[False], **kwargs: Any)"
    " -> Manager[Response[Literal[False]]]: ...\n"
    "    @overload\n"
    "    def ws_connect(self, url: str, *, decode_text: bool = ..., **kwargs: Any)"
    " -> Manager[Response[bool]]: ...\n",
    "wslib/py.typed": "",
}


def test_an_awaited_awaitable_class_from_overloads_is_no_owner(tmp_path: Path):
    """aiohttp's `ws_connect` overloads all return `_BaseRequestContextManager[...]`, a
    `Coroutine` with its own `__await__`: `websocket = await session.ws_connect(url,
    timeout=...)` is the awaited response, never the manager. The facts do not say the call
    is awaited, so the one class the overloads agree on is no answer where it is awaitable
    (HA voice_support; the wrong owner that reverted round 3's try, fix round 5)."""
    library = _installed(tmp_path / "site", "wslib", _SOCKETS)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from wslib import Session\n"
            "class Client:\n"
            "    def __init__(self):\n        self.session: Session = make()\n"
            "    async def run(self, url):\n"
            "        websocket = await self.session.ws_connect(url, timeout=5)\n"
            "        websocket.send_json({})\n"
        },
        locked={"wslib": "1.0"},
    )
    assert "wslib/Manager#" not in _owners(
        workspace, "app/a/Client#run(sig_dd69782a).", "send_json"
    )
    workspace.close()


def test_a_returned_tuple_is_no_value_of_its_elements(tmp_path: Path):
    """`return k, attempt` returns a tuple: `s = one(k); s.index(k)` runs `tuple.index`,
    never the `index` of the element `attempt`'s class `A` (weblate `get_oidc_attempt`,
    `selected[0]`; fix round 5)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class A:\n    def index(self, k):\n        return k\n"
            "def make_a() -> A:\n    return unknown()\n"
            "def one(k) -> tuple[str, A] | None:\n"
            "    attempt = make_a()\n"
            "    if attempt is None:\n        return None\n"
            "    return k, attempt\n"
            "def use(k):\n    s = one(k)\n    return s.index(k)\n",
        },
    )
    assert "app/a/A#" not in _owners(workspace, "app/a#use(sig_dd69782a).", "index")
    workspace.close()


def test_a_declared_field_fills_the_element_type_its_written_list_leaves_open(tmp_path: Path):
    """`XS: list[A] = [A(), B()]` and `YS: list[dict[str, object]] = [{...}]` in another
    file: iterating them binds `__iter__` on the `list`, and the element type its elements do
    not give one class for (`A` and `B`; a dict display) is the declaration's, as a written
    return fills the arguments its body leaves open: `s.index(k)` binds `A`, `d.get(k)` binds
    `dict` (polar `seeds_load` over `BENEFITS`; fix round 5)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class A:\n    def index(self, k):\n        return k\n"
            "class B(A):\n    def index(self, k):\n        return k\n",
            "b.py": "from app.a import A, B\nXS: list[A] = [A(), B()]\n"
            "YS: list[dict[str, object]] = [{'d': 1}]\n",
            "c.py": "from app.b import XS, YS\n"
            "def use(k):\n    for s in XS:\n        s.index(k)\n"
            "def other(k):\n    for d in YS:\n        d.get(k)\n",
        },
    )
    assert _owners(workspace, "app/c#use(sig_dd69782a).", "__iter__") == ["builtins/list#"]
    assert _owners(workspace, "app/c#use(sig_dd69782a).", "index") == ["app/a/A#"]
    assert _owners(workspace, "app/c#other(sig_dd69782a).", "get") == ["builtins/dict#"]
    workspace.close()


def test_a_subclass_field_declaration_is_no_type_of_the_base_class_objects(tmp_path: Path):
    """`GoveeEntity` redeclares `processor: GoveeProc`; a `Plain` entity is given a `Proc`.
    In `Entity.added`, `self.processor.listen()` on the `Plain` path stays `Proc`: the
    declarations of the namespace fill only type arguments a value leaves open, never a
    narrower class (HA `PassiveBluetoothProcessorEntity.processor`, fix round 5)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class Proc:\n    def listen(self):\n        return 1\n"
            "class GoveeProc(Proc):\n    def listen(self):\n        return 2\n"
            "class Entity:\n"
            "    def __init__(self, processor: Proc):\n        self.processor = processor\n"
            "    def added(self):\n        self.processor.listen()\n"
            "class GoveeEntity(Entity):\n    processor: GoveeProc\n"
            "class Plain(Entity):\n    pass\n"
            "def make():\n    Plain(Proc()).added()\n",
        },
    )
    assert "app/a/Proc#" in _owners(workspace, "app/a/Entity#added(sig_dd69782a).", "listen")
    workspace.close()


_ROWS = {
    "rowlib/_typing.pyi": "from typing import TypeVar\n_R = TypeVar('_R')\n",
    "rowlib/__init__.pyi": "from typing import Generic, Sequence\nfrom rowlib._typing import _R\n"
    "class Rows(Generic[_R]):\n    def all(self) -> Sequence[_R]: ...\n"
    "class Session:\n    def rows(self) -> Rows: ...\n",
    "rowlib/py.typed": "",
}


def test_a_written_return_fills_a_type_variable_another_module_defines(tmp_path: Path):
    """`Rows(Generic[_R])` with `_R` imported from `rowlib._typing`: its header writes the
    variable as `rowlib/_typing/_R#`, which names no class. `self.session.rows().all()` is a
    `Sequence[_R]` with `_R` open, so `get_all`'s written `Sequence[M]` fills it, and on a
    `SeatRepo` each element is a `Seat` (polar `RepositoryBase.get_all` over
    `result.scalars().unique().all()`, whose `_R` sqlalchemy imports; fix round 5)."""
    library = _installed(tmp_path / "site", "rowlib", _ROWS)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from typing import Sequence\nfrom rowlib import Session\n"
            "class Seat:\n    def is_revoked(self):\n        return False\n"
            "class Repo[M]:\n"
            "    def __init__(self):\n        self.session: Session = make()\n"
            "    def get_all(self) -> Sequence[M]:\n        return self.session.rows().all()\n"
            "class SeatRepo(Repo[Seat]):\n    pass\n"
            "class Holder:\n"
            "    def __init__(self):\n        self.repo: SeatRepo = make()\n"
            "    def use(self):\n"
            "        for seat in self.repo.get_all():\n            seat.is_revoked()\n"
        },
        locked={"rowlib": "1.0"},
    )
    assert _owners(workspace, "app/a/Holder#use(sig_dd69782a).", "is_revoked") == ["app/a/Seat#"]
    workspace.close()


def test_a_list_index_takes_the_overload_its_argument_chooses(tmp_path: Path):
    """A12: `list.__getitem__` is two overloads (`SupportsIndex -> _T`, `slice -> list[_T]`);
    the literal `0` is no `slice`, so the first is chosen (the scanner's overload choice), and
    `self.listed[0]` on a `list[Model]` is a `Model`."""
    workspace = _resolved(tmp_path, {"a.py": _HANDLED, "b.py": _HOLDING})
    assert _owners(workspace, _HOLDER + "first(sig_dd69782a).", "get") == ["app/a/Model#"]
    workspace.close()


def test_iterating_a_list_gives_its_element_type(tmp_path: Path):
    """A12: `for c in self.listed` is `__iter__ -> Iterator[_T]`, then `__next__ -> _T_co` on
    that `Iterator[Model]` (`Iterator` has a header: a header method's return names it):
    `c` is a `Model`."""
    workspace = _resolved(tmp_path, {"a.py": _HANDLED, "b.py": _HOLDING})
    assert _owners(workspace, _HOLDER + "each(sig_dd69782a).", "get") == ["app/a/Model#"]
    workspace.close()


# -- `await` (U8, ruled by the user 2026-12-08) ---------------------------------------------

# A library's written awaitable: `get` returns a context manager whose `__await__` gives a
# `Resp` (the shape of aiohttp's `_RequestContextManager`); `fetch` is an `async def`.
_AWAITING = {
    "awlib/__init__.py": "from typing import Any, Generator\n"
    "class Resp:\n    def json(self) -> dict: ...\n"
    "class Ctx:\n"
    "    def __await__(self) -> Generator[Any, None, Resp]: ...\n"
    "    def close(self) -> None: ...\n"
    "class Client:\n"
    "    def get(self, url: str) -> Ctx: ...\n"
    "    async def fetch(self, url: str) -> Resp: ...\n",
    "awlib/py.typed": "",
}


def _owner_at(workspace, caller: str, name: str) -> list[str]:
    """The owner the call's facts write, else the owners its receiver binds."""
    site = _site(workspace, caller, name)
    (row,) = [r for r in workspace.query("call_sites") if (r["caller"], r["ordinal"]) == site]
    if row["owner"] is not None:
        return [str(row["owner"])]
    return sorted(str(owner) for owner, _, _ in _rows(workspace, site))


def test_an_awaited_call_is_what_its_written_await_gives(tmp_path: Path):
    """U8: `await c.get(u)` is what `Ctx.__await__` writes its generator to return (`Resp`),
    never the awaitable `Ctx`; `c.get(u)` not awaited stays a `Ctx`; an `async def`'s call,
    awaited, is its written return; `await loop.run_in_executor(None, make)` is never the
    `Future` (typeshed's `Callable[[Unpack[_Ts]], _T]` is not solved, so its `_T` is open and
    the awaited value has no type); `asyncio.create_task(...)` not awaited stays a `Task`.
    The role of Kotlin `deferred.await()` / Java `future.get()`."""
    library = _installed(tmp_path / "site", "awlib", _AWAITING)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": _A + "import asyncio\nfrom awlib import Client\n"
            "def make() -> Session:\n    return Session()\n"
            "async def job() -> Session:\n    return Session()\n"
            "async def named(c: Client):\n    r = await c.get('u')\n    r.json()\n"
            "async def direct(c: Client):\n    (await c.get('u')).json()\n"
            "async def kept(c: Client):\n    x = c.get('u')\n    x.close()\n"
            "async def fetched(c: Client):\n    (await c.fetch('u')).json()\n"
            "async def ran():\n"
            "    loop = asyncio.get_running_loop()\n"
            "    (await loop.run_in_executor(None, make)).get('u')\n"
            "async def tasked():\n    t = asyncio.create_task(job())\n    t.cancel()\n"
        },
        locked={"awlib": "1.0"},
    )
    resp = "awlib/Resp#"
    assert _owner_at(workspace, "app/a#named(sig_dd69782a).", "json") == [resp]
    assert _owner_at(workspace, "app/a#direct(sig_dd69782a).", "json") == [resp]
    assert _owner_at(workspace, "app/a#kept(sig_dd69782a).", "close") == ["awlib/Ctx#"]
    assert _owner_at(workspace, "app/a#fetched(sig_dd69782a).", "json") == [resp]
    assert "_asyncio/Future#" not in _owner_at(workspace, "app/a#ran(sig_dd69782a).", "get")
    assert _owner_at(workspace, "app/a#tasked(sig_dd69782a).", "cancel") == ["_asyncio/Task#"]
    workspace.close()


def test_an_awaited_project_method_returning_a_future_is_never_the_future(tmp_path: Path):
    """U8, the HA `await hass.async_add_executor_job(f)` shape: `run_job` is written
    `-> asyncio.Future[T]`, its `T` filled by the same file's `make`'s `-> Session` (A5);
    awaited, the call is
    what `Future.__await__` gives, a `Session`, never the `Future`. An awaitable whose awaited
    type nothing fills gives no owner. An awaited `async def` stays its written return."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "import asyncio\nfrom typing import Callable\n"
            "async def job() -> Session:\n    return Session()\n"
            "class Hub:\n"
            "    def run_job[T](self, target: Callable[..., T]) -> asyncio.Future[T]:\n"
            "        return asyncio.get_running_loop().run_in_executor(None, target)\n",
            "b.py": "from app.a import Hub, Session, job\n"
            "def make() -> Session:\n    return Session()\n"
            "async def g(h: Hub):\n    (await h.run_job(make)).get('u')\n"
            "async def k(h: Hub, f):\n    (await h.run_job(f)).get('u')\n"
            "async def m():\n    (await job()).get('u')\n",
        },
    )
    assert _owner_at(workspace, _G, "get") == [_SESSION]
    assert "_asyncio/Future#" not in _owner_at(workspace, "app/b#k(sig_dd69782a).", "get")
    assert _owner_at(workspace, "app/b#m(sig_dd69782a).", "get") == [_SESSION]
    workspace.close()


def test_an_awaited_async_function_call_is_its_written_return(tmp_path: Path):
    """U9: an `async def`'s call is read as its written return (the facts' reading of
    `async def`; its symbol is `modifiers.async`), so awaiting it is that return, never read
    through `__await__` again: `t = await start()` with `async def start() ->
    asyncio.Task[Session]` is a `Task`, in another file and in the same file. A library's
    `async def` returning an awaitable is read so too. An awaited call of a plain `def` written
    `-> Awaitable[Session]` is still a `Session`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "import asyncio\nfrom typing import Awaitable\n"
            "async def job() -> Session:\n    return Session()\n"
            "async def start() -> asyncio.Task[Session]:\n"
            "    return asyncio.create_task(job())\n"
            "def later() -> Awaitable[Session]:\n    return job()\n"
            "async def here():\n    t = await start()\n    t.cancel()\n",
            "b.py": "from app.a import start, later\n"
            "async def g():\n    t = await start()\n    t.cancel()\n"
            "async def k():\n    (await later()).get('u')\n",
        },
    )
    task = "_asyncio/Task#"
    assert _owner_at(workspace, _G, "cancel") == [task]
    assert _owner_at(workspace, "app/a#here(sig_dd69782a).", "cancel") == [task]
    assert _owner_at(workspace, "app/b#k(sig_dd69782a).", "get") == [_SESSION]
    workspace.close()


_AWAITED_LIBRARY = {
    "starts/__init__.py": "import asyncio\n"
    "class Session:\n    def get(self, u: str) -> str: ...\n"
    "async def start() -> asyncio.Task[Session]: ...\n",
    "starts/py.typed": "",
}


def test_an_awaited_library_async_function_is_its_written_return(tmp_path: Path):
    """U9, the scanner's own typing: a library `async def start() -> asyncio.Task[Session]`
    awaited is a `Task` (the scanner reads the library's `async def`)."""
    library = _installed(tmp_path / "site", "starts", _AWAITED_LIBRARY)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from starts import start\nasync def g():\n    t = await start()\n    t.cancel()\n"
        },
        locked={"starts": "1.0"},
    )
    assert _owner_at(workspace, "app/a#g(sig_dd69782a).", "cancel") == ["_asyncio/Task#"]
    workspace.close()


def test_a_name_read_through_await_is_what_awaiting_it_gives(tmp_path: Path):
    """`await <name>` (ruled 2026-12-08, inside U8): the name's value read through `await` is
    what awaiting it gives, by the same reading as an awaited call. `r = await command` with
    `command: Awaitable[Session]` is a `Session`, never the `Awaitable` (HA tessie
    `handle_command`); the name itself stays the awaitable (`t.cancel()` on a `Task`); a name
    holding an `async def`'s call is its written return once awaited (U9)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "import asyncio\nfrom typing import Awaitable\n"
            "async def job() -> Session:\n    return Session()\n"
            "async def h(command: Awaitable[Session]):\n"
            "    r = await command\n    r.get('u')\n"
            "async def k():\n"
            "    t = asyncio.create_task(job())\n    t.cancel()\n"
            "    r = await t\n    r.get('u')\n"
            "async def m():\n    c = job()\n    r = await c\n    r.get('u')\n"
        },
    )
    assert _owner_at(workspace, "app/a#h(sig_dd69782a).", "get") == [_SESSION]
    assert _owner_at(workspace, "app/a#k(sig_dd69782a).", "cancel") == ["_asyncio/Task#"]
    assert "_asyncio/Task#" not in _owner_at(workspace, "app/a#k(sig_dd69782a).", "get")
    assert _owner_at(workspace, "app/a#m(sig_dd69782a).", "get") == [_SESSION]
    workspace.close()


def test_overloads_keep_the_type_arguments_they_agree_on(tmp_path: Path):
    """Option A per position (ruled 2026-12-08): the overloads of `ws_connect` return
    `Manager[Response[Literal[True]]]`, `Manager[Response[Literal[False]]]` and
    `Manager[Response[bool]]`; they agree on `Manager[Response[...]]`, so the one class is
    `Manager[Response]` (the last argument left open), and `await` reads `Manager.__await__`:
    `websocket` is a `Response` (aiohttp `_BaseRequestContextManager`, HA voice_support)."""
    library = _installed(tmp_path / "site", "wslib", _SOCKETS)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from wslib import Session\n"
            "class Client:\n"
            "    def __init__(self):\n        self.session: Session = make()\n"
            "    async def run(self, url):\n"
            "        websocket = await self.session.ws_connect(url, timeout=5)\n"
            "        websocket.send_json({})\n"
        },
        locked={"wslib": "1.0"},
    )
    assert _owners(workspace, "app/a/Client#run(sig_dd69782a).", "send_json") == ["wslib/Response#"]
    workspace.close()


_UNREAD_STEP = {
    "unread/__init__.py": "from missingdist import Base\n"
    "class Item(Base):\n    def go(self) -> int: ...\n"
    "class Stream:\n"
    "    def __aiter__(self) -> 'Stream': ...\n"
    "    def __anext__(self) -> Item: ...\n",
    "unread/py.typed": "",
}


def test_an_async_for_element_whose_order_is_not_read_has_no_scanner_type(tmp_path: Path):
    """`async for` awaits what `__anext__` returns: a class whose lookup order is not read
    (`Item`'s base is in no installed distribution) may define `__await__`, so the scanner
    writes no owner from it, as before U8 (review 1, minor 6)."""
    library = _installed(tmp_path / "site", "unread", _UNREAD_STEP)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from unread import Stream\nasync def g(s: Stream):\n    async for v in s:\n"
            "        v.go()\n"
        },
        locked={"unread": "1.0"},
    )
    site = _site(workspace, "app/a#g(sig_dd69782a).", "go")
    (row,) = [r for r in workspace.query("call_sites") if (r["caller"], r["ordinal"]) == site]
    assert row["owner"] is None
    workspace.close()


# -- attributes and constructors a library's types give (plan 2026-12-23) -------------------

_META = {
    "metalib/__init__.py": "from typing import Any, Generic, Literal, TypeVar\n"
    "T = TypeVar('T')\n"
    "S = TypeVar('S', bound='Base')\n"
    "class Box(Generic[T]):\n"
    "    def get(self) -> T: ...\n"
    "class Meta(type):\n"
    "    @property\n"
    "    def best(cls: type[S]) -> Box[S]: ...\n"
    "    def __getattr__(cls: type[S], name: Literal['objects']) -> Box[S]: ...\n"
    "class Base(metaclass=Meta):\n"
    "    def run(self): ...\n"
    "def pick(kind: type[T], key: int) -> T: ...\n",
    "metalib/py.typed": "",
}
_GO_OF_C = _PREFIX + "app/a/C#go(sig_dd69782a)."


def _callees(workspace, site):
    return sorted(str(row["callee"]) for row in _edges(workspace, site) if row["callee"])


_MODEL = "from metalib import Base\nclass C(Base):\n    def go(self):\n        return 1\n"


@pytest.mark.parametrize(
    "read",
    [
        "from app.a import C\ndef f():\n    C.objects.get().go()\n",
        "from app.a import C\ndef f():\n    C.best.get().go()\n",
        "from app import a\ndef f():\n    a.C.objects.get().go()\n",
        "from app.a import C\ndef f():\n    held = C.objects\n    held.get().go()\n",
        "from app.a import C\ndef f():\n    from app.a import C as D\n    D.objects.get().go()\n",
        "from app.a import C\nfrom metalib import pick\ndef f():\n    pick(C, 1).go()\n",
    ],
    ids=[
        "__getattr__",
        "a property",
        "through its module",
        "a local name",
        "an import here",
        "a class handed to a library function",
    ],
)
def test_an_attribute_the_metaclass_gives_is_typed_for_the_class_read(tmp_path: Path, read: str):
    """`C.objects`, which no class of `C`'s lookup order writes, is the metaclass's: its
    `__getattr__` states `Box[S]` for the class `type[S]` it is read on, so `C.objects.get()` is
    a `C` (the data model's order: the class's own attributes, then the metaclass's)."""
    library = _installed(tmp_path / "site", "metalib", _META)
    workspace = _resolved_with(tmp_path, (library,), {"a.py": _MODEL, "b.py": read})
    assert _callees(workspace, _site(workspace, _F, "go")) == [_GO_OF_C]
    workspace.close()


def test_a_class_method_reads_the_metaclass_through_cls(tmp_path: Path):
    library = _installed(tmp_path / "site", "metalib", _META)
    source = _MODEL + "    @classmethod\n    def f(cls):\n        cls.objects.get().go()\n"
    workspace = _resolved_with(tmp_path, (library,), {"a.py": source})
    site = _site(workspace, "app/a/C#f(sig_dd69782a).", "go")
    assert _callees(workspace, site) == [_GO_OF_C]
    workspace.close()


@pytest.mark.parametrize(
    ("body", "read"),
    [("", "C.other"), ("    objects = make()\n", "C.objects")],
    ids=["a name it does not take", "a name the class writes"],
)
def test_the_metaclass_answers_for_no_other_attribute(tmp_path: Path, body: str, read: str):
    """`C.other` is no `Literal['objects']`, and a class that writes its own `objects` is not
    asked of its metaclass: neither is typed by it."""
    library = _installed(tmp_path / "site", "metalib", _META)
    model = "from metalib import Base\nfrom app.c import make\nclass C(Base):\n" + body
    model += "    def go(self):\n        return 1\n"
    source = f"from app.a import C\ndef f():\n    {read}.get().go()\n"
    workspace = _resolved_with(
        tmp_path, (library,), {"a.py": model, "b.py": source, "c.py": "def make(): ...\n"}
    )
    assert _callees(workspace, _site(workspace, _F, "go")) == []
    workspace.close()


_LINKS = {
    "linklib/__init__.py": "from typing import Any, Generic, Literal, Self, TypeVar, overload\n"
    "S = TypeVar('S', default=Any)\n"
    "G = TypeVar('G', default=S)\n"
    "M = TypeVar('M', bound='Base')\n"
    "class Base: ...\n"
    "class Mark: ...\n"
    "class Info(Generic[S]):\n    def field(self) -> S: ...\n"
    "class Link(Generic[S, G]):\n"
    "    @overload\n"
    "    def __init__(self: 'Link[M, M]', to: type[M], null: Literal[False] = False): ...\n"
    "    @overload\n"
    "    def __init__(self: 'Link[M | None, M | None]', to: type[M], null: Literal[True]): ...\n"
    "    @overload\n"
    "    def __init__(self, to: type[Base] | str, null: bool = False): ...\n"
    "    @overload\n"
    "    def __get__(self, instance: None, owner: Any) -> Info[Self]: ...\n"
    "    @overload\n"
    "    def __get__(self, instance: Base, owner: Any) -> G: ...\n"
    "    @overload\n"
    "    def __get__(self, instance: Mark, owner: Any) -> Info[S]: ...\n"
    "    @overload\n"
    "    def __get__(self, instance: Any, owner: Any) -> Self: ...\n"
    "    def __set__(self, instance: Any, value: S) -> None: ...\n"
    "class Once(Generic[S]):\n"
    "    def __init__(self: 'Once[M]', to: type[M]) -> None: ...\n"
    "    def __get__(self, instance: Any, owner: Any) -> S: ...\n",
    "linklib/py.typed": "",
}
_LINKED = (
    "from linklib import Base, Link, Once\nfrom app.a import C\n"
    "class Order(Base):\n"
    "    once = Once(C)\n"
    "    def __init__(self, given):\n        self.once = given\n"
    "    owner = Link(C)\n"
    "    maybe = Link(C, null=True)\n"
    "    text = Link('C')\n"
)
_READS = (
    "def on_object(o: Order):\n    o.owner.go()\n"
    "def nullable(o: Order):\n    o.maybe.go()\n"
    "def by_text(o: Order):\n    o.text.go()\n"
    "def on_class():\n    Order.owner.go()\n"
    "def replaced(o: Order):\n    o.once.go()\n"
)


def test_a_class_attribute_its_constructor_types_reads_as_its_descriptor_states(tmp_path: Path):
    """`owner = Link(C)`: the constructor states `Link[C, C]` for it (`self: Link[M, M], to:
    type[M]`), and `Link.__get__` a `C` for a read on an object of a `Base`, and an `Info` for a
    read on the class. `Link('C')` states nothing: no owner."""
    library = _installed(tmp_path / "site", "linklib", _LINKS)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from linklib import Base\nclass C(Base):\n    def go(self):\n        return 1\n",
            "b.py": _LINKED
            + "    def on_self(self):\n        self.owner.go()\n"
            + _READS
            + "class Both(Mark, Base):\n    owner = Link(C)\n"
            "    def on_self(self):\n        self.owner.go()\n"
            "class Written(Base):\n    owner = Link(C)\n"
            "    def give(self, other):\n        self.owner = other\n"
            "    def on_self(self):\n        self.owner.go()\n",
            "c.py": "from app.b import Order\n" + _READS,
        },
    )
    for file in ("b", "c"):
        for caller, wanted in (
            ("on_object", [_GO_OF_C]),
            ("nullable", [_GO_OF_C]),
            ("by_text", []),
            ("on_class", []),
            # `Once` has no `__set__`: what `__init__` writes on the object is read, not `C`.
            ("replaced", []),
        ):
            site = _site(workspace, f"app/{file}#{caller}(sig_dd69782a).", "go")
            assert _callees(workspace, site) == wanted, (file, caller)
    # A write on an object goes through `Link.__set__`: what is read stays a `C`. An object of
    # two classes that two overloads name fits both: not known.
    of_c = "app/a/C#go(sig_dd69782a)."
    for owner, target in (("Order", of_c), ("Written", of_c), ("Both", None)):
        site = _site(workspace, f"app/b/{owner}#on_self(sig_dd69782a).", "go")
        assert {row["target"] for row in _edges(workspace, site)} == {target}, owner
    workspace.close()


_MANY = (
    "from typing import Any, Generic, TypeVar\n"
    "T = TypeVar('T', bound='Base', default='Common')\n"
    "H = TypeVar('H', bound='Base')\n"
    "class Base: ...\n"
    "class Common(Base):\n    def go(self) -> int: ...\n"
    "class Held(Generic[T, H]):\n    def add(self, one: T) -> None: ...\n"
    "    def first(self) -> T: ...\n    def by(self) -> H: ...\n"
    "class Many(Generic[T, H]):\n"
    "    def __init__(self, to: type[T] | str, by: type[H] | str | None = None) -> None: ...\n"
    "    def __get__(self, instance: Any, owner: Any) -> Held[T, H]: ...\n"
    "    def __set__(self, instance: Any, value: Any) -> None: ...\n"
)


def test_a_type_parameter_no_argument_states_leaves_the_others_known(tmp_path: Path):
    """`items = Many(C)`: nothing states `H`, so it is any type (the typing specification) and
    what is read is a `Held[C, Any]`: a method of `Held` and of `C` is found, one on the `H` is
    not. `Many('C')` is a `Held` of any type: the argument states a `T` that is not read, so the
    default of `T`, a `Common`, is not it."""
    library = _installed(
        tmp_path / "site", "manylib", {"manylib/__init__.py": _MANY, "manylib/py.typed": ""}
    )
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from manylib import Base, Many\n"
            "class C(Base):\n    def go(self):\n        return 1\n"
            "class Order(Base):\n    items = Many(C)\n    text = Many('C')\n"
            "def add(o: Order, c):\n    o.items.add(c)\n"
            "def add_text(o: Order, c):\n    o.text.add(c)\n"
            "def item(o: Order):\n    o.items.first().go()\n"
            "def held_by(o: Order):\n    o.items.by().go()\n"
            "def item_of_text(o: Order):\n    o.text.first().go()\n",
        },
    )
    for caller, name, wanted in (
        ("add", "add", {"manylib/Held#add(sig_dd69782a)."}),
        ("add_text", "add", {"manylib/Held#add(sig_dd69782a)."}),
        ("item", "go", {"app/a/C#go(sig_dd69782a)."}),
        ("held_by", "go", {None}),
        ("item_of_text", "go", {None}),
    ):
        site = _site(workspace, f"app/a#{caller}(sig_dd69782a).", name)
        assert {row["target"] for row in _edges(workspace, site)} == wanted, caller
    workspace.close()


def test_a_member_of_a_class_of_another_file_is_read_as_in_its_own(tmp_path: Path):
    """`Config.URL` and `Config.client.go()`, `Config` imported (directly, through a package that
    re-exports it, or by its module's name): the read of the field its own file gives."""
    config = (
        "class Client:\n    def go(self):\n        return 1\n"
        "class Config:\n    URL = 'http://a/b'\n    client = Client()\n"
        "class Local(Config):\n    pass\n"
    )
    reads = "def go():\n    {0}.client.go()\ndef url():\n    print({0}.URL)\n"
    workspace = _resolved_with(
        tmp_path,
        (),
        {
            "conf/a.py": config + reads.format("Config"),
            "conf/__init__.py": "from app.conf.a import Config\n",
            "direct.py": "from app.conf.a import Config\n" + reads.format("Config"),
            "exported.py": "from app.conf import Config\n" + reads.format("Config"),
            "dotted.py": "from app.conf import a\n" + reads.format("a.Config"),
            "local.py": "from app.conf.a import Local\n" + reads.format("Local"),
        },
    )
    sites = {
        str(row["caller"]): row for row in workspace.query("call_sites") if row["name"] == "print"
    }
    for file, owner in (
        ("conf/a", "Config"),
        ("direct", "Config"),
        ("exported", "Config"),
        ("dotted", "Config"),
        ("local", "Local"),
    ):
        site = _site(workspace, f"app/{file}#go(sig_dd69782a).", "go")
        assert {row["target"] for row in _edges(workspace, site)} == {
            "app/conf/a/Client#go(sig_dd69782a)."
        }, file
        (read,) = sites[f"{_PREFIX}app/{file}#url(sig_dd69782a)."]["arguments"]
        assert (read["kind"], read["symbol"]) == ("field", f"app/conf/a/{owner}#URL."), file
    workspace.close()


def test_a_declaration_of_a_subclass_replaces_the_one_of_its_parent(tmp_path: Path):
    """`held: Two` on `Sub` replaces `held: One` of its `Base` (Python's lookup order):
    `Sub.held` is a `Two` alone, `Base.held` either."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class One:\n    def go(self):\n        return 1\n"
            "class Two:\n    def go(self):\n        return 2\n"
            "class Base:\n    held: One\n"
            "class Sub(Base):\n    held: Two\n"
            "def sub():\n    Sub.held.go()\n"
            "def base():\n    Base.held.go()\n",
        },
    )
    one, two = "app/a/One#go(sig_dd69782a).", "app/a/Two#go(sig_dd69782a)."
    for caller, wanted in (("sub", {two}), ("base", {one, two})):
        site = _site(workspace, f"app/a#{caller}(sig_dd69782a).", "go")
        assert {row["target"] for row in _edges(workspace, site)} == wanted, caller
    workspace.close()


def test_self_in_a_class_variable_is_the_class_it_is_read_on(tmp_path: Path):
    """`held: ClassVar[Held[Self]]` on `Base`: `Sub.held.get()` is a `Sub` (PEP 673), also where
    `Sub` writes the name with a value no type is read of, and for a read on an object."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "from typing import ClassVar, Generic, Self, TypeVar\n"
            "T = TypeVar('T')\n"
            "class Held(Generic[T]):\n    def get(self) -> T:\n        return load()\n"
            "class Base:\n    held: ClassVar[Held[Self]]\n"
            "    def go(self):\n        return 1\n"
            "class Sub(Base):\n    def go(self):\n        return 2\n"
            "    def inside(self):\n        self.held.get().go()\n"
            "class Made(Base):\n    held = unknown()\n"
            "    def go(self):\n        return 3\n"
            "def sub():\n    Sub.held.get().go()\n"
            "def made():\n    Made.held.get().go()\n",
        },
    )
    for caller, wanted in (("a#sub", "Sub"), ("a#made", "Made"), ("a/Sub#inside", "Sub")):
        site = _site(workspace, f"app/{caller}(sig_dd69782a).", "go")
        assert {row["target"] for row in _edges(workspace, site)} == {
            f"app/a/{wanted}#go(sig_dd69782a)."
        }, caller
    workspace.close()


def test_a_descriptor_two_branches_name_is_not_read_as_what_an_object_holds(tmp_path: Path):
    """`Column` is `Link` or a class of the module (mealie's `FilterableColumn`), each with the
    written arguments: `Order.owner` read on the class is no `C`."""
    library = _installed(tmp_path / "site", "linklib", _LINKS)
    workspace = _resolved_with(
        tmp_path,
        (library,),
        {
            "a.py": "from linklib import Base\nclass C(Base):\n    def go(self):\n        return 1\n",
            "col.py": "from typing import TYPE_CHECKING\nfrom linklib import Link\n"
            "class _Column[S, G]:\n    pass\n"
            "if TYPE_CHECKING:\n    Column = Link\nelse:\n    Column = _Column\n",
            "b.py": "from linklib import Base\nfrom app.a import C\nfrom app.col import Column\n"
            "class Order(Base):\n    owner: Column[C, C] = make()\n",
            "c.py": "from app.b import Order\n" + "def on_class():\n    Order.owner.go()\n",
        },
    )
    site = _site(workspace, "app/c#on_class(sig_dd69782a).", "go")
    assert {row["target"] for row in _edges(workspace, site)} == {None}
    workspace.close()


def test_a_parameter_that_gathers_arguments_is_a_tuple_or_a_dict(tmp_path: Path):
    """`*many: M` holds a tuple of `M`, `**named: M` a dict of them, written type or none;
    `**options: Unpack[Options]` holds an `Options`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "from typing import Callable, ParamSpec, TypedDict, Unpack\n"
            "P = ParamSpec('P')\n"
            "class M:\n    def go(self):\n        pass\n"
            "class Options(TypedDict):\n    size: M\n"
            "def values(**named: M):\n    named.values()\n"
            "def value(**named: M):\n    named['a'].go()\n"
            "def part(*many: M):\n    many[0].go()\n"
            "def each(*many: M):\n    for one in many:\n        one.go()\n"
            "def many_of(*many: M):\n    many.count(1)\n"
            "def bare(**named):\n    named.get('a')\n"
            "def bare_many(*many):\n    many.count(1)\n"
            "def lists(**named: list[M]):\n    for one in named.values():\n        one.append(1)\n"
            "def options(**named: Unpack[Options]):\n    named.copy()\n"
            "def passed(f: Callable[P, M], *many: P.args, **named: P.kwargs):\n"
            "    named.pop('a')\n",
        },
    )
    for caller, name, wanted in (
        ("values", "values", "builtins/dict#"),
        ("value", "go", "app/a/M#"),
        ("part", "go", "app/a/M#"),
        ("each", "go", "app/a/M#"),
        ("many_of", "count", "builtins/tuple#"),
        ("bare", "get", "builtins/dict#"),
        ("bare_many", "count", "builtins/tuple#"),
        ("lists", "append", "builtins/list#"),
        ("options", "copy", "app/a/Options#"),
        ("passed", "pop", "builtins/dict#"),
    ):
        site = _site(workspace, f"app/a#{caller}(sig_dd69782a).", name)
        found = {(row["target"] or "#").split("#")[0] + "#" for row in _edges(workspace, site)}
        assert {one.split(" ")[-1] for one in found} == {wanted}, caller
    workspace.close()
