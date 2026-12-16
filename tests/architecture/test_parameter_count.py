"""A function takes at most 8 parameters, `self` and `cls` not counted (SEXTANT-603). One that
takes more takes parts of one thing: the thing is a record with a name.

A ratchet, as the sizes are: a listed function may shrink, never grow, and leaves the list at
8. The design (docs/superpowers/specs/2026-12-16-coupling-design.md, "The 28 wide functions")
names the part that narrows each. The end is an empty list.
"""

import importlib.util
import sys

from ratchet import REPO, ratchet

_spec = importlib.util.spec_from_file_location("import_graph", REPO / "scripts" / "import_graph.py")
assert _spec is not None and _spec.loader is not None
import_graph = importlib.util.module_from_spec(_spec)
sys.modules["import_graph"] = import_graph
_spec.loader.exec_module(import_graph)

LIMIT = 8

WIDE: dict[str, int] = {
    "src/sextant/application/resolve/values/core.py::Walk.__init__": 19,
    "src/sextant/application/resolve/values/readers.py::producer_paths": 17,
    "src/sextant/application/resolve/engines/fluent/rows.py::_derive_row": 16,
    "src/sextant/egress/render/document.py::assemble_module_document": 15,
    "src/sextant/egress/render/document.py::render_module_document": 15,
    "src/sextant/application/resolve/engines/fluent/identities.py::kept_row": 14,
    "src/sextant/application/resolve/values/index_build.py::_fact_tables": 13,
    "src/sextant/application/stages/analyze.py::analyze": 13,
    "src/sextant/egress/export/index.py::write_index": 13,
    "src/sextant/application/resolve/values/index_build.py::_catalog_tables": 12,
    "src/sextant/application/stages/enrich.py::validate_and_finish": 12,
    "src/sextant/egress/render/metadata.py::write_metadata": 12,
    "src/sextant/application/resolve/engines/fluent/rows.py::_write_variants": 11,
    "src/sextant/application/resolve/engines/fluent/row_parts.py::row_parts": 10,
    "src/sextant/application/resolve/engines/fluent/served_paths.py::served_path": 10,
    "src/sextant/application/resolve/engines/supertype_derived/matching.py::_bound": 10,
    "src/sextant/application/resolve/rules/parameter_rules.py::read_dependant": 10,
    "src/sextant/application/resolve/shapes/mounts.py::MountReader.__init__": 10,
    "src/sextant/application/resolve/shapes/shape_rows.py::rows_of": 10,
    "src/sextant/application/resolve/values/readers.py::producers_of": 10,
    "src/sextant/egress/export/manifest.py::write_manifest": 10,
    "src/sextant/api/analysis.py::_analyzed": 9,
    "src/sextant/api/analysis.py::_run_analyze": 9,
    "src/sextant/api/enrichment.py::enrich_outcome_of": 9,
    "src/sextant/application/resolve/rules/effective_annotations.py::_resolve_method": 9,
    "src/sextant/application/resolve/engines/fluent/class_views.py::_owner_rows": 9,
    "src/sextant/application/resolve/engines/fluent/served_paths.py::accepted_path": 9,
    "src/sextant/application/resolve/shapes/request_body.py::_body_parameter": 9,
}


def test_no_function_takes_more_parameters_than_listed():
    assert ratchet(import_graph.wide_functions(REPO / "src", LIMIT), WIDE, LIMIT) == []
