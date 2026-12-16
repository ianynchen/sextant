"""The import graph the coupling ratchets read (`tests/architecture/test_import_circles.py`,
`test_parameter_count.py`): which module imports which, the circles, and the wide functions.

A graph that misses an import would call a circle open, so each form of an import is pinned
here on a package built for the test.
"""

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "import_graph.py"
_spec = importlib.util.spec_from_file_location("import_graph", _SCRIPT)
assert _spec is not None and _spec.loader is not None
import_graph = importlib.util.module_from_spec(_spec)
sys.modules["import_graph"] = import_graph
_spec.loader.exec_module(import_graph)


def _package(tmp_path: Path, **files: str) -> Path:
    """`src/sextant` with each file (`pkg__one` is `pkg/one.py`), every folder a package."""
    src = tmp_path / "src"
    for name, text in {"__init__": "", **files}.items():
        path = src.joinpath("sextant", *name.split("__")) if name != "__init__" else src / "sextant"
        path = path / "__init__.py" if name == "__init__" else path.with_suffix(".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return src


def test_a_type_only_import_closes_a_circle(tmp_path):
    src = _package(
        tmp_path,
        a="if TYPE_CHECKING:\n    from sextant.b import y\n",
        b="from sextant.a import x\n",
    )

    assert import_graph.circles(src) == [frozenset({"sextant.a", "sextant.b"})]


def test_an_import_inside_a_function_closes_a_circle(tmp_path):
    src = _package(
        tmp_path,
        a="def f():\n    from sextant import b\n",
        b="from sextant.a import x\n",
    )

    assert import_graph.circles(src) == [frozenset({"sextant.a", "sextant.b"})]


def test_an_import_one_way_is_no_circle(tmp_path):
    src = _package(tmp_path, a="from sextant.b import y\n", b="y = 1\n")

    assert import_graph.circles(src) == []
    assert import_graph.edges(src)["sextant.a"] == {"sextant.b": {"y"}}


def test_a_name_re_exported_by_a_package_is_an_import_of_its_module(tmp_path):
    src = _package(
        tmp_path,
        pkg__one="x = 1\n",
        reader="from sextant.pkg import x\n",
    )
    (src / "sextant" / "pkg" / "__init__.py").write_text("from sextant.pkg.one import x\n")

    assert import_graph.edges(src)["sextant.reader"] == {"sextant.pkg.one": {"x"}}


def test_wide_functions_do_not_count_self(tmp_path):
    eight = ", ".join(f"p{n}" for n in range(8))
    src = _package(
        tmp_path,
        a=f"class C:\n    def fits(self, {eight}): ...\n    def wide(self, {eight}, *, last): ...\n",
    )

    assert import_graph.wide_functions(src) == {"src/sextant/a.py::C.wide": 9}
