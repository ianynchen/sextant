"""At most 100 code lines per function (GUIDELINES §8, structure refactor).

A ratchet over `scripts/code_lines.py`'s `function_code_lines`, keyed `path::qualname`: a
function over 100 is in `FUNCTIONS` with its size today, may shrink and never grow, and leaves
the list once it is at or under 100. A nested function counts in its outer function too.
Java methods and constructors are measured in the same way (`Outer.Inner.method`, a lambda
or an anonymous class counting in its method).
"""

from ratchet import REPO, code_lines, ratchet

FUNCTIONS: dict[str, int] = {
    "src/sextant/application/resolve/passes/presence_verdicts.py::presence_verdicts": 269,
    "src/sextant/application/resolve/engines/fluent/engine.py::run": 258,
    "src/sextant/application/resolve/engines/combinator/catalog_words.py::validate_matches": 250,
    "src/sextant/application/resolve/values/writes.py::BindingWrites.binding_writes": 242,
    "src/sextant/egress/render/document.py::assemble_module_document": 237,
    "src/sextant/ingress/extract/python/scanner.py::PythonScanner.scan": 217,
    "src/sextant/api/enrichment.py::enrich_outcome_of": 194,
    "src/sextant/application/stages/analyze.py::analyze": 194,
    "src/sextant/ingress/catalogs/shape_model_check.py::check_shape_model": 183,
    "src/sextant/ingress/extract/python/expressions.py::Expressions.value": 176,
    "src/sextant/application/resolve/shapes/chains.py::chain_ends": 172,
    "extractor-jvm/src/main/java/dev/sextant/extractor/MethodFacts.java::MethodFacts.visitMethod": 160,
    "src/sextant/ingress/extract/python/statements.py::Statements._statement": 158,
    "src/sextant/application/resolve/engines/single_call/catalog_words.py::validate_methods": 157,
    "src/sextant/application/resolve/passes/condition_routes.py::class_routes_of": 146,
    "src/sextant/ingress/extract/python/callees.py::Callees.callee": 130,
    "src/sextant/api/system.py::system_analyze": 128,
    "src/sextant/application/resolve/shapes/mount_lists.py::ListTree.list_tree": 127,
    "src/sextant/application/resolve/values/producers.py::Producers._produced": 126,
    "src/sextant/application/resolve/engines/annotation_driven/catalog_words.py::validate_naming": 123,
    "src/sextant/application/resolve/engines/fluent/routers.py::mounts_of": 123,
    "src/sextant/application/stitch/links.py::_one": 118,
    "src/sextant/application/resolve/engines/interface_implementation.py::run": 112,
    "src/sextant/ingress/catalogs/yaml_source.py::YamlCatalogSource.server_model": 111,
    "src/sextant/storage/duckdb/bundle_export.py::BundleExporter._stage_redactions": 111,
    "src/sextant/ingress/catalogs/bean_model_check.py::check_bean_model": 110,
    "src/sextant/application/resolve/passes/receiver_paths.py::paths": 108,
    "src/sextant/application/resolve/shapes/mount_rules.py::_rule": 108,
    "src/sextant/application/resolve/engines/fluent/entry_points.py::run_entry_points": 107,
    "src/sextant/application/resolve/passes/receiver_binding.py::_with_new_callers": 106,
    "src/sextant/application/resolve/engines/fluent/parameters.py::row_parameters": 105,
    "src/sextant/application/resolve/engines/supertype_derived/matching.py::class_matches": 105,
    "src/sextant/application/resolve/values/stated.py::StatedValues._stated_on_ancestor": 104,
    "src/sextant/application/resolve/engines/fluent/catalog_words.py::class_dispatch_of": 103,
    "src/sextant/ingress/extract/python/library_headers.py::LibraryHeaders._class_bodies": 102,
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
