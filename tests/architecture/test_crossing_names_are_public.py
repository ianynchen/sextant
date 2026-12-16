"""Public names where names cross modules (structure refactor): a name with a leading `_`
belongs to the module that defines it.

Every module under `src/sextant/` is read from source. A break is a private name one module
takes from another: `from sextant.x import _name`, under `TYPE_CHECKING` and inside a function
too, or `x._name` read through a module the file imported. A dunder (`__version__`) is public.
"""

import ast

from ratchet import REPO


def _private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _bound(tree: ast.AST) -> dict[str, str]:
    """Each local name an import of the file binds, to the dotted name it stands for."""
    bound = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                # `import a.b` binds `a`; `import a.b as c` binds `c` to `a.b`.
                root = alias.name.split(".")[0]
                bound[alias.asname or root] = alias.name if alias.asname else root
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bound


def _taken(tree: ast.AST) -> set[tuple[str, str]]:
    """Each private name the file imports or reads through an imported name, as
    `(module, name)`; the module part may be a class or another library's module."""
    bound = _bound(tree)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import: this test reads absolute ones"
            found |= {(str(node.module), one.name) for one in node.names if _private(one.name)}
        elif isinstance(node, ast.Attribute) and _private(node.attr):
            root, *rest = ast.unparse(node.value).split(".")
            found.add((".".join([bound.get(root, ""), *rest]), node.attr))
    return found


def _crossings(sources: dict[str, str]) -> dict[str, set[str]]:
    """Each private name of `sources` (module name to source) that another module takes."""
    found: dict[str, set[str]] = {}
    for importer, source in sources.items():
        for module, name in _taken(ast.parse(source)):
            if module in sources and module != importer:
                found.setdefault(f"{module}.{name}", set()).add(importer)
    return found


def test_no_private_name_crosses_modules():
    src = REPO / "src"
    sources = {
        ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(".__init__"): (
            path.read_text(encoding="utf-8")
        )
        for path in (src / "sextant").rglob("*.py")
    }

    assert _crossings(sources) == {}, "make each name public, without its leading `_`"


_OWNER = {"sextant.pkg": "__version__ = '1'\n", "sextant.pkg.owner": "_hidden = shown = 1\n"}


def _planted(reader: str) -> dict[str, set[str]]:
    return _crossings({**_OWNER, "sextant.reader": reader})


def test_a_private_import_is_a_break_wherever_it_is_written():
    taken = {"sextant.pkg.owner._hidden": {"sextant.reader"}}

    assert _planted("from sextant.pkg.owner import _hidden\n") == taken
    assert _planted("from sextant.pkg.owner import _hidden as shown\n") == taken
    assert _planted("if TYPE_CHECKING:\n    from sextant.pkg.owner import _hidden\n") == taken
    assert _planted("def f():\n    from sextant.pkg.owner import _hidden\n") == taken


def test_a_private_name_read_through_its_module_is_a_break():
    taken = {"sextant.pkg.owner._hidden": {"sextant.reader"}}

    assert _planted("from sextant.pkg import owner\nowner._hidden\n") == taken
    assert _planted("from sextant import pkg\npkg.owner._hidden\n") == taken
    assert _planted("import sextant.pkg.owner\nsextant.pkg.owner._hidden\n") == taken
    assert _planted("import sextant.pkg.owner as o\no._hidden()\n") == taken


def test_a_public_name_a_dunder_and_a_module_s_own_name_are_no_break():
    assert _planted("from sextant.pkg.owner import shown as _shown\n") == {}
    assert _planted("from sextant import pkg\npkg.__version__\n") == {}
    assert _planted("from sextant.pkg import __version__\n") == {}
    assert _planted("from elsewhere import _hidden\nimport os\nos._exit(0)\n") == {}
    assert _planted("from sextant.pkg.owner import shown\nshown._hidden\n") == {}
    assert _crossings({"sextant.own": "import sextant.own\nsextant.own._mine\n"}) == {}
