"""At most 100 code lines per function (GUIDELINES §8, structure refactor).

A ratchet over `scripts/code_lines.py`'s `function_code_lines`, keyed `path::qualname`: a
function over 100 is in `FUNCTIONS` with its size today, may shrink and never grow, and leaves
the list once it is at or under 100. A nested function counts in its outer function too.
Java methods and constructors are measured in the same way (`Outer.Inner.method`, a lambda
or an anonymous class counting in its method).
"""

from ratchet import REPO, code_lines, ratchet

FUNCTIONS: dict[str, int] = {
    "src/sextant/application/resolve/engines/fluent.py::_derive_captured": 545,
    "src/sextant/application/resolve/value_walk/index_build.py::value_index": 428,
    "src/sextant/application/resolve/engines/single_call.py::run": 405,
    "src/sextant/application/resolve/bean_conditions.py::_presence_verdicts": 269,
    "src/sextant/application/resolve/engines/fluent.py::run": 258,
    "src/sextant/application/resolve/engines/combinator.py::_validate_matches": 250,
    "src/sextant/application/resolve/values.py::_Walk._binding_writes": 248,
    "src/sextant/egress/render/document.py::assemble_module_document": 239,
    "src/sextant/ingress/extract/python/scanner.py::PythonScanner.scan": 217,
    "src/sextant/api.py::_enrich": 194,
    "src/sextant/application/stages/analyze.py::analyze": 194,
    "src/sextant/ingress/catalogs/yaml_source.py::_check_shape_model": 183,
    "src/sextant/ingress/extract/python/calls.py::BodyReader._value": 180,
    "src/sextant/application/resolve/shapes/chains.py::chain_ends": 172,
    "extractor-jvm/src/main/java/dev/sextant/extractor/ClassScanner.java::ClassScanner.Visitor.visitMethod": 160,
    "src/sextant/ingress/extract/python/calls.py::BodyReader._statement": 158,
    "src/sextant/application/resolve/engines/single_call.py::_validate_methods": 157,
    "src/sextant/application/resolve/bean_conditions.py::_routes": 146,
    "src/sextant/ingress/extract/python/calls.py::BodyReader._callee": 130,
    "src/sextant/api.py::system_analyze": 128,
    "src/sextant/application/resolve/shapes/mounts.py::MountReader._list_tree": 127,
    "src/sextant/application/resolve/values.py::_Walk._produced": 127,
    "src/sextant/application/resolve/engines/annotation_driven.py::_validate_naming": 123,
    "src/sextant/application/resolve/engines/fluent.py::_mounts": 123,
    "src/sextant/application/stitch/links.py::_one": 118,
    "src/sextant/application/resolve/engines/interface_implementation.py::run": 112,
    "src/sextant/ingress/catalogs/yaml_source.py::YamlCatalogSource.server_model": 111,
    "src/sextant/storage/duckdb/workspace.py::DuckDbWorkspace._stage_redactions": 111,
    "src/sextant/ingress/catalogs/yaml_source.py::_check_bean_model": 110,
    "src/sextant/application/resolve/receiver_binding.py::_paths": 108,
    "src/sextant/application/resolve/shapes/mounts.py::_rule": 108,
    "src/sextant/application/resolve/engines/fluent.py::_run_entry_points": 107,
    "src/sextant/application/resolve/receiver_binding.py::_with_new_callers": 106,
    "src/sextant/application/resolve/engines/fluent.py::_row_parameters": 105,
    "src/sextant/application/resolve/engines/supertype_derived.py::_matches": 105,
    "src/sextant/application/resolve/values.py::_Walk._stated_on_ancestor": 104,
    "src/sextant/application/resolve/engines/fluent.py::_class_dispatch": 103,
    "src/sextant/ingress/extract/python/libraries.py::Libraries._class_bodies": 102,
}


def test_no_function_grows_past_its_listed_size():
    sizes = {
        f"{path.relative_to(REPO).as_posix()}::{name}": size
        for path in [
            *(REPO / "src" / "sextant").rglob("*.py"),
            *(REPO / "extractor-jvm" / "src" / "main" / "java").rglob("*.java"),
        ]
        for name, size in code_lines.function_code_lines(path).items()
    }

    assert ratchet(sizes, FUNCTIONS, 100) == []
