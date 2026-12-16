"""Public names where names cross modules (structure refactor): a name with a leading `_`
belongs to the module that defines it.

Every module under `src/sextant/` is read from source. A break is a private name one module
takes from another: `from sextant.x import _name`, under `TYPE_CHECKING` and inside a function
too, or `x._name` read through a module the file imported. A dunder (`__version__`) is public.

A ratchet: today's breaks are in `PRIVATE_CROSSINGS`, a new one fails, and one that is gone
must leave the list. SEXTANT-603 empties the list.
"""

import ast

from ratchet import REPO

# The private name (`module._name`) to the modules that take it, until SEXTANT-603 renames it.
PRIVATE_CROSSINGS: dict[str, set[str]] = {
    "sextant.application.boundary.source._agreed": {
        "sextant.application.boundary.diff",
    },
    "sextant.application.resolve.rules.config._DEFAULT_PLACEHOLDERS": {
        "sextant.application.resolve.engines.config_join.channels",
        "sextant.application.resolve.engines.config_join.engine",
    },
    "sextant.application.resolve.base.dependencies._declared_coordinates": {
        "sextant.application.resolve.engines.config_join.wiring",
        "sextant.application.resolve.passes.endpoints",
        "sextant.application.resolve.rules.config",
    },
    "sextant.application.resolve.rules.effective_annotations._synthesis_target": {
        "sextant.application.resolve.passes.dispatch_registrations",
    },
    "sextant.application.resolve.values.parameter_markers._ANNOTATED": {
        "sextant.application.resolve.shapes.model_fields",
    },
    "sextant.application.resolve.values.parameter_markers._site": {
        "sextant.application.resolve.shapes.model_config",
        "sextant.application.resolve.shapes.model_fields",
        "sextant.application.resolve.shapes.model_output",
        "sextant.application.resolve.shapes.payload_rooting",
    },
    "sextant.application.resolve.passes.routing_conflicts._discriminators": {
        "sextant.application.resolve.passes.request_requirements",
    },
    "sextant.application.resolve.shapes.request_body._body_parameter": {
        "sextant.application.resolve.engines.annotation_driven.registrations",
        "sextant.application.resolve.shapes.parse_binding",
    },
    "sextant.application.resolve.shapes.request_body._body_type": {
        "sextant.application.resolve.engines.fluent.parameters",
        "sextant.application.resolve.shapes.contracts",
    },
    "sextant.application.resolve.shapes.request_body._path_variables": {
        "sextant.application.resolve.engines.fluent.parameters",
    },
    "sextant.application.resolve.shapes.request_body._paths_by_owner": {
        "sextant.application.resolve.shapes.contracts",
        "sextant.application.resolve.shapes.parse_binding",
    },
    "sextant.application.resolve.shapes.payload_descriptors._payload_descriptor": {
        "sextant.application.resolve.engines.annotation_driven.engine",
        "sextant.application.resolve.engines.config_join.bindings",
        "sextant.application.resolve.engines.single_call.engine",
        "sextant.application.resolve.shapes.contracts",
        "sextant.application.resolve.shapes.parse_binding",
        "sextant.application.resolve.shapes.payload_rooting",
    },
    "sextant.application.resolve.shapes.contracts._shape_roots_of": {
        "sextant.application.resolve.passes.format",
    },
    "sextant.application.resolve.shapes.nullability._nullability_of": {
        "sextant.application.resolve.shapes.shape_rows",
    },
    "sextant.application.resolve.shapes.nullability._scope_prefixes": {
        "sextant.application.resolve.shapes.expansion",
    },
    "sextant.application.resolve.shapes.rooting._catalog_symbol": {
        "sextant.application.resolve.engines.annotation_driven.catalog_words",
        "sextant.application.resolve.engines.annotation_driven.corroboration",
        "sextant.application.resolve.engines.annotation_driven.direction",
        "sextant.application.resolve.engines.annotation_driven.registrations",
        "sextant.application.resolve.engines.combinator.catalog_words",
        "sextant.application.resolve.engines.combinator.context",
        "sextant.application.resolve.engines.error_advice",
        "sextant.application.resolve.engines.fluent.catalog_words",
        "sextant.application.resolve.engines.fluent.engine",
        "sextant.application.resolve.engines.fluent.parameters",
        "sextant.application.resolve.engines.injected_client",
        "sextant.application.resolve.engines.single_call.arguments",
        "sextant.application.resolve.engines.single_call.catalog_words",
        "sextant.application.resolve.engines.single_call.tables",
        "sextant.application.resolve.engines.supertype_derived.matching",
        "sextant.application.resolve.passes.request_requirements",
        "sextant.application.resolve.passes.rpc_hops",
        "sextant.application.resolve.rules.annotated_symbols",
        "sextant.application.resolve.rules.effective_uses",
        "sextant.application.resolve.rules.parameter_annotations",
        "sextant.application.resolve.rules.request_param_calls",
        "sextant.application.resolve.rules.request_reads",
        "sextant.application.resolve.shapes.call_facts",
        "sextant.application.resolve.shapes.chain_capture_rules",
        "sextant.application.resolve.shapes.contracts",
        "sextant.application.resolve.shapes.identity_calls",
        "sextant.application.resolve.shapes.model_naming",
        "sextant.application.resolve.shapes.pass_through",
        "sextant.application.resolve.shapes.request_body",
        "sextant.application.resolve.shapes.shape_rules",
    },
    "sextant.application.resolve.shapes.rooting._matching_wrapper": {
        "sextant.application.resolve.shapes.payload_descriptors",
    },
    "sextant.domain.config_keys._PLACEHOLDER": {
        "sextant.application.resolve.shapes.field_ladder",
    },
    "sextant.application.resolve.shapes.request_body._owns": {
        "sextant.application.resolve.shapes.contracts",
    },
}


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


def _off_the_list(found: dict[str, set[str]], listed: dict[str, set[str]]) -> list[str]:
    """What breaks the ratchet: a crossing that is not listed, a listed one that is gone."""
    return sorted(
        [
            f"{importer} takes {name}: make the name public"
            for name, importers in found.items()
            for importer in importers - listed.get(name, set())
        ]
        + [
            f"{importer} no longer takes {name}: remove it from the list"
            for name, importers in listed.items()
            for importer in importers - found.get(name, set())
        ]
    )


def test_no_new_private_name_crosses_modules():
    src = REPO / "src"
    sources = {
        ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(".__init__"): (
            path.read_text(encoding="utf-8")
        )
        for path in (src / "sextant").rglob("*.py")
    }

    assert _off_the_list(_crossings(sources), PRIVATE_CROSSINGS) == []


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


def test_a_new_crossing_fails_and_a_stale_entry_must_leave_the_list():
    name = "sextant.pkg.owner._hidden"

    assert _off_the_list({name: {"sextant.a"}}, {name: {"sextant.a"}}) == []
    assert _off_the_list({name: {"sextant.a", "sextant.b"}}, {name: {"sextant.a"}}) == [
        f"sextant.b takes {name}: make the name public"
    ]
    assert _off_the_list({}, {name: {"sextant.a"}}) == [
        f"sextant.a no longer takes {name}: remove it from the list"
    ]
