"""The value walk's cost on a strongly-connected region of values.

A ring of classes, each in its own file, passes one dict to the next class's methods, and
the last class calls back into the first. The positions form one strongly-connected region.
A walk that keeps no answer resting on a position still being worked out (`_Walk._guarded`)
recomputes per path inside a region. Measured 2026-11-20 on the code before the fix,
classes=8 and calls_per_method=3: more than 2_000_000 computes (the ceiling below stops
it after about 9 s; the true count is far larger). After the fix, which keeps such answers
for an asker that would work them out the same (`value_index.Kept`): 139 computes. The question
is a Flask route whose path is parameter `d` of the first class's method, so the walk goes
up through the ring's callers.
"""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from indexes import index_of

import fixture_python
from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot
from sextant.application.ports.scanner import ScanRequest
from sextant.application.resolve.base.value_index import Answer
from sextant.application.resolve.passes.pipeline import resolve
from sextant.application.resolve.values import core, terms
from sextant.domain.factfile import write_fact_file
from sextant.domain.facts import Document, ModuleFact
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.ingress.extract.python.scanner import PythonScanner
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

_CEILING = 2_000_000
# The distributions `fixtures/orders-flask` locks. A Flask route is the question that sends the
# walk into the ring: its path is what the ring returns.
_LOCKED = {"flask": "3.1.3", "werkzeug": "3.1.9"}


@pytest.fixture(scope="module")
def libraries() -> tuple[LibraryRoot, ...]:
    root = FIXTURES / "orders-flask"
    fixture_python.synced(root, offline=True)
    (site,) = (root / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED.items())


def make_ring_module(tmp_path: Path, classes: int, calls_per_method: int) -> Path:
    """A package of `classes` files. Class `k` has `calls_per_method` methods; each passes its
    dict to every method of class `k + 1` (the last wraps to the first), keeps it on `self`
    and returns what the next class returns."""
    package = tmp_path / "src" / "ring"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for k in range(classes):
        following = (k + 1) % classes
        lines = [f"from ring.c{following} import C{following}"]
        lines += ["from ring.app import app"] * (k == 0)
        lines += ["", "", f"class C{k}:"]
        lines += [
            "    def __init__(self):",
            f"        self.next = C{following}()",
            "        self.data = {}",
            "",
        ]
        for i in range(calls_per_method):
            lines.append(f"    def m{i}(self, d):")
            lines.append("        self.data = d")
            if k == 0 and i == 0:
                lines.append("        app.route(d['p'])(self.m0)")
            for j in range(calls_per_method):
                lines.append(f"        d = self.next.m{j}(self.data)")
            lines += ["        return d", ""]
        (package / f"c{k}.py").write_text("\n".join(lines), encoding="utf-8")
    (package / "app.py").write_text(
        "from flask import Flask\n\napp = Flask(__name__)\n", encoding="utf-8"
    )
    (package / "main.py").write_text(
        "from ring.c0 import C0\n\nC0().m0({'p': '/x'})\n", encoding="utf-8"
    )
    return tmp_path / "src"


def count_computes(monkeypatch: pytest.MonkeyPatch) -> Callable[[], int]:
    """Count every position compute (`_Walk._guarded`); raise past the ceiling so a walk that
    explodes fails in seconds."""
    seen = [0]
    guarded = core.Walk._guarded

    def counted(self, position, trail, frames):  # type: ignore[no-untyped-def]
        seen[0] += 1
        if seen[0] > _CEILING:
            raise AssertionError(f"walk exceeded {_CEILING} computes")
        return guarded(self, position, trail, frames)

    monkeypatch.setattr(core.Walk, "_guarded", counted)
    return lambda: seen[0]


def analyze(source: Path, libraries: tuple[LibraryRoot, ...]) -> None:
    facts = source.parent / "facts"
    PythonScanner().scan(
        ScanRequest(
            module_id="ring",
            coordinates="ring",
            version="1",
            classes_dir=source,
            out_dir=facts,
            dependency_archives=libraries,
        )
    )
    module = Document(
        document_id="module",
        relative_path="pyproject.toml",
        module_id="ring",
        language="python",
        sextant_version="0",
        fact_schema_version="0",
        scanner_id="module",
        content_hash="sha256:none",
        origin_entry="ring",
        origin_tier="module_output",
        redaction_set_hash="sha256:none",
    )
    write_fact_file(
        facts / "module.jsonl",
        module,
        [
            ModuleFact(
                document_id="module",
                module_id="ring",
                module_kind="pyproject",
                languages=["python"],
                source_roots=["src"],
                output_dirs=["src"],
                lookup="c3",
                dependency_coordinates=list(_LOCKED),
                dependency_versions=dict(_LOCKED),
            )
        ],
    )
    resolve(
        DuckDbWorkspace(source.parent / "ws.duckdb"),
        facts,
        YamlCatalogSource(catalogs_dir()),
        PythonScanner().capabilities(),
    )


def test_cycle_region_cost_is_bounded(tmp_path, monkeypatch, libraries):
    module = make_ring_module(tmp_path, classes=8, calls_per_method=3)
    computes = count_computes(monkeypatch)
    analyze(module, libraries)
    assert computes() < 50_000


def rows_of(source: Path) -> list[tuple]:
    import duckdb

    con = duckdb.connect(str(source.parent / "ws.duckdb"))
    try:
        tables = [t for (t,) in con.execute("show tables").fetchall()]
        return [
            (t, sorted(map(repr, con.execute(f"select * from {t}").fetchall())))
            for t in sorted(tables)
        ]
    finally:
        con.close()


def sites_not_enumerated(source: Path) -> int:
    """The call sites a path of whose receiver ends `non_enumerable`, each counted once."""
    import duckdb

    con = duckdb.connect(str(source.parent / "ws.duckdb"))
    try:
        found = con.execute(
            "select count(distinct (caller, ordinal)) from bound_receivers "
            "where reason = 'non_enumerable'"
        ).fetchone()
        assert found is not None
        return int(found[0])
    finally:
        con.close()


def test_budget_exhaustion_is_an_honest_unresolved(tmp_path, monkeypatch, libraries):
    module = make_ring_module(tmp_path / "real", classes=3, calls_per_method=1)
    analyze(module, libraries)
    assert sites_not_enumerated(module) == 0
    monkeypatch.setattr(core, "WALK_BUDGET", 5)
    module = make_ring_module(tmp_path / "cut", classes=3, calls_per_method=1)
    analyze(module, libraries)
    assert sites_not_enumerated(module) > 0


def test_a_cut_answer_is_not_reused_by_another_root(monkeypatch):
    """Roots A and B share position P. A's budget runs out inside P; B, with a fresh budget,
    must get what a run of B alone gets."""
    monkeypatch.setattr(core, "WALK_BUDGET", 5)
    edges = {"A": ["x1", "P"], "B": ["P"], "P": ["y1", "y2", "S"]}

    def fresh() -> core.Walk:
        walk = core.Walk(
            index_of(),
            deps=[],
        )

        def compute(position, trail, frames):  # type: ignore[no-untyped-def]
            found = []
            for child in edges.get(position[1], []):
                found.extend(walk.resolve((terms.SLOT, child, 0, 0), (), ()))
            if position[1] == "S":
                found.append(((), Answer(kind="literal", value="S")))
            return tuple(found)

        walk._compute = compute  # type: ignore[method-assign]
        return walk

    def ask(walk: core.Walk, root: str) -> list[str]:
        walk.computes = 0
        return [a.value or a.reason for _, a in walk.resolve((terms.SLOT, root, 0, 0), (), ())]

    alone = ask(fresh(), "B")
    shared = fresh()
    assert "non_enumerable" in ask(shared, "A")
    assert ask(shared, "B") == alone == ["S"]


def test_a_region_larger_than_the_budget_is_worked_out_once(monkeypatch):
    """Position P alone needs more than the budget: each root that asks it gets the answer the
    first one got, and does not spend the budget again."""
    monkeypatch.setattr(core, "WALK_BUDGET", 200)
    walk = core.Walk(index_of(), deps=[])
    made = [0]

    def compute(position, trail, frames):  # type: ignore[no-untyped-def]
        made[0] += 1
        name, at = position[1], position[2]
        if name != "P":
            return walk.resolve((terms.SLOT, "P", 0, 0), (), ())
        for child in range(300) if at == 0 else ():
            walk.resolve((terms.SLOT, "P", child + 1, 0), (), ())
        return (((), Answer(kind="literal", value="S")),)

    walk._compute = compute  # type: ignore[method-assign]
    answers = []
    for root in ("A", "B"):
        walk.computes = 0
        answers.append(walk.resolve((terms.SLOT, root, 0, 0), (), ()))
    assert answers[0] == answers[1]
    assert made[0] <= core.WALK_BUDGET + 1


def test_budget_is_deterministic(tmp_path, monkeypatch, libraries):
    monkeypatch.setattr(core, "WALK_BUDGET", 20)
    runs = []
    for _ in range(2):
        shutil.rmtree(tmp_path, ignore_errors=True)
        tmp_path.mkdir()
        module = make_ring_module(tmp_path, classes=8, calls_per_method=3)
        analyze(module, libraries)
        runs.append(rows_of(module))
    assert runs[0] == runs[1]


def test_depth_cap_is_an_honest_unresolved(tmp_path, monkeypatch, libraries):
    monkeypatch.setattr(core, "DEPTH_CAP", 3)
    module = make_ring_module(tmp_path, classes=8, calls_per_method=1)
    analyze(module, libraries)
    assert "non_enumerable" in repr(rows_of(module))


def make_chain_module(tmp_path: Path, length: int) -> Path:
    """A route whose path is a parameter `p` handed first through `length` helpers, each
    handing it to the next: a window chain `length` bodies deep (R24)."""
    package = tmp_path / "src" / "ring"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    lines = ["from flask import Flask", "", "app = Flask(__name__)", ""]
    for k in range(length):
        lines += [f"def h{k}(o):", f"    h{k + 1}(o)", ""]
    lines += [f"def h{length}(o):", "    return None", ""]
    lines += ["def view():", "    return 'x'", ""]
    lines += ["def register(p):", "    h0(p)", "    app.route(p)(view)", ""]
    lines += ["register('/x')", ""]
    (package / "app.py").write_text("\n".join(lines), encoding="utf-8")
    return tmp_path / "src"


def test_a_window_chain_past_the_depth_cap_is_an_honest_unresolved(tmp_path, libraries):
    """R24. The window of `p` reads each helper it is handed to, and each helper's hand-off
    to the next: one window level per helper. The levels count in `DEPTH_CAP` as positions
    do, so a chain deeper than the stack leaves the path unresolved (`non_enumerable`, the
    test below), never `RecursionError` failing the module."""
    short = make_chain_module(tmp_path / "short", length=3)
    analyze(short, libraries)
    assert endpoint_paths(short) == [("/x", "resolved")]
    deep = make_chain_module(tmp_path / "deep", length=core.DEPTH_CAP + 120)
    analyze(deep, libraries)
    assert endpoint_paths(deep) == [(None, "unresolved")]


def endpoint_paths(source: Path) -> list[tuple]:
    import duckdb

    con = duckdb.connect(str(source.parent / "ws.duckdb"))
    try:
        return con.execute("select path, resolution from endpoints").fetchall()
    finally:
        con.close()


def test_a_window_cut_by_the_depth_cap_is_not_kept(monkeypatch):
    """R24. Bodies `h0` to `h5` each hand their parameter to the next. Read from `h0` under a
    cap of 3, the chain is cut at `h3`: `non_enumerable`, and no window above the cut is kept,
    since a kept answer would carry the cut to an asker with room to spare. Read from `h3`,
    the same walk reaches `h5`."""
    monkeypatch.setattr(core, "DEPTH_CAP", 3)
    following = {f"h{k}": f"h{k + 1}" for k in range(5)}
    walk = core.Walk(
        index_of(),
        deps=[],
    )

    def window(method, held, after, used_at, in_body=False):  # type: ignore[no-untyped-def]
        if method not in following:
            return (((), ()),)
        return walk.entered_window(following[method], 0)

    walk.windows.window = window  # type: ignore[method-assign]
    assert walk.entered_window("h0", 0) == (((), "non_enumerable"),)
    assert not walk._windows.held
    assert walk.entered_window("h3", 0) == (((), ()),)


def test_a_cut_window_asked_again_ends_at_the_budget(monkeypatch):
    """R26. Bodies `h0` to `h30` each hand their parameter to the next one TWICE. The chain is
    cut at the depth cap, and a window above a cut is not kept, so each ask works the chain
    below it out again: 2^12 windows under a cap of 12. Window computes count in the walk's
    budget as position computes do, so the root ends at the budget, `non_enumerable`."""
    monkeypatch.setattr(core, "DEPTH_CAP", 12)
    monkeypatch.setattr(core, "WALK_BUDGET", 50)
    following = {f"h{k}": f"h{k + 1}" for k in range(30)}
    walk = core.Walk(
        index_of(),
        deps=[],
    )
    read = [0]

    def window(method, held, after, used_at, in_body=False):  # type: ignore[no-untyped-def]
        read[0] += 1
        if method not in following:
            return (((), ()),)
        return tuple(
            dict.fromkeys(
                found for _ in range(2) for found in walk.entered_window(following[method], 0)
            )
        )

    walk.windows.window = window  # type: ignore[method-assign]
    walk.computes = 0
    assert walk.entered_window("h0", 0) == (((), "non_enumerable"),)
    assert read[0] <= core.WALK_BUDGET


def test_a_walk_inside_another_spends_the_budget_of_the_root(monkeypatch):
    """Position `P` starts a walk of its own for each of ten objects, each three positions deep.
    The budget bounds the root resolve, whatever number of walks it starts, and no walk above
    keeps the cut."""
    monkeypatch.setattr(core, "WALK_BUDGET", 10)
    outer = core.Walk(index_of(), deps=[])
    made = [0]

    def deeper(walk: core.Walk):  # type: ignore[no-untyped-def]
        def compute(position, trail, frames):  # type: ignore[no-untyped-def]
            made[0] += 1
            name, left = position[1], position[2]
            if left == 0:
                return (((), Answer(kind="literal", value=name)),)
            return walk.resolve((terms.SLOT, name, left - 1, 0), (), ())

        return compute

    def started(position, trail, frames):  # type: ignore[no-untyped-def]
        found = []
        for each in range(10):
            walk = outer.inside(core.VALUE_READER)
            walk._compute = deeper(walk)  # type: ignore[method-assign]
            found.extend(walk.resolve((terms.SLOT, f"o{each}", 2, 0), (), ()))
        return tuple(found)

    outer._compute = started  # type: ignore[method-assign]
    outer.computes = 0
    answers = [a.value or a.reason for _, a in outer.resolve((terms.SLOT, "P", 0, 0), (), ())]
    assert made[0] < 10
    assert answers[:3] == ["o0", "o1", "o2"]
    assert set(answers[3:]) == {"non_enumerable"}
    assert outer.cuts > 0
    assert not outer._memo.held
