"""Receiver binding (spec 2026-11-06 §3b, plan 1 task 8): the resolver binds a call the
scanner wrote with no owner, from what produced its receiver, on the existing value walk.

Each test scans a small Python tree with the real scanner, writes the module fact (`c3`),
and runs the real pipeline with no catalogs, then reads `bound_receivers` (one row per
path the walk reached the receiver by) and `call_edges` (one edge per bound owner).
"""

import ast
import json
import weakref
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from resolving import value_index

from sextant.application.ports.catalogs import Catalog, CatalogSource
from sextant.application.ports.detector import LibraryRoot
from sextant.application.ports.scanner import ScanRequest
from sextant.application.resolve import base
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.passes import receiver_binding
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.pipeline import resolve
from sextant.application.resolve.passes.receiver_binding import bind_until_settled
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.values import (
    PRODUCER,
    READ_CALLERS,
    RECEIVER,
    core,
    producer_paths,
    writes,
)
from sextant.application.resolve.values.core import suffixes, suffixes_kept
from sextant.application.resolve.values.parameter_markers import parameter_values
from sextant.domain.factfile import write_fact_file
from sextant.domain.facts import Document, ModuleFact
from sextant.domain.symbols import bare_descriptor
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.ingress.extract.python.scanner import PythonScanner
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

_PREFIX = "sextant-python pypi shop 1 "
_SESSION = "app/a/Session#"
_CLIENT = "app/a/Client#"
_A = (
    "class Session:\n"
    "    def __init__(self):\n"
    "        self.opened = True\n"
    "    def get(self, url):\n"
    "        return url\n"
    "class Client:\n"
    "    def get(self, url):\n"
    "        return url\n"
)


class _NoCatalogs(CatalogSource):
    def load(self) -> list[Catalog]:
        return []


def _installed(tmp_path: Path, files: dict[str, str]) -> tuple[LibraryRoot, ...]:
    """The library `shelf`, whose files are the ones of `files` named `site/...`; none
    without one."""
    site = tmp_path / "site"
    listed = [name.removeprefix("site/") for name in files if name.startswith("site/")]
    if not listed:
        return ()
    info = site / "shelf-1.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: shelf\nVersion: 1\n\n", encoding="utf-8"
    )
    (info / "RECORD").write_text("".join(f"{name},,\n" for name in listed), encoding="utf-8")
    return (LibraryRoot(coordinate="shelf", version="1", archive=site),)


def _facts(tmp_path: Path, files: dict[str, str]) -> Path:
    source = tmp_path / "src"
    for name, text in files.items():
        path = tmp_path / name if name.startswith("site/") else source / "app" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    libraries = _installed(tmp_path, files)
    facts = tmp_path / "facts"
    PythonScanner().scan(
        ScanRequest(
            module_id="shop",
            coordinates="shop",
            version="1",
            classes_dir=source,
            out_dir=facts,
            dependency_archives=libraries,
        )
    )
    module = Document(
        document_id="module",
        relative_path="pyproject.toml",
        module_id="shop",
        language="python",
        sextant_version="0",
        fact_schema_version="0",
        scanner_id="module",
        content_hash="sha256:none",
        origin_entry="shop",
        origin_tier="module_output",
        redaction_set_hash="sha256:none",
    )
    write_fact_file(
        facts / "module.jsonl",
        module,
        [
            ModuleFact(
                document_id="module",
                module_id="shop",
                module_kind="pyproject",
                languages=["python"],
                source_roots=["src"],
                output_dirs=["src"],
                lookup="c3",
                dependency_coordinates=[one.coordinate for one in libraries],
                dependency_versions={one.coordinate: one.version for one in libraries},
            )
        ],
    )
    return facts


def _resolved(
    tmp_path: Path, files: dict[str, str], catalogs: CatalogSource | None = None
) -> DuckDbWorkspace:
    """`files` resolved, with every input checked: the rounds bind what walking every site
    whole each round binds (`bind_until_settled(..., incremental=False)`, the R25 reference),
    from the start. No catalogs unless `catalogs` is given."""
    source = catalogs or _NoCatalogs()
    facts = _facts(tmp_path, files)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    resolve(workspace, facts, source, set())
    whole = DuckDbWorkspace(tmp_path / "whole.duckdb")
    with patch.object(
        receiver_binding, "bind_until_settled", partial(bind_until_settled, incremental=False)
    ):
        resolve(whole, facts, source, set())
    assert _table(workspace) == _table(whole)
    whole.close()
    return workspace


def _table(workspace: DuckDbWorkspace) -> list[str]:
    return sorted(repr(sorted(row.items())) for row in workspace.query("bound_receivers"))


def _site(workspace: DuckDbWorkspace, method: str, name: str) -> tuple[str, int]:
    """The one call named `name` in `method`."""
    (found,) = [
        (str(row["caller"]), int(str(row["ordinal"])))
        for row in workspace.query("call_sites")
        if row["caller"] == _PREFIX + method and row["name"] == name
    ]
    return found


def _bound(workspace: DuckDbWorkspace, site: tuple[str, int]) -> list[dict[str, object]]:
    return [
        row for row in workspace.query("bound_receivers") if (row["caller"], row["ordinal"]) == site
    ]


def _edges(workspace: DuckDbWorkspace, site: tuple[str, int]) -> list[dict[str, object]]:
    return [row for row in workspace.query("call_edges") if (row["caller"], row["ordinal"]) == site]


def test_constructor_local_binds(tmp_path: Path):
    """`from app.a import Session; s = Session(); s.get()`: the scanner writes the class
    call as a static call on the module, and the resolver reads it as that class's
    constructor. The scanner also knows `Session` is a class by `a.py`'s header (ruling R17),
    so `s.get` is written with its owner and needs no bound receiver."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session\ndef f():\n    s = Session()\n    s.get('/a')\n",
        },
    )
    site = _site(workspace, "app/b#f(sig_dd69782a).", "get")
    (owner,) = [
        row["owner"]
        for row in workspace.query("call_sites")
        if (row["caller"], row["ordinal"]) == site
    ]
    assert owner == _SESSION
    assert _bound(workspace, site) == []
    assert [row["callee"] for row in _edges(workspace, site)] == [
        _PREFIX + "app/a/Session#get(sig_dd69782a)."
    ]
    # The class call itself is an edge to the class's construction, not to a method named
    # `Session` on the module.
    construction = _site(workspace, "app/b#f(sig_dd69782a).", "Session")
    assert [row["target"] for row in _edges(workspace, construction)] == [
        "app/a/Session#<init>(sig_dd69782a)."
    ]
    workspace.close()


def test_return_value_binds(tmp_path: Path):
    """A call's result is what the callee returns (`return_flow`): `make()` returns a
    `Session`, so `make().get()` runs `Session.get`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "def make():\n    return Session()\n",
            "b.py": "from app.a import make\ndef f():\n    m = make()\n    m.get('/b')\n",
        },
    )
    site = _site(workspace, "app/b#f(sig_dd69782a).", "get")
    assert [row["owner"] for row in _bound(workspace, site)] == [_SESSION]
    assert [row["callee"] for row in _edges(workspace, site)] == [
        _PREFIX + "app/a/Session#get(sig_dd69782a)."
    ]
    workspace.close()


def test_parameter_binds_per_caller_path_never_combined(tmp_path: Path):
    """Two callers pass a `Session` and a `Client`: two rows, each on the path of its own
    caller, at `narrowed` (a closed list). Never one row naming both, never a row on a
    path that does not pass that type."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A
            + "def use(c):\n    c.get('/c')\n"
            + "def one():\n    use(Session())\n"
            + "def two():\n    use(Client())\n",
        },
    )
    site = _site(workspace, "app/a#use(sig_dd69782a).", "get")
    rows = _bound(workspace, site)
    assert sorted((str(row["owner"]), str(row["path_id"])) for row in rows) == [
        (_CLIENT, _PREFIX + "app/a#two(sig_dd69782a).@1"),
        (_SESSION, _PREFIX + "app/a#one(sig_dd69782a).@1"),
    ]
    assert {row["resolution"] for row in rows} == {"narrowed"}
    edges = _edges(workspace, site)
    assert sorted(str(row["callee"]) for row in edges) == [
        _PREFIX + "app/a/Client#get(sig_dd69782a).",
        _PREFIX + "app/a/Session#get(sig_dd69782a).",
    ]
    assert {row["resolution"] for row in edges} == {"narrowed"}
    workspace.close()


def test_field_written_in_init_binds_self_field_calls(tmp_path: Path):
    """`self.s = Session()` in `__init__` is a `field_write`; `self.s.get()` reads it."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A
            + "class Holder:\n"
            + "    def __init__(self):\n"
            + "        self.s = Session()\n"
            + "    def go(self):\n"
            + "        self.s.get('/d')\n",
        },
    )
    site = _site(workspace, "app/a/Holder#go(sig_dd69782a).", "get")
    assert [row["owner"] for row in _bound(workspace, site)] == [_SESSION]
    workspace.close()


def _owners(workspace: DuckDbWorkspace, site: tuple[str, int]) -> list[tuple[object, ...]]:
    return sorted(
        (str(row["owner"]), str(row["resolution"]), str(row["reason"]))
        for row in _bound(workspace, site)
    )


def test_a_field_a_subclass_also_sets_is_both_writes(tmp_path: Path):
    """Ruling R33: an object's attributes are one namespace, whichever class's code wrote
    them. `self.d` read in `B` is `Session` on a `B` and `Client` on a `D`: a closed list,
    never the base's write alone."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session, Client\n"
            "class B:\n"
            "    def __init__(self):\n"
            "        self.d = Session()\n"
            "    def use(self):\n"
            "        self.d.get(1)\n"
            "class D(B):\n"
            "    def __init__(self):\n"
            "        super().__init__()\n"
            "        self.d = Client()\n",
        },
    )
    site = _site(workspace, "app/b/B#use(sig_dd69782a).", "get")
    assert _owners(workspace, site) == [
        (_CLIENT, "narrowed", "None"),
        (_SESSION, "narrowed", "None"),
    ]
    assert sorted(str(row["callee"]) for row in _edges(workspace, site)) == [
        _PREFIX + "app/a/Client#get(sig_dd69782a).",
        _PREFIX + "app/a/Session#get(sig_dd69782a).",
    ]
    workspace.close()


def test_a_class_attribute_a_subclass_overrides_is_both_values(tmp_path: Path):
    """`model = …` / `serializer_class = …` overridden in a subclass: `self.c` in the base
    is either class's attribute."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session, Client\n"
            "class B:\n"
            "    c = Session()\n"
            "    def use(self):\n"
            "        self.c.get(1)\n"
            "class D(B):\n"
            "    c = Client()\n",
        },
    )
    site = _site(workspace, "app/b/B#use(sig_dd69782a).", "get")
    assert _owners(workspace, site) == [
        (_CLIENT, "narrowed", "None"),
        (_SESSION, "narrowed", "None"),
    ]
    workspace.close()


def test_a_self_read_still_takes_the_class_body_write(tmp_path: Path):
    """Ruling R33, unchanged by PEP 526: `c: Session = Session()` declares an instance
    variable, and its value is still the class body's write. `self.c` in the base is either
    class's value."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session, Client\n"
            "class B:\n"
            "    c: Session = Session()\n"
            "    def use(self):\n"
            "        self.c.get(1)\n"
            "class D(B):\n"
            "    c: Client = Client()\n",
        },
    )
    site = _site(workspace, "app/b/B#use(sig_dd69782a).", "get")
    assert _owners(workspace, site) == [
        (_CLIENT, "narrowed", "None"),
        (_SESSION, "narrowed", "None"),
    ]
    workspace.close()


def test_a_field_an_ancestor_writes_is_read_in_the_subclass(tmp_path: Path):
    """`self.d` read in `D`, written only in `B.__init__`: the ancestor's write, one value."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session\n"
            "class B:\n"
            "    def __init__(self):\n"
            "        self.d = Session()\n"
            "class D(B):\n"
            "    def use(self):\n"
            "        self.d.get(1)\n",
        },
    )
    site = _site(workspace, "app/b/D#use(sig_dd69782a).", "get")
    assert _owners(workspace, site) == [(_SESSION, "resolved", "None")]
    workspace.close()


@pytest.mark.parametrize(
    ("writer", "owners"),
    [
        ("__init__", [(_SESSION, "resolved", "None")]),
        ("open", [("None", "unresolved", "external"), (_SESSION, "partial", "None")]),
    ],
)
def test_a_field_of_a_class_with_an_unread_parent(tmp_path: Path, writer: str, owners: list):
    """A parent nothing scanned may write the attribute too: the module's write is kept beside
    `external`, and the site is `partial`. Not where the class fills it from the beginning."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session\n"
            "from elsewhere import Base\n"
            "class D(Base):\n"
            f"    def {writer}(self):\n"
            "        self.d = Session()\n"
            "    def use(self):\n"
            "        self.d.get(1)\n",
        },
    )
    site = _site(workspace, "app/b/D#use(sig_dd69782a).", "get")
    assert _owners(workspace, site) == owners
    workspace.close()


@pytest.mark.parametrize(
    ("writer", "owners"),
    [
        ("__init__", [(_SESSION, "resolved", "None")]),
        ("open", [("None", "unresolved", "external"), (_SESSION, "partial", "None")]),
    ],
)
def test_a_field_of_a_subclass_with_an_unread_parent(tmp_path: Path, writer: str, owners: list):
    """A subtype whose other parent was not read: that parent's code may write the attribute on
    the object `B.use` is called on, but for one the constructor of `B` fills."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session\n"
            "from elsewhere import Mixin\n"
            "class B:\n"
            f"    def {writer}(self):\n"
            "        self.d = Session()\n"
            "    def use(self):\n"
            "        self.d.get(1)\n"
            "class D(B, Mixin):\n"
            "    pass\n",
        },
    )
    site = _site(workspace, "app/b/B#use(sig_dd69782a).", "get")
    assert _owners(workspace, site) == owners
    workspace.close()


def test_a_name_a_nested_function_rebinds_nonlocal_is_not_one_value(tmp_path: Path):
    """`nonlocal h; h = Client()` in a callback: when the callback runs is not known here,
    so `h.get()` after `run(cb)` is no one value, never the `Session` written before."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session, Client\n"
            "def f(run):\n"
            "    h = Session()\n"
            "    def cb():\n"
            "        nonlocal h\n"
            "        h = Client()\n"
            "    run(cb)\n"
            "    h.get(1)\n",
        },
    )
    site = _site(workspace, "app/b#f(sig_dd69782a).", "get")
    assert _owners(workspace, site) == [("None", "unresolved", "not_readable")]
    assert [row["callee"] for row in _edges(workspace, site)] == [None]
    workspace.close()


def test_a_match_capture_is_a_write_of_its_name(tmp_path: Path):
    """`case Client() as s:` binds `s` to the subject `v`, which nothing here passes;
    `case [s, *rest]:` to a part of it, not read. After the `match`, `s` is no one value
    (a path the scanner does not follow joined with the others), never the `Session`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session, Client\n"
            "def f(v):\n"
            "    s = Session()\n"
            "    match v:\n"
            "        case Client() as s if s.get(0):\n"
            "            pass\n"
            "        case [s, *rest]:\n"
            "            s.get(1)\n"
            "    s.get(2)\n",
        },
    )
    guard, inside, after = sorted(
        (
            (str(row["caller"]), int(str(row["ordinal"])))
            for row in workspace.query("call_sites")
            if row["name"] == "get"
        ),
        key=lambda site: site[1],
    )
    assert _owners(workspace, guard) == [("None", "unresolved", "external")]
    assert _owners(workspace, inside) == [("None", "unresolved", "not_readable")]
    assert _owners(workspace, after) == [("None", "unresolved", "not_readable")]
    workspace.close()


def test_module_singleton_imported_from_another_file_binds(tmp_path: Path):
    """Review Focus 3: a module-level `shared = Session()` read in another file is the
    static field `app/a#shared.`, written once in `<clinit>`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "shared = Session()\n",
            "b.py": "from app.a import shared\ndef f():\n    shared.get('/e')\n",
        },
    )
    site = _site(workspace, "app/b#f(sig_dd69782a).", "get")
    assert [row["owner"] for row in _bound(workspace, site)] == [_SESSION]
    assert [row["callee"] for row in _edges(workspace, site)] == [
        _PREFIX + "app/a/Session#get(sig_dd69782a)."
    ]
    workspace.close()


def test_function_passed_as_value_is_escapes(tmp_path: Path):
    """A function handed to another call as a value is called by whoever received it,
    which the module does not show: its parameter's calls are `escapes`, with a detail."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A
            + "def handler(c):\n    c.get('/h')\n"
            + "def register(fn):\n    return fn\n"
            + "register(handler)\n",
        },
    )
    site = _site(workspace, "app/a#handler(sig_dd69782a).", "get")
    rows = _bound(workspace, site)
    assert [(row["owner"], row["reason"]) for row in rows] == [(None, "escapes")]
    assert "handler" in str(rows[0]["detail"])
    (edge,) = _edges(workspace, site)
    assert (edge["target"], edge["callee"], edge["resolution"]) == (None, None, "unresolved")
    workspace.close()


def test_no_caller_is_external(tmp_path: Path):
    """A function nothing in the module calls is called from outside it."""
    workspace = _resolved(tmp_path, {"a.py": _A + "def nobody(c):\n    c.get('/n')\n"})
    site = _site(workspace, "app/a#nobody(sig_dd69782a).", "get")
    rows = _bound(workspace, site)
    assert [(row["owner"], row["reason"]) for row in rows] == [(None, "external")]
    assert "nobody" in str(rows[0]["detail"])
    workspace.close()


def test_rounds_stop_when_nothing_new_binds(tmp_path: Path):
    """`r.run(Session())` in another file than `Runner` is bound in round 1 (`r` is what
    `make` returns, which the scanner does not type); only then is `Runner.run` called by
    anything, so its parameter's call binds in round 2; round 3 binds nothing and the rounds
    stop."""
    facts = _facts(
        tmp_path,
        {
            "a.py": _A + "class Runner:\n    def run(self, s):\n        s.get('/r')\n",
            "b.py": "from app.a import Runner, Session\n"
            "def make():\n"
            "    return Runner()\n"
            "def main():\n"
            "    r = make()\n"
            "    r.run(Session())\n",
        },
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    workspace.derive("bound_receivers_reset")
    record_return_flows(workspace)
    record_call_edges(workspace)
    assert bind_until_settled(Resolve(workspace)) == (1, 1, 0)
    site = _site(workspace, "app/a/Runner#run(sig_dd69782a).", "get")
    assert [row["owner"] for row in _bound(workspace, site)] == [_SESSION]
    workspace.close()


def test_a_receiver_still_unbound_after_eight_rounds_is_not_readable(tmp_path: Path):
    """Each `x.run(...)` below is bound only once the call that handed `x` in is, so
    `K<n>.run`'s call binds in round n + 1, and the rounds stop at eight. `K9.run`'s call,
    still unbound, says so."""
    chained = "".join(
        f"class K{n}:\n    def run(self, x):\n        x.run(K{n + 2}())\n" for n in range(1, 10)
    )
    ends = "".join(f"class K{n}:\n    def run(self, x):\n        pass\n" for n in (10, 11))
    workspace = _resolved(tmp_path, {"a.py": chained + ends + "def main():\n    K1().run(K2())\n"})
    site = _site(workspace, "app/a/K9#run(sig_dd69782a).", "run")
    rows = _bound(workspace, site)
    assert [(row["owner"], row["reason"]) for row in rows] == [(None, "not_readable")]
    assert rows[0]["detail"] == "receiver of run not followed after 8 rounds"
    workspace.close()


def test_a_name_bound_to_two_classes_on_two_branches_binds_each_narrowed(tmp_path: Path):
    """Carried item (c): `try: from app.a import Session as S` / `except: ... Client as S`
    is one module field written twice; `S.get` binds to each class, one row each."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "try:\n"
            "    from app.a import Session as S\n"
            "except ImportError:\n"
            "    from app.a import Client as S\n"
            "def f():\n"
            "    S.get(None, '/s')\n",
        },
    )
    site = _site(workspace, "app/b#f(sig_dd69782a).", "get")
    rows = _bound(workspace, site)
    assert sorted(str(row["owner"]) for row in rows) == [_CLIENT, _SESSION]
    assert {row["resolution"] for row in rows} == {"narrowed"}
    workspace.close()


def test_a_keyword_argument_fills_the_parameter_of_its_name(tmp_path: Path):
    """Fix round 1, ruling R2: `h(y=Session(), x=Client())` fills `x` with the `Client`.
    Slot for slot, `x` would read the `Session` handed to `y`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "h.py": "def h(x, y):\n    x.get('/')\n",
            "b.py": "from app.a import Session, Client\n"
            "from app.h import h\n"
            "def f():\n    h(y=Session(), x=Client())\n",
        },
    )
    site = _site(workspace, "app/h#h(sig_dd69782a).", "get")
    assert [(row["owner"], row["resolution"]) for row in _bound(workspace, site)] == [
        (_CLIENT, "resolved")
    ]
    workspace.close()


def test_a_keyword_naming_no_parameter_fills_none(tmp_path: Path):
    """A keyword that names no parameter feeds none: `h(q=Session())` leaves `x` to its
    default, `None` on that caller's path (ruling R16), never the `Session`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "h.py": "def h(x=None, **rest):\n    x.get('/')\n",
            "b.py": "from app.a import Session, Client\n"
            "from app.h import h\n"
            "def f():\n    h(q=Session())\n"
            "def g():\n    h(Client(), q=Session())\n",
        },
    )
    site = _site(workspace, "app/h#h(sig_dd69782a).", "get")
    rows = _bound(workspace, site)
    assert sorted((str(row["owner"]), str(row["reason"])) for row in rows) == [
        ("None", "not_readable"),
        (_CLIENT, "None"),
    ]
    unfilled = next(row for row in rows if row["owner"] is None)
    assert str(unfilled["detail"]) == "receiver of get is None on this path"
    assert {row["resolution"] for row in rows if row["owner"]} == {"partial"}
    workspace.close()


@pytest.mark.parametrize("default", ["()", "[]"])
def test_an_empty_collection_default_is_not_none(tmp_path: Path, default: str):
    """The near-miss of the `None` default (task 4 review): `x=()` and `x=[]` are `absent`
    too, as an empty array is, but the code holds an empty collection there, not `None`."""
    workspace = _resolved(
        tmp_path,
        {
            "h.py": f"def h(x={default}):\n    x.count(1)\n",
            "b.py": "from app.h import h\ndef f():\n    h()\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/h#h(sig_dd69782a).", "count"))
    assert [(row["owner"], row["reason"], row["detail"]) for row in rows] == [
        (
            None,
            "not_readable",
            (
                "receiver of count is an empty collection on this path, of a type the facts "
                "do not write"
            ),
        )
    ]
    workspace.close()


def test_an_unpacked_mapping_decides_no_parameter(tmp_path: Path):
    """`h(**options)` may fill any parameter: `x` is `not_readable` on that path."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "h.py": "def h(x):\n    x.get('/')\n",
            "b.py": "from app.h import h\ndef f(options):\n    h(**options)\n",
        },
    )
    site = _site(workspace, "app/h#h(sig_dd69782a).", "get")
    assert [(row["owner"], row["reason"]) for row in _bound(workspace, site)] == [
        (None, "not_readable")
    ]
    workspace.close()


def test_a_union_parameter_binds_each_member_narrowed(tmp_path: Path):
    """Carried item (c): `s: Session | Client` is a closed list of two types, one row each,
    `narrowed`, evidence `syntax`; with `| None`, None has no method, and the detail says so."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from typing import Union\n"
            "from app.a import Session, Client\n"
            "def u(s: Union[Session, Client]):\n    s.get('/')\n"
            "def v(s: Session | Client | None):\n    s.get('/')\n",
        },
    )
    for method in ("app/b#u(sig_dd69782a).", "app/b#v(sig_dd69782a)."):
        rows = _bound(workspace, _site(workspace, method, "get"))
        assert sorted((str(row["owner"]), row["resolution"], row["evidence"]) for row in rows) == [
            (_CLIENT, "narrowed", "syntax"),
            (_SESSION, "narrowed", "syntax"),
        ]
    nullable = _bound(workspace, _site(workspace, "app/b#v(sig_dd69782a).", "get"))
    assert all("None" in str(row["detail"]) for row in nullable)
    workspace.close()


def test_a_union_with_object_is_no_closed_list(tmp_path: Path):
    """`Session | object` may be any value: no row names `Session` as the whole list."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session\ndef w(s: Session | object):\n    s.get('/')\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/b#w(sig_dd69782a).", "get"))
    assert {row["owner"] for row in rows} == {None}
    workspace.close()


def test_a_class_name_the_module_rebinds_is_a_variable_not_the_class(tmp_path: Path):
    """`Session = Client` after `class Session` makes `app/a#Session.` a variable with a
    writer: `Session()` imported from it is no construction of the class `Session`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "Session = Client\n",
            "b.py": "from app.a import Session\ndef f():\n    s = Session()\n    s.get('/')\n",
        },
    )
    site = _site(workspace, "app/b#f(sig_dd69782a).", "get")
    assert _SESSION not in {row["owner"] for row in _bound(workspace, site)}
    workspace.close()


def test_a_value_through_one_helper_on_two_calls_binds_the_site(tmp_path: Path):
    """One caller hands `h` a `Client`; the other a value that went through one helper on
    two calls (`wrap(wrap(Session()))`), each entry its own call on one path (OI-537): both
    types, one row each."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session, Client\n"
            "def wrap(x):\n    return x\n"
            "def h(c):\n    c.get('/')\n"
            "def f():\n    h(Client())\n"
            "def g():\n    h(wrap(wrap(Session())))\n",
        },
    )
    site = _site(workspace, "app/b#h(sig_dd69782a).", "get")
    rows = _bound(workspace, site)
    assert {(row["owner"], row["resolution"]) for row in rows} == {
        (_CLIENT, "narrowed"),
        (_SESSION, "narrowed"),
    }
    workspace.close()


def test_the_rounds_rewalk_only_what_a_new_edge_can_change(tmp_path: Path):
    """R25: rounds after the first re-walk only the sites whose walk crossed, or ended at, a
    method that gained a caller; the table is the one a full re-walk each round writes."""
    files = {
        "a.py": _A + "class Runner:\n    def run(self, s):\n        s.get('/r')\n"
        "def use(c):\n    c.get('/c')\n",
        "b.py": "from app.a import Runner, Session, Client, use\n"
        "def main():\n    r = Runner()\n    r.run(Session())\n    use(Client())\n",
        # The eight-round chain of the cap test, so every round and the cap are compared.
        "k.py": "".join(
            f"class K{n}:\n    def run(self, x):\n        x.run(K{n + 2}())\n" for n in range(1, 10)
        )
        + "".join(f"class K{n}:\n    def run(self, x):\n        pass\n" for n in (10, 11))
        + "def main():\n    K1().run(K2())\n",
    }
    tables = []
    for incremental in (True, False):
        facts = _facts(tmp_path / str(incremental), files)
        workspace = DuckDbWorkspace(tmp_path / f"{incremental}.duckdb")
        workspace.load_facts(facts)
        workspace.derive("bound_receivers_reset")
        record_return_flows(workspace)
        record_call_edges(workspace)
        counts = bind_until_settled(Resolve(workspace), incremental=incremental)
        tables.append((counts, workspace.query("bound_receivers"), workspace.query("call_edges")))
        workspace.close()
    assert len(tables[0][0]) == 8
    assert tables[0] == tables[1]


def test_the_index_is_free_before_the_edges_are_written_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The walk's index and the call edges are the two largest things a resolve holds, and
    drawing the edges again reads nothing of the index: they are never held together."""
    facts = _facts(
        tmp_path,
        {
            "a.py": _A + "class Runner:\n    def run(self, s):\n        s.get('/r')\n",
            "b.py": "from app.a import Runner, Session\ndef main():\n    Runner().run(Session())\n",
        },
    )
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb")
    workspace.load_facts(facts)
    workspace.derive("bound_receivers_reset")
    record_return_flows(workspace)
    record_call_edges(workspace)
    indexes: list[weakref.ref[object]] = []
    alive: list[object] = []
    first, after_a_round = receiver_binding.value_index, receiver_binding._with_new_callers

    def recorded_first(resolve: Resolve) -> object:
        index = first(resolve)
        indexes.append(weakref.ref(index))
        return index

    def recorded_after(*args: Any) -> object:
        found = after_a_round(*args)
        indexes.append(weakref.ref(found[0]))
        return found

    def drawn(*args: Any) -> None:
        alive.extend(index() for index in indexes)
        record_call_edges(*args)

    monkeypatch.setattr(receiver_binding, "value_index", recorded_first)
    monkeypatch.setattr(receiver_binding, "_with_new_callers", recorded_after)
    monkeypatch.setattr(receiver_binding, "record_call_edges", drawn)
    assert len(bind_until_settled(Resolve(workspace))) > 1
    assert len(indexes) > 1
    assert alive == [None] * len(indexes)
    workspace.close()


def test_a_constructor_fills_its_init_parameters_by_name(tmp_path: Path):
    """Fix round 2: `Svc(Session())` and `Svc(s=Client())` fill `Svc.__init__`'s `s`, so
    `self.s.get()` binds both, one row each — a constructor is a callee like any other."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "svc.py": "class Svc:\n"
            "    def __init__(self, s):\n        self.s = s\n"
            "    def run(self):\n        self.s.get('/')\n",
            "b.py": "from app.a import Session, Client\n"
            "from app.svc import Svc\n"
            "def f():\n    Svc(Session()).run()\n"
            "def g():\n    Svc(s=Client()).run()\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/svc/Svc#run(sig_dd69782a).", "get"))
    assert sorted(str(row["owner"]) for row in rows) == [_CLIENT, _SESSION]
    workspace.close()


def test_an_unpacked_sequence_decides_no_later_positional(tmp_path: Path):
    """`f(*items, Client())`: how many places `items` fills is not known, so `b` is not the
    `Client` — `not_readable` on that path."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "h.py": "def f(a, b):\n    b.get('/')\n",
            "b.py": "from app.a import Client\nfrom app.h import f\n"
            "def g(items):\n    f(*items, Client())\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/h#f(sig_dd69782a).", "get"))
    assert [(row["owner"], row["reason"]) for row in rows] == [(None, "not_readable")]
    workspace.close()


def test_a_positional_argument_to_a_variadic_function_fills_its_first_parameter(tmp_path: Path):
    """`def f(a, *rest): f(Client())` binds `a`: the extra positionals go to `rest`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "h.py": "def f(a, *rest):\n    a.get('/')\n",
            "b.py": "from app.a import Client\nfrom app.h import f\ndef g():\n    f(Client(), 1, 2)\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/h#f(sig_dd69782a).", "get"))
    assert [row["owner"] for row in rows] == [_CLIENT]
    workspace.close()


def test_a_keyword_only_parameter_is_filled_by_name_or_left_to_its_default(tmp_path: Path):
    """`def f(a, *, b=None)`: `f(x, b=Client())` fills `b`; `f(x)` leaves it to its default,
    `None` (ruling R16), `not_readable` with that detail."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "h.py": "def f(a, *, b=None):\n    b.get('/')\n",
            "b.py": "from app.a import Session, Client\nfrom app.h import f\n"
            "def g():\n    f(Session(), b=Client())\n"
            "def k():\n    f(Session())\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/h#f(sig_dd69782a).", "get"))
    assert sorted((str(row["owner"]), str(row["reason"])) for row in rows) == [
        ("None", "not_readable"),
        (_CLIENT, "None"),
    ]
    unfilled = next(row for row in rows if row["owner"] is None)
    assert str(unfilled["detail"]) == "receiver of get is None on this path"
    kinds = {
        str(row["symbol"]).rsplit(" ", 1)[-1]: [
            parameter.get("kind") for parameter in row["signature"]["parameters"]
        ]
        for row in workspace.query("method_declarations")
        if "app/h#f" in str(row["symbol"])
    }
    assert kinds == {"app/h#f(sig_dd69782a).": ["positional", "keyword_only"]}
    workspace.close()


def test_a_call_in_the_callees_own_file_binds_as_one_from_another_file(tmp_path: Path):
    """Ruling R27: the scanner writes `k=Session()` as written in either file, and the
    resolver's one calling rule binds both calls of `f3(a, *, k)` to `Session`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session, Client\n"
            "def f3(a, *, k):\n    k.get('/')\n"
            "def g():\n    f3(Client(), k=Session())\n",
            "c.py": "from app.a import Session, Client\nfrom app.b import f3\n"
            "def h():\n    f3(Client(), k=Session())\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/b#f3(sig_dd69782a).", "get"))
    assert sorted((str(row["owner"]), str(row["path_id"]).rsplit(" ", 1)[-1]) for row in rows) == [
        (_SESSION, "app/b#g(sig_dd69782a).@2"),
        (_SESSION, "app/c#h(sig_dd69782a).@2"),
    ]
    workspace.close()


def test_a_parent_init_called_through_its_class_fills_self_first(tmp_path: Path):
    """`Base.__init__(self, Session())` calls `Base`'s `__init__` through the class: `self`
    is its first argument, so `c` is the `Session` — beside `super().__init__(Client())`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "class Base:\n"
            "    def __init__(self, c):\n        self.c = c\n"
            "    def run(self):\n        self.c.get('/')\n"
            "class Kid(Base):\n    def __init__(self):\n        Base.__init__(self, Session())\n"
            "class Kid2(Base):\n    def __init__(self):\n        super().__init__(Client())\n",
            "b.py": "from app.a import Kid, Kid2\ndef f():\n    Kid().run()\n    Kid2().run()\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/a/Base#run(sig_dd69782a).", "get"))
    assert sorted(str(row["owner"]) for row in rows) == [_CLIENT, _SESSION]
    workspace.close()


def test_a_method_called_through_its_class_fills_self_with_its_first_argument(tmp_path: Path):
    """`H.use(h, Session())` from another file: `h` fills `self`, so `x` is the `Session`,
    never `H`. A classmethod called through its class fills no `cls`."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "class H:\n    def use(self, x):\n        x.get('/')\n"
            "class U:\n    @classmethod\n    def c(cls, x, y):\n        y.get('/')\n",
            "b.py": "from app.a import H, U, Session, Client\n"
            "def f():\n    h = H()\n    H.use(h, Session())\n    U.c(Session(), Client())\n",
        },
    )
    used = _bound(workspace, _site(workspace, "app/a/H#use(sig_dd69782a).", "get"))
    assert [row["owner"] for row in used] == [_SESSION]
    classed = _bound(workspace, _site(workspace, "app/a/U#c(sig_dd69782a).", "get"))
    # The decorator hands `c` on as a value, which adds its `escapes` row beside the binding.
    assert {row["owner"] for row in classed if row["owner"]} == {_CLIENT}
    workspace.close()


def test_a_function_that_always_raises_is_called_not_external(tmp_path: Path):
    """A function with no normal return has no body the edges reach, but its callers are in
    the module: its parameter is `not_readable`, saying so, never "nothing calls"."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session\n"
            "def fail(c):\n    c.get('/')\n    raise ValueError('x')\n"
            "def f():\n    fail(Session())\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/b#fail(sig_dd69782a).", "get"))
    assert [row["reason"] for row in rows] == ["not_readable"]
    assert "never returns normally" in str(rows[0]["detail"])
    workspace.close()


# Task 9a fix round 1: a decorated name holds its decorator's result (design §3e).

_IDENT = (
    "def ident(fn):\n    return fn\n@ident\ndef f():\n    return 1\ndef run():\n    return f()\n"
)


def test_a_module_decorator_that_returns_its_argument_gives_the_function_back(tmp_path: Path):
    """`@ident def f` makes `f` the field written from `ident(f)`; `ident` returns its
    argument, so the walk follows `ident`'s own code to the function value, and calling a
    function runs it (ruling R29, as a lambda on the JVM): `f()` is an edge to `f`'s body,
    with no owner bound for it."""
    workspace = _resolved(tmp_path, {"a.py": _IDENT})
    site = _site(workspace, "app/a#run(sig_dd69782a).", "__call__")
    assert [(row["callee"], row["resolution"]) for row in _edges(workspace, site)] == [
        (_PREFIX + "app/a#f(sig_dd69782a).", "resolved")
    ]
    assert _bound(workspace, site) == []
    workspace.close()


_WRAPPING = (
    "def deco(fn):\n"
    "    def w(*a):\n"
    "        return fn(*a)\n"
    "    return w\n"
    "@deco\ndef f():\n    return 1\n"
    "def run():\n    return f()\n"
)


def test_a_decorator_whose_wrapper_calls_what_it_captured_runs_the_wrapped_function(
    tmp_path: Path,
):
    """`deco` returns its nested `w`, which calls the `fn` it captured with what it was given:
    `w` stands for `fn` (spec 2026-11-23 §4e, as `result_calls` states it of a library
    wrapper), so `f()` runs the decorated `f`."""
    workspace = _resolved(tmp_path, {"a.py": _WRAPPING})
    site = _site(workspace, "app/a#run(sig_dd69782a).", "__call__")
    assert [row["callee"] for row in _edges(workspace, site)] == [
        _PREFIX + "app/a#f(sig_dd69782a)."
    ]
    workspace.close()


def test_the_wrappers_call_of_its_argument_reaches_the_decorated_function(tmp_path: Path):
    """`fn` is captured where `w` is made, and `w` is returned rather than handed to a call:
    the capture still crosses to `deco`'s argument, so `fn(*a)` runs `f` (OI-533)."""
    workspace = _resolved(tmp_path, {"a.py": _WRAPPING})
    inner = _site(workspace, "app/a#deco$w(sig_dd69782a).", "__call__")
    assert [row["callee"] for row in _edges(workspace, inner)] == [
        _PREFIX + "app/a#f(sig_dd69782a)."
    ]
    workspace.close()


def test_a_functools_wraps_wrapper_stops_at_the_library_until_it_is_stated(tmp_path: Path):
    """`@functools.wraps(fn) def w` makes `w` what `wraps(fn)(w)` returns, which no value
    model states yet (9b's `returns_argument`). Its written type is typeshed's
    `functools._Wrapped` (`_Wrapper.__call__ -> _Wrapped[...]`, read since the header of a
    class a library method returns is written, U1), so `f()` binds that class, `declared`,
    with an edge to its `__call__`, whose body is no code: never to a body it may not run."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "import functools\n"
            + _WRAPPING.replace("    def w(*a):", "    @functools.wraps(fn)\n    def w(*a):")
        },
    )
    site = _site(workspace, "app/a#run(sig_dd69782a).", "__call__")
    assert [(row["owner"], row["evidence"]) for row in _bound(workspace, site)] == [
        ("functools/_Wrapped#", "declared")
    ]
    assert [e["callee"] for e in _edges(workspace, site)] == [None]
    workspace.close()


def test_a_function_on_one_path_and_an_object_on_another_are_each_their_own(tmp_path: Path):
    """`call(h)` is given a function on one path and a `Runner` on another: `h()` runs the
    function's body on the first and `Runner.__call__` on the second, two edges, `narrowed`;
    the `Runner` path is a bound row, the function path binds no owner."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": (
                "class Runner:\n    def __call__(self):\n        return 2\n"
                "def job():\n    return 1\n"
                "def call(h):\n    return h()\n"
                "def one():\n    call(job)\n"
                "def two():\n    call(Runner())\n"
            )
        },
    )
    site = _site(workspace, "app/a#call(sig_dd69782a).", "__call__")
    assert sorted((e["callee"], e["resolution"]) for e in _edges(workspace, site)) == [
        (_PREFIX + "app/a#job(sig_dd69782a).", "narrowed"),
        (_PREFIX + "app/a/Runner#__call__(sig_dd69782a).", "narrowed"),
    ]
    assert [row["owner"] for row in _bound(workspace, site)] == ["app/a/Runner#"]
    workspace.close()


def test_a_formatted_string_is_never_read_as_a_function(tmp_path: Path):
    """R19b: an f-string is a `concat` made by a `dynamic` `str.format` site, never a
    function value, so calling it binds no body."""
    workspace = _resolved(
        tmp_path,
        {"a.py": "def call(h):\n    return h()\ndef one(y):\n    call(f'{y}!')\n"},
    )
    site = _site(workspace, "app/a#call(sig_dd69782a).", "__call__")
    assert all(e["callee"] is None for e in _edges(workspace, site))
    workspace.close()


def test_a_library_wrapper_stops_at_the_library(tmp_path: Path):
    """`@tenacity.retry def r` (not installed): `r` holds what the library returns, which
    the module does not show, so `r()` is `external` with no edge. `@functools.cache def f`:
    typeshed writes the wrapper's class, so `f()` is that class's `__call__`, a library
    method. Neither reaches a wrong owner."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": (
                "import functools\nimport tenacity\n"
                "@functools.cache\ndef f():\n    return 1\n"
                "@tenacity.retry\ndef r():\n    return 1\n"
                "def run():\n    f()\n    r()\n"
            )
        },
    )
    cached = (_PREFIX + "app/a#run(sig_dd69782a).", 0)
    retried = (_PREFIX + "app/a#run(sig_dd69782a).", 1)
    assert [(e["target"], e["callee"]) for e in _edges(workspace, cached)] == [
        ("functools/_lru_cache_wrapper#__call__(sig_dd69782a).", None)
    ]
    assert [(row["owner"], row["reason"]) for row in _bound(workspace, retried)] == [
        (None, "external")
    ]
    assert [(e["target"], e["callee"]) for e in _edges(workspace, retried)] == [(None, None)]
    workspace.close()


# OI-324 fix round 1, ruling R37: a subscript of a CLASS OBJECT is a type form
# (`__class_getitem__`, or the metaclass's `__getitem__`), never the instance's `__getitem__`.

_MODELS = (
    "from typing import Generic, TypeVar\n"
    "T = TypeVar('T')\n"
    "class User:\n"
    "    def save(self): ...\n"
    "class Repo(Generic[T]):\n"
    "    def __getitem__(self, k):\n"
    "        return k\n"
)
_GETITEM = _PREFIX + "app/models/Repo#__getitem__(sig_dd69782a)."


def test_a_subscripted_class_from_another_file_draws_no_edge_to_its_getitem(tmp_path: Path):
    """The reviewer's two-file repository: `class Users(Repo[User])`, `cast(Repo[User], y)`,
    an alias `R = Repo[User]`, `make(Repo[User])` and `models.Repo[User]`. The class body's
    `__getitem__` never runs for any of them; an instance's subscript still reaches it."""
    workspace = _resolved(
        tmp_path,
        {
            "models.py": _MODELS,
            "run.py": (
                "from typing import cast\n"
                "from app import models\n"
                "from app.models import Repo, User\n"
                "class Users(Repo[User]):\n"
                "    pass\n"
                "R = Repo[User]\n"
                "def make(t): ...\n"
                "def f(y):\n"
                "    make(Repo[User])\n"
                "    make(models.Repo[User])\n"
                "    return cast(Repo[User], y)\n"
                "def g():\n"
                "    return Repo()[0]\n"
            ),
        },
    )
    callers = {
        str(row["caller"]).removeprefix(_PREFIX)
        for row in workspace.query("call_edges")
        if row["callee"] == _GETITEM
    }
    assert callers == {"app/run#g(sig_dd69782a)."}
    subscripts = [
        row
        for row in workspace.query("call_sites")
        if row["name"] == "__getitem__" and str(row["caller"]).startswith(_PREFIX + "app/run#f")
    ]
    for row in subscripts:
        rows = _bound(workspace, (str(row["caller"]), int(str(row["ordinal"]))))
        assert [(b["owner"], b["reason"]) for b in rows] == [(None, "not_readable")]
        assert "a type form" in str(rows[0]["detail"])
    workspace.close()


def test_a_class_on_one_path_and_an_instance_on_another_is_decided_per_path(tmp_path: Path):
    workspace = _resolved(
        tmp_path,
        {
            "models.py": _MODELS,
            "run.py": (
                "from app.models import Repo\n"
                "def use(r):\n"
                "    return r[0]\n"
                "def f():\n"
                "    use(Repo)\n"
                "    use(Repo())\n"
            ),
        },
    )
    site = _site(workspace, "app/run#use(sig_dd69782a).", "__getitem__")
    rows = sorted(((row["owner"], row["reason"]) for row in _bound(workspace, site)), key=str)
    assert rows == [("app/models/Repo#", None), (None, "not_readable")]
    workspace.close()


# OI-324 fix round 2: a value whose type is written `type[X]` is the class, not an instance.

_COLOURS = (
    "import enum\n"
    "class Colour(enum.Enum):\n"
    "    RED = 1\n"
    "    def __iter__(self):\n"
    "        return iter(())\n"
)


def test_a_type_of_x_value_is_the_class_so_syntax_calls_reach_no_instance_method(
    tmp_path: Path,
):
    """`c: type[Repo]` (or `Type[Repo]`) holds the class: `c[0]` is a type form and
    `for m in enum_cls` runs the metaclass, so no edge reaches the class body's own
    `__getitem__` or `__iter__`. An explicit call through the class keeps its owner."""
    workspace = _resolved(
        tmp_path,
        {
            "models.py": _MODELS,
            "colours.py": _COLOURS,
            "run.py": (
                "from typing import Type\n"
                "from app.models import Repo\n"
                "from app.colours import Colour\n"
                "def typed(c: type[Repo], d: Type[Repo]):\n"
                "    c[0]\n"
                "    d[0]\n"
                "def each(enum_cls: type[Colour]):\n"
                "    for m in enum_cls:\n"
                "        pass\n"
                "def go():\n"
                "    typed(Repo, Repo)\n"
                "    each(Colour)\n"
            ),
        },
    )
    callees = {str(row["callee"]) for row in workspace.query("call_edges")}
    assert _GETITEM not in callees
    assert _PREFIX + "app/colours/Colour#__iter__(sig_dd69782a)." not in callees
    getitems = [
        row
        for row in workspace.query("call_sites")
        if row["name"] == "__getitem__" and str(row["caller"]).endswith("#typed(sig_dd69782a).")
    ]
    assert [row["owner"] for row in getitems] == [None, None]
    iterate = _site(workspace, "app/run#each(sig_dd69782a).", "__iter__")
    rows = _bound(workspace, iterate)
    assert [(row["owner"], row["reason"]) for row in rows] == [(None, "not_readable")]
    assert "metaclass" in str(rows[0]["detail"])
    for row in getitems:
        detail = _bound(workspace, (str(row["caller"]), int(str(row["ordinal"]))))[0]["detail"]
        assert "a type form" in str(detail)
    workspace.close()


def test_a_module_alias_of_a_class_is_the_class_too(tmp_path: Path):
    """`Alias = Repo` in a third file: `Alias` is the class, so `Alias[User]` is a type form
    of it."""
    workspace = _resolved(
        tmp_path,
        {
            "models.py": _MODELS,
            "aliases.py": "from app import models\nAlias = models.Repo\n",
            "run.py": (
                "from app.aliases import Alias\n"
                "from app.models import User\n"
                "def make(t): ...\n"
                "def f():\n"
                "    make(Alias[User])\n"
            ),
        },
    )
    site = _site(workspace, "app/run#f(sig_dd69782a).", "__class_getitem__")
    assert "app/models/Repo#__class_getitem__(sig_dd69782a)." in {
        str(row["target"])
        for row in workspace.query("call_edges")
        if (row["caller"], row["ordinal"]) == site
    }
    assert _GETITEM not in {str(row["callee"]) for row in workspace.query("call_edges")}
    workspace.close()


# OI-324 fix round 3 (ruling R37): calling a class object constructs it.

_SHAPES = (
    "class Repo:\n"
    "    def __init__(self):\n"
    "        self.n = 0\n"
    "    def __call__(self):\n"
    "        return 1\n"
    "    def go(self):\n"
    "        return 2\n"
    "    @classmethod\n"
    "    def make(cls):\n"
    "        return cls()\n"
    "class Special(Repo):\n"
    "    def __init__(self):\n"
    "        self.n = 1\n"
    "    def go(self):\n"
    "        return 3\n"
)
_REPO_INIT = _PREFIX + "app/shapes/Repo#<init>(sig_dd69782a)."
_SPECIAL_INIT = _PREFIX + "app/shapes/Special#<init>(sig_dd69782a)."
_REPO_CALL = _PREFIX + "app/shapes/Repo#__call__(sig_dd69782a)."


def _callees(workspace: DuckDbWorkspace, method: str) -> set[str]:
    return {
        str(row["callee"])
        for row in workspace.query("call_edges")
        if row["caller"] == _PREFIX + method
    }


def test_calling_a_class_object_constructs_it(tmp_path: Path):
    """`c()` with `c: type[Repo]`, `cls()` in a classmethod and `build(Repo)` calling its
    parameter all construct: an edge to the constructors, never to the instance's
    `__call__`. `cls()` may be called through a subclass: both constructors, `narrowed`.
    A plain `Repo()` is unchanged."""
    workspace = _resolved(
        tmp_path,
        {
            "shapes.py": _SHAPES,
            "run.py": (
                "from app.shapes import Repo\n"
                "def typed(c: type[Repo]):\n"
                "    return c()\n"
                "def build(c):\n"
                "    return c()\n"
                "def plain():\n"
                "    return Repo()\n"
                "def go():\n"
                "    build(Repo)\n"
                "    typed(Repo)\n"
            ),
        },
    )
    assert _callees(workspace, "app/run#typed(sig_dd69782a).") == {_REPO_INIT, _SPECIAL_INIT}
    assert _callees(workspace, "app/run#build(sig_dd69782a).") == {_REPO_INIT}
    assert _callees(workspace, "app/run#plain(sig_dd69782a).") == {_REPO_INIT}
    assert _callees(workspace, "app/shapes/Repo#make(sig_dd69782a).") == {
        _REPO_INIT,
        _SPECIAL_INIT,
    }
    assert _REPO_CALL not in {str(row["callee"]) for row in workspace.query("call_edges")}
    workspace.close()


def test_what_a_class_object_call_made_is_an_instance(tmp_path: Path):
    """`cls().go()` and `Repo.make().go()` are calls on an instance of the class (or of a
    subclass it was called through): `go` runs on `Repo` or `Special`, one row each."""
    workspace = _resolved(
        tmp_path,
        {
            "shapes.py": _SHAPES,
            "run.py": (
                "from app.shapes import Repo\n"
                "def f():\n"
                "    return Repo.make().go()\n"
                "def build(c):\n"
                "    return c().go()\n"
                "def g():\n"
                "    build(Repo)\n"
            ),
        },
    )
    made = _site(workspace, "app/run#f(sig_dd69782a).", "go")
    assert sorted(str(row["owner"]) for row in _bound(workspace, made)) == [
        "app/shapes/Repo#",
        "app/shapes/Special#",
    ]
    built = _site(workspace, "app/run#build(sig_dd69782a).", "go")
    assert [(row["owner"], row["resolution"]) for row in _bound(workspace, built)] == [
        ("app/shapes/Repo#", "resolved")
    ]
    workspace.close()


_ROUNDS = (
    "class A:\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "def f(a):\n"
    "    a.go()\n"
    "def g():\n"
    "    f(A())\n"
    "def h(b):\n"
    "    return b\n"
)


def _walked_parameter(tmp_path: Path):
    """The index of `_ROUNDS`, with `f`'s receiver walked once by the binder's reader, so
    `f`'s parameter has its upward paths shared on the index."""
    workspace = _resolved(tmp_path, {"m.py": _ROUNDS})
    index = value_index(workspace)
    site = index.calls.sites[_site(workspace, "app/m#f(sig_dd69782a).", "go")]
    producer_paths(index, site, RECEIVER, PRODUCER, shared="rounds")
    return index


def test_a_round_keeps_the_upward_paths_its_new_edges_cannot_change(tmp_path: Path):
    """A round that adds callers only to `h` cannot change what `f`'s parameter holds, so its
    paths upward are kept for the next round, not walked again."""
    index = _walked_parameter(tmp_path)
    kept = suffixes_kept(
        suffixes(index), frozenset({(READ_CALLERS, _PREFIX + "app/m#h(sig_dd69782a).")})
    ).held

    assert any(key[1][1] == _PREFIX + "app/m#f(sig_dd69782a)." for key in kept)


def test_a_round_walks_again_the_upward_paths_its_new_edges_can_change(tmp_path: Path):
    """A round that adds a caller of `f` changes what `f`'s parameter holds: its paths upward,
    and every path built on them, are dropped and walked again."""
    index = _walked_parameter(tmp_path)
    kept = suffixes_kept(
        suffixes(index), frozenset({(READ_CALLERS, _PREFIX + "app/m#f(sig_dd69782a).")})
    ).held

    assert suffixes(index).held
    assert not any(key[1][1] == _PREFIX + "app/m#f(sig_dd69782a)." for key in kept)


_CHAIN = (
    "class A:\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "def k(x):\n"
    "    x.go()\n"
    "def f(x):\n"
    "    k(x)\n"
    "def g():\n"
    "    f(A())\n"
)


def test_a_round_walks_again_a_path_built_on_one_its_new_edges_change(tmp_path: Path):
    """`k`'s parameter is read through `f`'s, two positions down: a round that adds a caller of
    `f` changes what `k`'s parameter holds, so `k`'s paths upward are dropped too, not only
    `f`'s. Each path carries the reads of every path it was built on."""
    workspace = _resolved(tmp_path, {"m.py": _CHAIN})
    index = value_index(workspace)
    site = index.calls.sites[_site(workspace, "app/m#k(sig_dd69782a).", "go")]
    producer_paths(index, site, RECEIVER, PRODUCER, shared="rounds")
    kept = suffixes_kept(
        suffixes(index), frozenset({(READ_CALLERS, _PREFIX + "app/m#f(sig_dd69782a).")})
    ).held

    assert any(key[1][1] == _PREFIX + "app/m#k(sig_dd69782a)." for key in suffixes(index).held)
    assert not any(key[1][1] == _PREFIX + "app/m#k(sig_dd69782a)." for key in kept)


_GETTER = (
    "class Cfg:\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "class Cfg2(Cfg):\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "class Cfg3(Cfg):\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "class Holder:\n"
    "    def __init__(self, cfg) -> None:\n"
    "        self.cfg = cfg\n"
    "    def get_cfg(self):\n"
    "        return self.cfg\n"
    "def helper(c):\n"
    "    c.go()\n"
    "def mid(x):\n"
    "    helper(x)\n"
    "class Svc:\n"
    "    def use(self, h: Holder) -> None:\n"
    "        mid(h.get_cfg())\n"
    "class Svc2:\n"
    "    def other(self, d) -> None:\n"
    "        helper(d)\n"
    "def make():\n"
    "    return Svc()\n"
    "def make2():\n"
    "    return Svc2()\n"
    "def main() -> None:\n"
    "    Svc().use(Holder(Cfg()))\n"
    "    make().use(Holder(Cfg3()))\n"
    "    make2().other(Cfg2())\n"
)


def test_a_kept_path_records_what_a_walk_inside_it_read(tmp_path: Path):
    """Task 8 re-review C1: whether the getter's object arrives from code not scanned is asked
    by a walk inside the walk, and what it read (the callers of `use`, which round 1 gives
    `make().use(...)`) is part of `mid`'s kept paths. So `helper`'s `c.go()` is every `Cfg`
    the code passes, round by round as when every site is walked whole."""
    workspace = _resolved(tmp_path, {"m.py": _GETTER})
    site = _site(workspace, "app/m#helper(sig_dd69782a).", "go")
    rounds = sorted({str(row["owner"]) for row in _bound(workspace, site)})
    bind_until_settled(Resolve(workspace), incremental=False)
    whole = sorted({str(row["owner"]) for row in _bound(workspace, site)})

    assert rounds == ["app/m/Cfg#", "app/m/Cfg2#", "app/m/Cfg3#"]
    assert rounds == whole


_SETTER = (
    "class Cfg:\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "class Cfg2(Cfg):\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "class Cfg3(Cfg):\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "class Holder:\n"
    "    def __init__(self) -> None:\n"
    "        self.cfg = Cfg()\n"
    "    def set_cfg(self, c) -> None:\n"
    "        self.cfg = c\n"
    "    def get_cfg(self):\n"
    "        return self.cfg\n"
    "def helper(c):\n"
    "    c.go()\n"
    "def mid1(x):\n"
    "    helper(x)\n"
    "def mid2(y):\n"
    "    helper(y)\n"
    "def use(h: Holder) -> None:\n"
    "    v = h.get_cfg()\n"
    "    mid1(v)\n"
    "    mid2(v)\n"
    "class Conf:\n"
    "    def conf(self, h: Holder) -> None:\n"
    "        h.set_cfg(Cfg3())\n"
    "def make():\n"
    "    return Conf()\n"
)
_OTHER = (
    "class Svc2:\n"
    "    def other(self, d) -> None:\n"
    "        helper(d)\n"
    "def make2():\n"
    "    return Svc2()\n"
)


def _helper_owners(tmp_path: Path, text: str, name: str = "go") -> list[tuple[object, ...]]:
    workspace = _resolved(tmp_path, {"m.py": text})
    site = _site(workspace, "app/m#helper(sig_dd69782a).", name)
    found = sorted({(row["owner"], row["resolution"]) for row in _bound(workspace, site)}, key=repr)
    workspace.close()
    return found


def test_a_second_position_asking_a_kept_answer_takes_its_reads_too(tmp_path: Path):
    """Task 8 re-review R3-1: `mid1` and `mid2` both read `h.get_cfg()`, and only the first to
    ask works out which setter calls were made on `h`. The second takes that answer kept for
    the walk, and must take what working it out read as well (`conf`'s calls, which round 1
    gives), or its upward paths are kept across round 2 and `Cfg3`, set only on `h2`, stays.
    `_resolved` checks the rounds against whole binding."""
    found = _helper_owners(
        tmp_path,
        _SETTER + _OTHER + "def main() -> None:\n"
        "    h = Holder()\n"
        "    h2 = Holder()\n"
        "    make().conf(h2)\n"
        "    use(h)\n"
        "    make2().other(Cfg2())\n",
    )

    assert [owner for owner, _ in found] == ["app/m/Cfg#", "app/m/Cfg2#"]


def test_a_site_whose_value_crossed_a_method_only_inside_an_object_walk_is_walked_again(
    tmp_path: Path,
):
    """Task 8 re-review round 3 (older than task 8): which setter calls were made on `h` is
    read by a walk inside the walk, through `conf`'s callers, which round 1 gives. The site
    depends on what that walk read, so round 2 walks it again: `Cfg` alone, resolved, as when
    every site is walked whole (`_resolved`), not round 1's `Cfg` and `Cfg3`."""
    found = _helper_owners(
        tmp_path,
        _SETTER + "def main() -> None:\n"
        "    h = Holder()\n"
        "    h2 = Holder()\n"
        "    make().conf(h2)\n"
        "    use(h)\n",
    )

    assert found == [("app/m/Cfg#", "resolved")]


def test_a_getter_value_from_a_later_rounds_caller_is_walked_again(tmp_path: Path):
    """Task 8 re-review Minor 1 (older than task 8): `use`'s only caller is bound in round 1,
    and the getter's object is read through it only inside an object walk. The site depends
    on that read, so it is walked again and gives `Cfg`, not `external`."""
    found = _helper_owners(
        tmp_path,
        "class Cfg:\n"
        "    def go(self) -> None:\n"
        "        pass\n"
        "class Holder:\n"
        "    def __init__(self, cfg) -> None:\n"
        "        self.cfg = cfg\n"
        "    def get_cfg(self):\n"
        "        return self.cfg\n"
        "def helper(c):\n"
        "    c.go()\n"
        "class Svc:\n"
        "    def use(self, h: Holder) -> None:\n"
        "        helper(h.get_cfg())\n"
        "def make():\n"
        "    return Svc()\n"
        "def main() -> None:\n"
        "    make().use(Holder(Cfg()))\n",
    )

    assert found == [("app/m/Cfg#", "resolved")]


# Task 8 re-review M4-1: each part of the call index a binding round changes, read by a walk,
# is recorded (`_Walk._depends`), so a round walks again what read it. One input per part a
# realistic program reaches; `_resolved` checks each against whole binding.


def test_a_setter_with_no_argument_called_on_an_object_a_round_binds_is_walked_again(
    tmp_path: Path,
):
    """`use_fast` takes no argument, so the call `box(h2).use_fast()` that round 1 binds adds
    no caller of a parameter: it changes only which calls `use_fast` has (`called_at`). Round
    1 counts its write as one on an unplaced object; round 2 places it on `h2`, never `h`. So
    `c.go()` is `Cfg` alone, resolved, not `Cfg` and `Cfg3`."""
    found = _helper_owners(
        tmp_path,
        "class Cfg:\n"
        "    def go(self) -> None:\n"
        "        pass\n"
        "class Cfg3(Cfg):\n"
        "    def go(self) -> None:\n"
        "        pass\n"
        "class Holder:\n"
        "    def __init__(self) -> None:\n"
        "        self.cfg = Cfg()\n"
        "    def use_fast(self) -> None:\n"
        "        self.cfg = Cfg3()\n"
        "    def get_cfg(self):\n"
        "        return self.cfg\n"
        "def box(x):\n"
        "    return x\n"
        "def helper(c):\n"
        "    c.go()\n"
        "def use(h: Holder) -> None:\n"
        "    v = h.get_cfg()\n"
        "    helper(v)\n"
        "def main() -> None:\n"
        "    h = Holder()\n"
        "    h2 = Holder()\n"
        "    box(h2).use_fast()\n"
        "    use(h)\n",
    )

    assert found == [("app/m/Cfg#", "resolved")]


def test_a_call_of_a_function_value_a_round_binds_returns_what_its_body_returns(
    tmp_path: Path,
):
    """`f()` calls the function `pick()` returns; round 1 binds the call to `get_repo`'s body
    (`callees`), and only then is its result what that body returns. `helper` read that
    call's callees in round 1, so round 2 walks it again: `Repo`, resolved."""
    found = _helper_owners(
        tmp_path,
        "class Repo:\n"
        "    def find(self) -> None:\n"
        "        pass\n"
        "def get_repo():\n"
        "    return Repo()\n"
        "def pick():\n"
        "    return get_repo\n"
        "def helper(c):\n"
        "    c.find()\n"
        "def main():\n"
        "    f = pick()\n"
        "    helper(f())\n",
        "find",
    )

    assert found == [("app/m/Repo#", "resolved")]


def test_a_value_from_a_cached_function_is_read_once_a_round_reaches_its_body(tmp_path: Path):
    """`get_p()` calls the `functools.cache` wrapper, a library `__call__`; the value models
    state it runs the function it wraps, so round 1 binds the call to `get_p`'s body (the
    call now `reached` one). Before, the value was from code not scanned (`external`); after,
    a body here was reached whose return the wrapper hands back, which the facts do not read
    (`not_readable`). `helper` read whether the call reached a body, so round 2 walks it
    again."""
    workspace = _resolved(
        tmp_path,
        {
            "m.py": "import functools\n"
            "class P:\n"
            "    def go(self) -> None:\n"
            "        pass\n"
            "@functools.cache\n"
            "def get_p():\n"
            "    return P()\n"
            "def helper(c):\n"
            "    c.go()\n"
            "def main() -> None:\n"
            "    helper(get_p())\n"
        },
        YamlCatalogSource(catalogs_dir()),
    )
    site = _site(workspace, "app/m#helper(sig_dd69782a).", "go")

    assert [(row["owner"], row["reason"]) for row in _bound(workspace, site)] == [
        (None, "not_readable")
    ]
    workspace.close()


# `KINDS` is handed to `keep`, which changes it, only once round 1 binds `r`; `main` reads it
# through `pick`, which changes nothing.
_LIST_CHANGED_LATER = (
    "class Cfg:\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "class Other:\n"
    "    def go(self) -> None:\n"
    "        pass\n"
    "KINDS = [Cfg()]\n"
    "class Keeper:\n"
    "    def keep(self, v):\n"
    "        v.append(Other())\n"
    "def make():\n"
    "    return Keeper()\n"
    "def pick(v):\n"
    "    return v\n"
    "def setup() -> None:\n"
    "    r = make()\n"
    "    r.keep(KINDS)\n"
    "def main() -> None:\n"
    "    x = pick(KINDS)\n"
    "    x.go()\n"
)


def test_a_list_changed_by_a_call_bound_later_is_not_known(tmp_path: Path):
    """`r.keep(KINDS)` has no owner until round 1 binds `r`, and only then does the call reach
    `keep`, which changes the list it is handed (`v.append(Other())`, OI-510). Round 1 read
    `KINDS` as a list nothing changes; the walk records that read (`READ_LISTS`), and round 2
    finds the list changed, so it walks `x.go()` again: `escapes`, as walking every site whole
    gives (`_resolved`), not round 1's answer."""
    workspace = _resolved(tmp_path, {"m.py": _LIST_CHANGED_LATER})
    site = _site(workspace, "app/m#main(sig_dd69782a).", "go")

    assert [(row["owner"], row["reason"]) for row in _bound(workspace, site)] == [(None, "escapes")]
    workspace.close()


def test_a_round_builds_the_changed_lists_once(tmp_path: Path):
    """The round compares the lists a call changes, old with new, on the next round's index,
    and that round reads the same table: one build for each round's index."""
    built: list[int] = []
    changed_lists = writes.changed_lists

    def counted(index: ValueIndex) -> frozenset[str]:
        built.append(1)
        return changed_lists(index)

    workspace = DuckDbWorkspace(tmp_path / "w.duckdb")
    workspace.load_facts(_facts(tmp_path, {"m.py": _LIST_CHANGED_LATER}))
    workspace.derive("bound_receivers_reset")
    record_return_flows(workspace)
    record_call_edges(workspace)
    with patch.object(writes, "changed_lists", counted):
        counts = bind_until_settled(Resolve(workspace))
    workspace.close()

    assert len(counts) == 2
    assert len(built) == len(counts)


def _fold_names() -> set[str]:
    """Every name of a fold in the resolve package: what a `fold` builds and carries with, and
    each function that hands one on (`unscanned`, `suffixes`)."""
    found: set[str] = set()
    for path in Path(base.__file__).parent.parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and ast.unparse(node.func).endswith(".fold"):
                found |= {one.id for one in node.args if isinstance(one, ast.Name)}
                found |= {one.value.id for one in node.keywords if isinstance(one.value, ast.Name)}
            if isinstance(node, ast.FunctionDef) and any(
                isinstance(one, ast.Return)
                and isinstance(one.value, ast.Call)
                and ast.unparse(one.value.func).endswith(".fold")
                for one in node.body
            ):
                found.add(node.name)
    return found


def test_a_round_names_no_table():
    """A round of the binding gives the index its new call edges, and the index decides what
    each table does: a fold of the `Code` stays, a fold of the index is built again, one with
    `carried` is carried (`ValueIndex.after_round`). So the module that runs the rounds names
    no table, and a table added to the walk is never a line here too."""
    names = _fold_names()
    tree = ast.parse(Path(receiver_binding.__file__).read_text(encoding="utf-8"))
    named = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} | {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }

    assert {"changed_lists", "suffixes", "suffixes_kept", "unscanned"} <= names
    assert sorted(named & names) == []


_CLASS_OBJECT_MODELS = (
    "class Model:\n"
    "    @classmethod\n    def create(cls):\n        return cls()\n"
    "class Other:\n"
    "    @classmethod\n    def create(cls):\n        return cls()\n"
)


def _answers(workspace: DuckDbWorkspace, caller: str, name: str) -> list[tuple[object, ...]]:
    site = _site(workspace, caller, name)
    return sorted(
        (str(row["owner"]).replace(_PREFIX, ""), row["evidence"], row["reason"])
        for row in _bound(workspace, site)
    )


def test_a_class_object_declaration_binds_the_class_it_holds(tmp_path: Path):
    """`type[Model]` written on a constructor parameter, a return the walk cannot read, an
    `Optional[...] = None` parameter and a class-body field is read as `Model` (R15), as it
    was read before the facts kept the form."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _CLASS_OBJECT_MODELS + "import json\n"
            "def pick() -> type[Model]:\n    return json.loads('x')\n",
            "b.py": (
                "from typing import Optional\n"
                "from app.a import Model, pick\n"
                "class Holder:\n"
                "    kind: type[Model]\n"
                "    def __init__(self, model: type[Model], c: Optional[type[Model]] = None):\n"
                "        self.model = model\n"
                "        self.c = c\n"
                "    def by_param(self):\n        self.model.create()\n"
                "    def by_optional(self):\n        self.c.create()\n"
                "    def by_field(self):\n        self.kind.create()\n"
                "def by_return():\n    pick().create()\n"
            ),
        },
    )
    model = "app/a/Model#"
    for caller in ("by_param", "by_optional", "by_field"):
        rows = _answers(workspace, f"app/b/Holder#{caller}(sig_dd69782a).", "create")
        assert [(owner, ev) for owner, ev, _ in rows] == [(model, "declared")], caller
    rows = _answers(workspace, "app/b#by_return(sig_dd69782a).", "create")
    assert [owner for owner, _, _ in rows] == [model]
    workspace.close()


def test_a_union_of_class_objects_binds_each_class_and_its_call_constructs(tmp_path: Path):
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _CLASS_OBJECT_MODELS,
            "b.py": (
                "from app.a import Model, Other\n"
                "class Holder:\n"
                "    def __init__(self, c: type[Model] | type[Other]):\n        self.c = c\n"
                "    def go(self):\n        self.c.create()\n"
                "def f(c: type[Model] | type[Other]):\n    c.create()\n    c()\n"
            ),
        },
    )
    owners = {"app/a/Model#", "app/a/Other#"}
    for caller in ("app/b/Holder#go(sig_dd69782a).", "app/b#f(sig_dd69782a)."):
        rows = _answers(workspace, caller, "create")
        assert {owner for owner, _, _ in rows} == owners, caller
    site = _site(workspace, "app/b#f(sig_dd69782a).", "<init>")
    assert {row["owner"].replace(_PREFIX, "") for row in _bound(workspace, site)} == owners
    workspace.close()


def _stubs_last(tmp_path: Path, files: dict[str, str]) -> DuckDbWorkspace:
    """`files` resolved with every `@overload` stub's row loaded after its implementation's.
    Source in file order gives the stubs first, and the rows of one symbol came back from
    the workspace in either order (ruling R29), so the test builds the bad order itself."""
    facts = _facts(tmp_path, files)
    for path in (facts / "app").glob("*.jsonl"):
        lines = path.read_text(encoding="utf-8").splitlines()
        stubs = [
            line
            for line in lines
            if json.loads(line).get("kind") == "symbol"
            and (json.loads(line).get("modifiers") or {}).get("abstract")
        ]
        rest = [line for line in lines if line not in stubs]
        path.write_text("\n".join(rest + stubs) + "\n", encoding="utf-8")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    resolve(workspace, facts, _NoCatalogs(), set())
    return workspace


def test_an_implemented_symbols_parameters_come_from_its_implementation(tmp_path: Path):
    """Ruling R29 (HA `handle_sending_exception`): `@handle(poll=True)` leaves `_func` to its
    default, which the implementation writes `None`, so `handle` gives `decorator`. The
    second overload's position 0 is `poll` with the default `False`; read from it, `_func is
    None` is false. The `@overload` stubs are for type checkers and Python runs the
    implementation, so they give no parameters or defaults, whatever order their rows come in.
    The same for a constructor's overloads."""
    workspace = _stubs_last(
        tmp_path,
        {
            "a.py": "from typing import overload\n"
            "@overload\n"
            "def handle(_func: object, /) -> object: ...\n"
            "@overload\n"
            "def handle(*, poll: bool = False) -> object: ...\n"
            "def handle(_func=None, *, poll=False):\n"
            "    def decorator(func):\n"
            "        def wrapper(*args):\n"
            "            return func(*args)\n"
            "        return wrapper\n"
            "    if _func is None:\n"
            "        return decorator\n"
            "    return decorator(_func)\n"
            "class Mower:\n"
            "    @overload\n"
            "    def __init__(self, *, mode: str = 'x') -> None: ...\n"
            "    @overload\n"
            "    def __init__(self, f: object) -> None: ...\n"
            "    def __init__(self, f=None, *, mode='x'):\n"
            "        self.f = f\n"
            "    @handle(poll=True)\n"
            "    def start(self):\n"
            "        return None\n"
        },
    )
    targets = [
        str(row["target"])
        for row in workspace.query("call_edges")
        if row["caller"] == _PREFIX + "app/a/Mower#<clinit>(sig_dd69782a)."
        and not str(row["target"]).startswith("typing#overload(")
    ]
    assert sorted(targets) == [
        "app/a#handle$decorator(sig_dd69782a).",
        "app/a#handle(sig_dd69782a).",
    ]
    index = value_index(workspace)
    init = next(s for s in index.declared.call_parameters if "app/a/Mower#<init>(" in s)
    assert [name for name, _ in index.declared.call_parameters[init]] == ["f", "mode"]
    assert parameter_values(index.code)[(init, 0)].default["kind"] == "null"
    workspace.close()


def test_an_implemented_symbols_union_parameter_comes_from_its_implementation(tmp_path: Path):
    """Ruling R29: the union a parameter is written with is the implementation's, never an
    `@overload` stub's, whatever order their rows come in."""
    workspace = _stubs_last(
        tmp_path,
        {
            "a.py": _A + "class Pool:\n    def get(self, url):\n        return url\n",
            "b.py": "from typing import overload\n"
            "from app.a import Session, Client, Pool\n"
            "@overload\n"
            "def u(s: Session | Client) -> None: ...\n"
            "@overload\n"
            "def u(s: Session | Client, n: int) -> None: ...\n"
            "def u(s: Session | Client | Pool, n=0):\n    s.get('/')\n",
        },
    )
    rows = _bound(workspace, _site(workspace, "app/b#u(sig_dd69782a).", "get"))
    assert sorted(str(row["owner"]) for row in rows) == [_CLIENT, "app/a/Pool#", _SESSION]
    workspace.close()


def _owners_at(workspace: DuckDbWorkspace, method: str, name: str) -> list[str]:
    return sorted(str(row["owner"]) for row in _bound(workspace, _site(workspace, method, name)))


def test_a_parameter_the_implementation_writes_no_type_for_has_its_stubs_union(tmp_path: Path):
    """Ruling R30: where the implementation writes no type for a parameter, or only a type
    variable, its type is the union of what the `@overload` stubs write for the parameter of
    that name; a stub that writes a type variable adds nothing. A keyword-only parameter at
    position 0 of a stub is not position 0 of the implementation: the name places it."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from typing import overload\n"
            "from app.a import Session, Client\n"
            "@overload\ndef u(s: Session) -> None: ...\n"
            "@overload\ndef u(s: Client, n: int) -> None: ...\n"
            "@overload\ndef u[T](s: T, n: int, m: int) -> T: ...\n"
            "def u(s, n=0, m=0):\n    s.get('/')\n"
            "@overload\ndef h(_func: Client, /) -> None: ...\n"
            "@overload\ndef h(*, s: Session) -> None: ...\n"
            "def h(_func=None, *, s=None):\n    _func.get('/')\n    s.get('/')\n",
        },
    )
    assert _owners_at(workspace, "app/b#u(sig_dd69782a).", "get") == [_CLIENT, _SESSION]
    caller = _PREFIX + "app/b#h(sig_dd69782a)."
    calls = sorted(
        (int(str(row["ordinal"])), str(row["owner"]))
        for row in workspace.query("bound_receivers")
        if row["caller"] == caller and row["owner"] is not None
    )
    assert [owner for _, owner in calls] == [_CLIENT, _SESSION]
    workspace.close()


def test_a_union_of_class_objects_constructs_each_class(tmp_path: Path):
    """A fix U5 kept (U6's union reading): a parameter written `type[A] | type[B | C]` holds the classes A, B and C
    (nested unions flattened), so calling it constructs each one, never `__call__` on an
    object and never `typing/Union#`. The stubs' union of weblate's
    `add_ghost_translations` (R30) is this shape."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class A:\n    def __init__(self, x):\n        self.x = x\n"
            "class B:\n    def __init__(self, x):\n        self.x = x\n"
            "class C:\n    def __init__(self, x):\n        self.x = x\n"
            "def make(generator: type[A] | type[B | C]):\n    return generator(1)\n"
            "from typing import overload\n"
            "@overload\ndef stubbed(generator: type[A]) -> None: ...\n"
            "@overload\ndef stubbed(generator: type[B | C]) -> None: ...\n"
            "def stubbed(generator):\n    return generator(1)\n",
        },
    )
    for method in ("make", "stubbed"):
        caller = _PREFIX + f"app/a#{method}(sig_dd69782a)."
        targets = sorted(
            str(row["target"]) for row in workspace.query("call_edges") if row["caller"] == caller
        )
        assert targets == [
            "app/a/A#<init>(sig_dd69782a).",
            "app/a/B#<init>(sig_dd69782a).",
            "app/a/C#<init>(sig_dd69782a).",
        ], method
    workspace.close()


def test_a_call_under_an_isinstance_test_of_several_classes_names_them(tmp_path: Path):
    """U6: `data: Mapping | DeviceInfo | ChildDeviceInfo` tested `isinstance(data, DeviceInfo
    | ChildDeviceInfo)` (HA `async_redact_data`): the call under the test names the two
    tested classes, never the third member of the written union. The tuple form is the
    same; after the test, the written union holds again."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": _A + "class Pool:\n    def get(self, url):\n        return url\n",
            "b.py": "from app.a import Session, Client, Pool\n"
            "def bar(s: Session | Client | Pool):\n"
            "    if isinstance(s, Session | Client):\n        s.get('/')\n"
            "def tup(s: Session | Client | Pool):\n"
            "    if isinstance(s, (Session, Client)):\n        s.get('/')\n"
            "    s.get('/')\n",
        },
    )
    for method in ("app/b#bar(sig_dd69782a).", "app/b#tup(sig_dd69782a)."):
        site = _site_at(workspace, method, "get", 0)
        assert sorted(str(row["owner"]) for row in _bound(workspace, site)) == [
            _CLIENT,
            _SESSION,
        ], method
    after = _site_at(workspace, "app/b#tup(sig_dd69782a).", "get", 1)
    assert sorted(str(row["owner"]) for row in _bound(workspace, after)) == [
        _CLIENT,
        "app/a/Pool#",
        _SESSION,
    ]
    workspace.close()


def _site_at(workspace: DuckDbWorkspace, method: str, name: str, which: int) -> tuple[str, int]:
    """The `which`-th call named `name` in `method`, in written order."""
    found = sorted(
        int(str(row["ordinal"]))
        for row in workspace.query("call_sites")
        if row["caller"] == _PREFIX + method and row["name"] == name
    )
    return (_PREFIX + method, found[which])


def test_a_union_of_one_class_written_twice_is_the_written_class(tmp_path: Path):
    """`users: Iterable[int] | Iterable[str]` (zulip's `send_event_rollback_unsafe`): two
    written members, one class. A call on it binds that class, as before the members carried
    their class-object mark, never what a caller passes."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "from typing import Iterable\n"
            "class Odd:\n    def __iter__(self):\n        return iter(())\n"
            "def f(users: Iterable[int] | Iterable[str]):\n"
            "    for u in users:\n        pass\n"
            "def g():\n    f(Odd())\n",
        },
    )
    site = _site(workspace, "app/a#f(sig_dd69782a).", "__iter__")
    assert sorted(str(row["owner"]) for row in _bound(workspace, site)) == ["typing/Iterable#"]
    workspace.close()


def test_a_class_an_exact_type_test_ruled_out_comes_back_where_a_subclass_exists(
    tmp_path: Path,
):
    """U7 (R34): past `if type(x) is Base: return`, a `Sub` of `Base` passed the test false,
    so `Base` (with its overrides) stays beside `Other`; a class with no subclass (`Lone`) is
    ruled out (HA `Recorder._process_one_task_or_event_or_recover`, `Event`)."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class Base:\n    def get(self, url):\n        return url\n"
            "class Sub(Base):\n    def get(self, url):\n        return url\n"
            "class Lone:\n    def get(self, url):\n        return url\n"
            "class Other:\n    def get(self, url):\n        return url\n"
            "def f(x: Base | Other):\n    if type(x) is Base:\n        return\n    x.get('/')\n"
            "def g(x: Lone | Other):\n    if type(x) is Lone:\n        return\n    x.get('/')\n",
        },
    )
    assert _owners_at(workspace, "app/a#f(sig_dd69782a).", "get") == [
        "app/a/Base#",
        "app/a/Other#",
    ]
    assert _owners_at(workspace, "app/a#g(sig_dd69782a).", "get") == ["app/a/Other#"]
    workspace.close()


def test_a_call_no_object_reaches_says_so(tmp_path: Path):
    """Where the tests before a call rule out each class its receiver can be, no path reaches
    it: the site has a row that says why it has no target."""
    workspace = _resolved(
        tmp_path,
        {
            "a.py": "class One:\n    def go(self): ...\n"
            "def make():\n    return One()\n"
            "def f():\n    one = make()\n    if isinstance(one, One):\n        return\n"
            "    one.go()\n",
        },
    )
    sites = {
        (row["caller"], row["ordinal"])
        for row in workspace.query("call_sites")
        if row["name"] == "go"
    }
    assert [
        (row["owner"], row["resolution"], row["reason"], row["detail"])
        for row in workspace.query("bound_receivers")
        if (row["caller"], row["ordinal"]) in sites
    ] == [
        (
            None,
            "unresolved",
            "not_readable",
            (
                "no object reaches the receiver of go: "
                "the tests before the call rule out each class it can be"
            ),
        )
    ]
    workspace.close()


_PLATFORM = """
from collections.abc import Iterator
class One:
    def go(self): ...
class Two:
    def go(self): ...
class Feed(Iterator[Two]):
    def __next__(self) -> Two:
        return Two()
class Sized(dict[str, One]):
    def __setitem__(self, key: str, value: One) -> None: ...
ONES: tuple[One, ...] = (One(), One())
def loop():
    for one in ONES:
        one.go()
def fill(held: dict[str, One]):
    held["a"] = One()
def own(feed: Feed):
    next_one = feed.__next__()
    next_one.go()
"""


@pytest.mark.parametrize(
    ("caller", "name", "callees"),
    [
        # `tuple.__iter__` makes the iterator, so the module's one iterator is not what runs.
        ("loop", "__next__", [None]),
        ("loop", "go", ["app/a/One#go"]),
        ("fill", "__setitem__", ["builtins/dict#__setitem__"]),
        # A call through the module's own class still runs its method.
        ("own", "__next__", ["app/a/Feed#__next__"]),
        ("own", "go", ["app/a/Two#go"]),
    ],
)
def test_a_call_through_a_platform_type_does_not_list_the_modules_overrides(
    tmp_path: Path, caller: str, name: str, callees: list[str | None]
):
    """The platform's types are read as signatures, never as code, so which class made the
    object is not known: the call ends at the type it names, as it does on the JVM (OI-17)."""
    workspace = _resolved(tmp_path, {"a.py": _PLATFORM})
    edges = _edges(workspace, _site(workspace, f"app/a#{caller}(sig_dd69782a).", name))
    workspace.close()
    assert [
        None if row["callee"] is None else bare_descriptor(str(row["callee"])).split("(")[0]
        for row in edges
    ] == callees
    assert {str(row["resolution"]) for row in edges} == {"resolved"}


_NAMED_CLASS = {
    "a.py": """
class Base:
    def __init__(self): ...
    def go(self): ...
    @classmethod
    def make(cls): ...
class Sub(Base):
    def __init__(self): ...
    def go(self): ...
    @classmethod
    def make(cls): ...
""",
    "b.py": """
from app.a import Base, Sub
class Mine(Base):
    def __init__(self):
        Base.__init__(self)
    def go(self):
        Base.go(self)
def named():
    Base.make()
def held():
    kept = Base
    kept.make()
def given(kind: type[Base]):
    kind.make()
def either(held):
    held.go()
def calls():
    either(Base)
    either(Base())
""",
}


@pytest.mark.parametrize(
    ("caller", "name", "callees"),
    [
        ("Mine#<init>", "<init>", ["Base#<init>"]),
        ("Mine#go", "go", ["Base#go"]),
        ("#named", "make", ["Base#make"]),
        ("#held", "make", ["Base#make"]),
        # A `type[Base]` can be any class below it, and an object of `Base` too.
        ("#given", "make", ["Base#make", "Sub#make"]),
        ("#either", "go", ["Base#go", "Sub#go", "Mine#go"]),
    ],
)
def test_a_method_called_on_a_named_class_runs_that_classs_own(
    tmp_path: Path, caller: str, name: str, callees: list[str]
):
    """`Base.go(self)` names the class whose `go` runs, as a static call does: no override."""
    workspace = _resolved(tmp_path, _NAMED_CLASS)
    prefix = "app/b" if caller.startswith("#") else "app/b/"
    edges = _edges(workspace, _site(workspace, f"{prefix}{caller}(sig_dd69782a).", name))
    workspace.close()
    found = [bare_descriptor(str(row["callee"])).split("(")[0].split("/")[-1] for row in edges]
    assert sorted(found) == sorted(callees)
    # A method that hands `self` to its parent's calls it as `super()` does.
    kind = "special" if caller.startswith("Mine") else "virtual"
    assert {row["invoke_kind"] for row in edges} == {kind}


def test_an_attribute_changed_by_a_method_many_classes_write_is_read_once_per_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """`self.held = self.change(self.held)`, `change` written in six classes below: the body of
    `change` is left where its parameter is the argument at the call, so what was changed before
    is read once for each class, not once for each order of them (34,125 computes)."""
    computes = [0]
    compute = core.Walk._compute

    def counted(self, position, trail, frames):  # type: ignore[no-untyped-def]
        computes[0] += 1
        return compute(self, position, trail, frames)

    monkeypatch.setattr(core.Walk, "_compute", counted)
    change = "    def change(self, held):\n        return held\n"
    hub = (
        "class One:\n    def go(self): ...\n"
        "class Hub:\n    def __init__(self, held=None):\n        self.held = held\n"
        "    def save(self):\n        self.held = self.change(self.held)\n        self.held.go()\n"
        f"{change}"
    )
    below = "".join(f"class Low{one}(Hub):\n{change}" for one in range(6))
    files = {"a.py": f"{hub}{below}def run():\n    Hub(One()).save()\n"}
    workspace = _resolved(tmp_path, files)
    site = _site(workspace, "app/a/Hub#save(sig_dd69782a).", "go")
    targets = {str(row["target"]).split("#")[0] for row in _edges(workspace, site)}
    workspace.close()
    assert targets == {"app/a/One"}
    assert computes[0] < 200
