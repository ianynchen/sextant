"""A test patches a module's name where that module's code reads it.

`monkeypatch.setattr(module, "name", ...)` (or `patch.object(module, "name", ...)`) changes
what `module`'s own code sees. When the name
is defined in `module`, or read by its code, the patch reaches the code under test. When
`module` only imports the name and never reads it (a re-export, as an `__init__.py` makes), the
patch changes nothing that runs: the code that reads the name holds its own binding, and the
test passes without testing what it says. The structure refactor moves code between modules,
which turns a good target into a re-export unseen, so every patch is checked here.

The rule: the patched name is defined in the module (its `__module__`, or a binding in the
module's source), or a load of the name in the module's own code. A patch whose target is no
module (a class, an object) patches that object's attribute, and is not checked; nor is a
target no import binds (a fixture, a local value), which names no module this can find.
"""

import ast
import importlib
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

_REPO = Path(__file__).resolve().parents[2]
_TESTS = _REPO / "tests"

# The calls that patch an attribute: pytest's `monkeypatch.setattr`, and `unittest.mock`'s
# `patch.object`, as the tests spell them.
_PATCHERS = frozenset(
    {
        ("setattr", "monkeypatch"),
        ("object", "patch"),
        ("object", "mock.patch"),
        ("object", "unittest.mock.patch"),
    }
)


def _bindings(tree: ast.Module) -> dict[str, tuple[str, str | None]]:
    """Each name an import binds, anywhere in the file, as (module, attribute or None)."""
    found: dict[str, tuple[str, str | None]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    found[alias.asname] = (alias.name, None)
                else:
                    root = alias.name.split(".")[0]
                    found[root] = (root, None)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                found[alias.asname or alias.name] = (node.module, alias.name)
    return found


def _resolve(node: ast.expr, bindings: dict, test: Path) -> object:
    """What `node` names: an imported module or object, or an attribute of one. None where it
    is a local value no import binds."""
    if isinstance(node, ast.Subscript) and ast.unparse(node) == "sys.modules[__name__]":
        return test
    if isinstance(node, ast.Attribute):
        owner = _resolve(node.value, bindings, test)
        return None if owner is None else getattr(owner, node.attr, None)
    if not isinstance(node, ast.Name) or node.id not in bindings:
        return None
    module, attribute = bindings[node.id]
    # A test imports helper modules from its own folder and from `tests/` (pytest's
    # `prepend` import mode, and `tests/conftest.py`).
    with _on_path(test.parent, _TESTS):
        held = importlib.import_module(module)
    if attribute is None:
        return held
    if hasattr(held, attribute):
        return getattr(held, attribute)
    return importlib.import_module(f"{module}.{attribute}")


@contextmanager
def _on_path(*folders: Path) -> Iterator[None]:
    before = list(sys.path)
    sys.path[:0] = [str(folder) for folder in folders]
    try:
        yield
    finally:
        sys.path[:] = before


def _patches() -> Iterator[tuple[Path, int, ast.expr, str, dict]]:
    """Each `monkeypatch.setattr(<target>, "<name>", ...)` and `patch.object(<target>,
    "<name>", ...)` in the tests."""
    for path in sorted(_TESTS.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        bindings = _bindings(tree)
        # `for module in (api, scanner): monkeypatch.setattr(module, ...)` patches each.
        loops = {
            node.target.id: node.iter.elts
            for node in ast.walk(tree)
            if isinstance(node, ast.For)
            and isinstance(node.target, ast.Name)
            and isinstance(node.iter, ast.Tuple | ast.List)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and (node.func.attr, ast.unparse(node.func.value)) in _PATCHERS
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                target = node.args[0]
                for one in loops.get(getattr(target, "id", None), [target]):
                    yield path, node.lineno, one, node.args[1].value, bindings


def _read_or_defined(source: Path, name: str) -> bool:
    """Whether `name` is bound by the file's own code (not an import), or loaded by it."""
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name == name:
                return True
        elif (
            isinstance(node, ast.Name)
            and node.id == name
            or isinstance(node, ast.Global)
            and name in node.names
        ):
            return True
    return False


def _offence(target: object, name: str, repo: Path = _REPO) -> str | None:
    if isinstance(target, Path):
        source = target
    elif isinstance(target, ModuleType):
        held = getattr(target, name, None)
        if getattr(held, "__module__", None) == target.__name__:
            return None
        file = getattr(target, "__file__", None)
        # A module outside the repository (the standard library, a dependency) is moved by no
        # split, and its callers reach it as an attribute (`resources.files(...)`), which a
        # patch there does reach.
        if file is None or not Path(file).resolve().is_relative_to(repo):
            return None
        source = Path(file)
    else:
        return None
    if _read_or_defined(source, name):
        return None
    return f"`{name}` is imported into {source.name} and never read there"


def test_every_patched_module_name_is_defined_or_read_there():
    found = []
    for path, line, target, name, bindings in _patches():
        offence = _offence(_resolve(target, bindings, path), name)
        if offence is not None:
            found.append(f"{path.relative_to(_TESTS)}:{line}: {offence}")

    assert found == []


def test_a_re_exported_name_is_an_offence_and_a_read_one_is_not(tmp_path, monkeypatch):
    (tmp_path / "home_of_f.py").write_text("def f():\n    return 1\n")
    (tmp_path / "re_exports_f.py").write_text("from home_of_f import f\n")
    (tmp_path / "reads_f.py").write_text("from home_of_f import f\n\n\ndef g():\n    return f()\n")
    monkeypatch.syspath_prepend(str(tmp_path))

    assert _offence(importlib.import_module("home_of_f"), "f", tmp_path) is None
    assert _offence(importlib.import_module("reads_f"), "f", tmp_path) is None
    assert _offence(importlib.import_module("re_exports_f"), "f", tmp_path) == (
        "`f` is imported into re_exports_f.py and never read there"
    )
