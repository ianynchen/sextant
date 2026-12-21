"""The structure refactor's own tools: the code-line counter the size ratchet reads, the move
check every pure move passes, and the guard re-pointer.

Each split in the structure refactor is checked by these tools, so a tool that counts wrong or
calls a changed body identical would let a split through unseen. These pin each one on input
built here, where the answer is known.

`scripts/` carries no package `__init__.py` and sits outside `pythonpath`, so each script is
loaded from its file path, as `test_guard_check.py` loads its own.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


code_lines = _load("code_lines")
compare_moves = _load("compare_moves")
facts_diff = _load("facts_diff")
repoint_guards = _load("repoint_guards")

_TABLE = "workspace.duckdb/value_resolutions"


def test_code_lines_skips_blank_comment_and_docstring(tmp_path):
    python = tmp_path / "a.py"
    python.write_text(
        '"""Module docstring,\nover two lines."""\n'
        "\n"
        "# a comment\n"
        "import os\n"
        "\n"
        "\n"
        "def f(x):\n"
        '    """Function docstring."""\n'
        "    # another comment\n"
        "    y = os.sep\n"
        "    return x + y\n"
    )
    java = tmp_path / "A.java"
    java.write_text(
        "/** Javadoc,\n * over three lines.\n */\n"
        "class A {\n"
        "    // a line comment\n"
        "    /* a block\n       comment */\n"
        '    String s = "/* not a comment */"; // trailing\n'
        "}\n"
    )

    assert code_lines.code_lines(python) == 4
    assert code_lines.code_lines(java) == 3


def test_function_code_lines_counts_nested_in_the_outer(tmp_path):
    path = tmp_path / "a.py"
    path.write_text(
        "def f():\n"
        "    x = 1\n"
        "\n"
        "    def g():\n"
        '        """Doc."""\n'
        "        return x\n"
        "\n"
        "    return g\n"
        "\n"
        "\n"
        "class C:\n"
        "    def m(self):\n"
        "        return 1\n"
    )

    assert code_lines.function_code_lines(path) == {"f": 5, "f.g": 2, "C.m": 2}


def test_function_code_lines_counts_java_methods_and_constructors(tmp_path):
    """Keyed `Outer.Inner.method`; a lambda and an anonymous class count in their method; a
    brace in a comment or a string is no brace."""
    path = tmp_path / "Outer.java"
    path.write_text(
        "/** Javadoc { */\n"
        "class Outer {\n"
        "    private final int x;\n"
        "\n"
        "    Outer(int x) {\n"
        "        this.x = x; // a comment {\n"
        "    }\n"
        "\n"
        "    @Override\n"
        "    public String toString() {\n"
        "        Runnable r = () -> {\n"
        '            System.out.println("{");\n'
        "        };\n"
        "        Object o = new Object() {\n"
        "            int y() { return 1; }\n"
        "        };\n"
        '        return "}";\n'
        "    }\n"
        "\n"
        "    static final class Inner {\n"
        "        void run(java.util.List<String> names)\n"
        "                throws Exception {\n"
        "            /* block } */\n"
        "            names.forEach(name -> {});\n"
        "        }\n"
        "    }\n"
        "}\n"
    )

    assert code_lines.function_code_lines(path) == {
        "Outer.Outer": 3,
        "Outer.toString": 9,
        "Outer.Inner.run": 4,
    }


def test_function_code_lines_counts_a_record_compact_constructor(tmp_path):
    path = tmp_path / "Range.java"
    path.write_text(
        "record Range(int low, int high) {\n"
        "    Range {\n"
        "        if (low > high) {\n"
        '            throw new IllegalArgumentException("low > high");\n'
        "        }\n"
        "    }\n"
        "\n"
        "    Range(int only) {\n"
        "        this(only, only);\n"
        "    }\n"
        "\n"
        "    int width() { return high - low; }\n"
        "}\n"
    )

    # The compact constructor and the explicit one share the key; the larger is kept.
    assert code_lines.function_code_lines(path) == {"Range.Range": 5, "Range.width": 1}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


_W = 'class W:\n    def m(self):\n        """Doc."""\n        return self.k(1)\n'


def _two_commits(
    tmp_path: Path, head: dict[str, str | None], base: dict[str, str] | None = None
) -> tuple[Path, str, str]:
    """A repository whose first commit holds `base` (default: `pkg/a.py` with `class W` and
    its `m`), and whose second commit writes `head` over it (None deletes a file)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    for commit, files in (("base", base or {"a.py": _W}), ("head", head)):
        for name, text in files.items():
            path = repo / "pkg" / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", commit)
        if commit == "base":
            first = _git(repo, "rev-parse", "HEAD")
    return repo, first, _git(repo, "rev-parse", "HEAD")


_HELD = "class M:\n    def __init__(self, w):\n        self._w = w\n\n    def m(self):\n"
_W_KEPT = "class W:\n    pass\n"


@pytest.mark.parametrize(
    "moved",
    [
        _HELD + "        return self._w.k(1)\n",
        # The method as a function taking the former `self` state first.
        "def _m(walk):\n    return walk.k(1)\n",
    ],
    ids=["a-class-holding-w", "a-function-taking-w"],
)
def test_compare_moves_sees_a_pure_move_as_identical(tmp_path, moved):
    repo, base, head = _two_commits(tmp_path, {"a.py": _W_KEPT, "b.py": moved})

    result = compare_moves.compare(repo, base, head, ["pkg/a.py"])

    assert (result.identical, result.missing, result.differing) == (["W.m"], [], [])


def test_compare_moves_reports_a_changed_body(tmp_path):
    repo, base, head = _two_commits(
        tmp_path, {"a.py": _W_KEPT, "b.py": _HELD + "        return self._w.k(2)\n"}
    )

    result = compare_moves.compare(repo, base, head, ["pkg/a.py"])

    assert (result.identical, result.missing, result.differing) == ([], [], ["W.m"])


def test_compare_moves_reads_a_module_moved_into_a_package(tmp_path, monkeypatch, capsys):
    """git reports `a.py` to `a/core.py` as a rename; the default mode still compares it."""
    functions = "".join(f"def f{n}():\n    return {n}\n\n\n" for n in range(40))
    changed = functions.replace("return 7\n", "return 70\n")
    repo, base, head = _two_commits(
        tmp_path, {"a.py": None, "a/core.py": changed}, base={"a.py": functions}
    )
    monkeypatch.chdir(repo)

    assert compare_moves.main([base, head]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "compared 40  identical 39  differing 1  missing 0  new 0",
        "differing:",
        "  f7",
    ]


def test_compare_moves_exits_0_only_when_every_definition_is_identical(tmp_path, monkeypatch):
    repo, base, head = _two_commits(
        tmp_path, {"a.py": _W_KEPT, "b.py": _HELD + "        return self._w.k(1)\n"}
    )
    monkeypatch.chdir(repo)

    assert compare_moves.main([base, head]) == 0


def test_compare_moves_reports_a_method_deleted_beside_an_identical_twin_as_missing(tmp_path):
    twins = "class W:\n    def m(self):\n        return 1\n\n\nclass V:\n    def m(self):\n        return 1\n"
    kept = "class W:\n    pass\n\n\nclass V:\n    def m(self):\n        return 1\n"
    repo, base, head = _two_commits(tmp_path, {"a.py": kept}, base={"a.py": twins})

    result = compare_moves.compare(repo, base, head)

    assert (result.identical, result.missing, result.differing) == (["V.m"], ["W.m"], [])


@pytest.mark.parametrize(
    ("old", "new", "outcome"),
    [
        (({}, None), ({"facts/a.jsonl": b"x"}, None), "error"),
        (({}, None), ({}, None), "error"),
        (({}, "Error: BUILD FAILED in 357ms"), ({}, "Error: BUILD FAILED in 566ms"), "fails"),
        (({}, "Error: no scanner"), ({}, "Error: unreadable pom"), "differs"),
        (({"facts/a.jsonl": b"x"}, None), ({"facts/a.jsonl": b"x"}, None), "error"),
        (
            ({"facts/a.jsonl": b"x", _TABLE: b"r"}, None),
            ({"facts/a.jsonl": b"x", _TABLE: b"r"}, None),
            "same",
        ),
    ],
    ids=[
        "one-side-no-facts",
        "both-no-facts",
        "same-failure",
        "other-failure",
        "no-database",
        "same",
    ],
)
def test_facts_diff_outcomes(monkeypatch, tmp_path, old, new, outcome):
    sides = {"old": old, "new": new}
    monkeypatch.setattr(
        facts_diff, "_one_side", lambda src, repo, scratch, options=(): sides[src.name]
    )

    assert facts_diff._compare(Path("old"), Path("new"), tmp_path, tmp_path)[0] == outcome


def test_facts_diff_gives_an_option_to_the_new_side_alone(monkeypatch, tmp_path):
    """One tree against itself, with a flag and without it: what the flag changes."""
    source = tmp_path / "src"
    (source / facts_diff._JAR).parent.mkdir(parents=True)
    (source / facts_diff._JAR).write_bytes(b"")
    given = []

    def analysed(src, verb, module, *options):
        given.append(options[2:])
        return "the same failure"

    monkeypatch.setattr(facts_diff, "_fixtures", lambda: [tmp_path])
    monkeypatch.setattr(facts_diff, "_run", analysed)

    facts_diff.main([str(source), str(source), "--new-option=--memory-limit=2048"])

    assert given == [(), ("--memory-limit=2048",)]


def _workspace(root: Path, statements: list[str]) -> Path:
    """An analysis's output folder: one facts file and a workspace database."""
    (root / "facts").mkdir(parents=True)
    (root / "facts" / "a.jsonl").write_bytes(b"x")
    with duckdb.connect(str(root / "workspace.duckdb")) as connection:
        for statement in statements:
            connection.execute(statement)
    return root


def _compared_databases(monkeypatch, tmp_path, old: list[str], new: list[str]):
    sides = {
        "old": (facts_diff._results(_workspace(tmp_path / "old", old)), None),
        "new": (facts_diff._results(_workspace(tmp_path / "new", new)), None),
    }
    monkeypatch.setattr(
        facts_diff, "_one_side", lambda src, repo, scratch, options=(): sides[src.name]
    )
    return facts_diff._compare(Path("old"), Path("new"), tmp_path, tmp_path)


def test_facts_diff_reports_a_table_row_the_resolve_wrote_differently(monkeypatch, tmp_path):
    """The facts are written before `resolve` runs; what it derives is in the database."""
    table = "CREATE TABLE value_resolutions (site VARCHAR, value VARCHAR)"
    old = [table, "INSERT INTO value_resolutions VALUES ('a', '1'), ('b', '2')"]
    new = [table, "INSERT INTO value_resolutions VALUES ('a', '1'), ('b', '3')"]

    outcome, found = _compared_databases(monkeypatch, tmp_path, old, new)

    assert outcome == "differs"
    assert len(found) == 1
    assert found[0].endswith(
        "workspace.duckdb/value_resolutions differs at a row\n"
        "    old: ('b', '2')\n"
        "    new: ('b', '3')"
    )


def test_facts_diff_reads_rows_in_a_sorted_order_and_skips_the_code_digest(monkeypatch, tmp_path):
    """Rows written in another order are the same table; the resolve stamp's key is a digest of
    Sextant's own code, which differs between two trees by design."""
    tables = [
        "CREATE TABLE value_resolutions (site VARCHAR, value VARCHAR)",
        "CREATE TABLE resolve_stamp (key VARCHAR, report VARCHAR)",
    ]
    old = [
        *tables,
        "INSERT INTO value_resolutions VALUES ('a', '1'), ('b', '2')",
        "INSERT INTO resolve_stamp VALUES ('sha256:old', '{}')",
    ]
    new = [
        *tables,
        "INSERT INTO value_resolutions VALUES ('b', '2'), ('a', '1')",
        "INSERT INTO resolve_stamp VALUES ('sha256:new', '{}')",
    ]

    assert _compared_databases(monkeypatch, tmp_path, old, new) == ("same", [])


def test_facts_diff_reports_a_view_whose_column_type_changed(monkeypatch, tmp_path):
    """A view's shape is part of the workspace: the same name with another column type
    differs, though a view's rows are not compared."""
    old = ["CREATE VIEW v AS SELECT 1 AS c"]
    new = ["CREATE VIEW v AS SELECT '1' AS c"]

    outcome, found = _compared_databases(monkeypatch, tmp_path, old, new)

    assert outcome == "differs"
    assert [line for line in found if "workspace.duckdb/v differs at its columns" in line]


def _bundle_file(path: Path, rows: list[tuple[str, int]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as connection:
        connection.execute("CREATE TABLE t (k VARCHAR, n INTEGER)")
        connection.executemany("INSERT INTO t VALUES (?, ?)", rows)
        connection.execute(f"COPY (SELECT * FROM t ORDER BY rowid) TO '{path}' (FORMAT parquet)")
    return path


def test_facts_diff_reports_bundle_rows_in_another_order(monkeypatch, tmp_path):
    """A bundle file's order is part of what it says (NFR-1): the same rows in another order
    differ, naming the file and the first row out of place."""
    name = "bundle/graph/t.parquet"
    rows = [("a", 1), ("b", 2)]
    sides = {
        "old": (
            {
                "facts/a.jsonl": b"x",
                _TABLE: b"r",
                name: _bundle_file(tmp_path / "o" / "t.parquet", rows),
            },
            None,
        ),
        "new": (
            {
                "facts/a.jsonl": b"x",
                _TABLE: b"r",
                name: _bundle_file(tmp_path / "n" / "t.parquet", rows[::-1]),
            },
            None,
        ),
    }
    monkeypatch.setattr(
        facts_diff, "_one_side", lambda src, repo, scratch, options=(): sides[src.name]
    )

    outcome, found = facts_diff._compare(Path("old"), Path("new"), tmp_path, tmp_path)

    assert outcome == "differs"
    assert found == [
        f"{tmp_path}: {name} differs at a row\n    old: (1, 'a', 1)\n    new: (1, 'b', 2)"
    ]


def test_facts_diff_reports_a_metadata_file_that_differs(monkeypatch, tmp_path):
    """`metadata.json` says what a module is, and no table holds it."""
    sides = {}
    for name, count in (("old", 1), ("new", 2)):
        root = _workspace(tmp_path / name, ["CREATE TABLE t (k VARCHAR)"])
        (root / "metadata.json").write_text(f'{{"shapes": {count}}}\n')
        sides[name] = (facts_diff._results(root), None)
    monkeypatch.setattr(
        facts_diff, "_one_side", lambda src, repo, scratch, options=(): sides[src.name]
    )

    outcome, found = facts_diff._compare(Path("old"), Path("new"), tmp_path, tmp_path)

    assert outcome == "differs"
    assert len(found) == 1 and "metadata.json differs at line 1" in found[0]


def test_facts_diff_exports_a_bundle_after_it_renders_the_documents(monkeypatch, tmp_path):
    """A bundle ships the documents where `render` ran before `export`, so they are compared
    with every other file of it. A render that fails is a difference, as a failed export is."""
    _workspace(tmp_path / "workspace", ["CREATE TABLE t (k VARCHAR)"])
    asked = []

    def run(command, **_kwargs):
        verb, workspace = command[4], command[command.index("--workspace") + 1]
        asked.append((verb, workspace))
        failed = verb == "render"
        return subprocess.CompletedProcess(command, int(failed), "", "no document" * failed)

    monkeypatch.setattr(facts_diff.subprocess, "run", run)

    found = facts_diff._bundles(Path("src"), tmp_path / "repo", tmp_path)

    workspace = str(tmp_path / "workspace")
    assert asked == [("render", workspace), ("export", workspace)]
    assert found == {"bundle/render failed": b"no document"}


def _guard_tree(tmp_path: Path, files: dict[str, str]) -> tuple[Path, Path]:
    src = tmp_path / "src"
    for name, text in files.items():
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_text(text)
    registry = tmp_path / "guard_check.py"
    registry.write_text(
        "from dataclasses import dataclass\n\n\n"
        "@dataclass(frozen=True)\n"
        "class Edit:\n"
        "    path: str\n"
        "    find: str\n"
        "    replace: str\n"
        "    occurrences: int = 1\n\n\n"
        '_OLD = "pkg/old.py"\n'
        "class Guard:\n"
        "    edits = (Edit(path=_OLD, find='ANCHOR = 1\\n', replace='ANCHOR = 2\\n'),)\n\n\n"
        'GUARDS = {"a-guard": Guard()}\n'
    )
    return registry, src


def test_repoint_guards_refuses_an_ambiguous_anchor(tmp_path, capsys):
    registry, src = _guard_tree(
        tmp_path, {"pkg/old.py": "", "pkg/one.py": "ANCHOR = 1\n", "pkg/two.py": "ANCHOR = 1\n"}
    )
    before = registry.read_text()

    assert repoint_guards.repoint(registry, src) == 1
    assert registry.read_text() == before
    assert "a-guard" in capsys.readouterr().out


def test_repoint_guards_rewrites_the_path_to_the_one_file_holding_the_anchor(tmp_path):
    registry, src = _guard_tree(tmp_path, {"pkg/old.py": "", "pkg/new.py": "ANCHOR = 1\n"})

    assert repoint_guards.repoint(registry, src) == 0
    assert 'Edit(path="pkg/new.py", find=' in registry.read_text()
    assert repoint_guards.repoint(registry, src) == 0
