"""Builds the records that the document, `metadata.json` and a bundle are written from, out of the
lists a test names.

A test that is about one table names that table and nothing else: every other table the document
reads is given as an empty list here. The product never does that — a table nobody loaded is a
`KeyError` (`egress/render/section.py`)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sextant.application.ports.detector import ModuleModel
from sextant.application.ports.scanner import ScannerProvenance
from sextant.application.ports.workspace import Workspace
from sextant.application.query.trace import Trace
from sextant.application.resolve.base.run import SkippedCatalog
from sextant.application.resolve.passes.pipeline import ResolveReport
from sextant.application.stages.analyze import AnalyzeResult
from sextant.domain.enrichment import EnrichmentOverlay
from sextant.domain.redaction import Redactor
from sextant.egress.export import index as _index
from sextant.egress.export import manifest as _manifest
from sextant.egress.render import document as _document
from sextant.egress.render import metadata as _metadata
from sextant.egress.render.document_model import AssembledDocument
from sextant.egress.render.markdown_lines import markdown_document
from sextant.egress.render.section import DEFAULT_REDACTOR, Document

type Rows = Sequence[dict[str, object]]


@dataclass(frozen=True)
class Report:
    """What a resolve counted, and the rows it wrote."""

    facts_loaded: int
    endpoints: list[dict[str, object]] = field(default_factory=list)
    skipped_catalogs: list[SkippedCatalog] = field(default_factory=list)
    catalogs_run: dict[str, int] = field(default_factory=dict)
    coverage: dict[str, object] = field(default_factory=dict)
    shapes: list[dict[str, object]] = field(default_factory=list)
    scheduled_work: list[dict[str, object]] = field(default_factory=list)
    resolved_schedules: list[dict[str, object]] = field(default_factory=list)
    error_handlers: list[dict[str, object]] = field(default_factory=list)
    bean_conditions: list[dict[str, object]] = field(default_factory=list)
    bean_presence: list[dict[str, object]] = field(default_factory=list)
    symbol_beans: list[dict[str, object]] = field(default_factory=list)
    candidate_presence: list[dict[str, object]] = field(default_factory=list)
    endpoint_existence: list[dict[str, object]] = field(default_factory=list)
    config_existence: list[dict[str, object]] = field(default_factory=list)
    unexpanded_types: tuple[str, ...] = ()
    value_resolutions: int = 0


_ROWS = (
    "endpoints",
    "shapes",
    "scheduled_work",
    "resolved_schedules",
    "error_handlers",
    "bean_conditions",
    "bean_presence",
    "symbol_beans",
    "candidate_presence",
    "endpoint_existence",
    "config_existence",
)
_COUNTED = (
    "facts_loaded",
    "skipped_catalogs",
    "catalogs_run",
    "coverage",
    "unexpanded_types",
    "value_resolutions",
)


def report_with_rows(workspace: Workspace, report: ResolveReport) -> Report:
    """A resolve's report beside the rows the workspace holds after it."""
    return Report(
        **{name: getattr(report, name) for name in _COUNTED},
        **{name: workspace.query(name) for name in _ROWS},
    )


def _counts(report: Report) -> ResolveReport:
    return ResolveReport(
        endpoint_count=len(report.endpoints),
        **{name: getattr(report, name) for name in _COUNTED},
    )


def _rows(report: Report, **named: Rows) -> dict[str, Rows]:
    return {**{name: getattr(report, name) for name in _ROWS}, **named}


def assemble_module_document(
    module: ModuleModel,
    report: Report,
    commit: str,
    uncovered: tuple[str, ...] = (),
    shape_fields: Rows = (),
    type_hierarchy: Rows = (),
    resolved_config: Rows = (),
    open_questions: Rows = (),
    library_symbols: Rows = (),
    libraries_not_scanned: tuple[str, ...] = (),
    redactor: Redactor = DEFAULT_REDACTOR,
    overlay: EnrichmentOverlay | None = None,
    stale: frozenset[int] = frozenset(),
    traces: Sequence[Trace] = (),
    reachable_throws: Rows = (),
) -> AssembledDocument:
    return _document.assemble_module_document(
        Document(
            module=module,
            report=_counts(report),
            commit=commit,
            rows=_rows(
                report,
                shape_fields=shape_fields,
                type_hierarchy=type_hierarchy,
                resolved_config=resolved_config,
                open_questions=open_questions,
                library_symbols=library_symbols,
                reachable_throws=reachable_throws,
            ),
            uncovered=uncovered,
            libraries_not_scanned=libraries_not_scanned,
            traces=traces,
            redactor=redactor,
            overlay=overlay,
            stale=stale,
        )
    )


def render_module_document(
    module: ModuleModel, report: Report, commit: str, *args: object, **named: object
) -> str:
    """`architecture.md`: the markdown of the same assembly."""
    return markdown_document(
        assemble_module_document(module, report, commit, *args, **named)  # type: ignore[arg-type]
    )


def write_metadata(
    path: Path,
    module: ModuleModel,
    report: Report,
    scanners: Sequence[ScannerProvenance],
    commit: str,
    uncovered: tuple[str, ...] = (),
    resolved_config: Rows = (),
    schema_sources_not_compiled: tuple[str, ...] = (),
    descriptors_not_interpreted: tuple[str, ...] = (),
    libraries_not_scanned: tuple[str, ...] = (),
    detect_notes: tuple[str, ...] = (),
    catalog_hash: str | None = None,
) -> None:
    _metadata.write_metadata(
        path,
        AnalyzeResult(
            module,
            _counts(report),
            tuple(scanners),
            uncovered,
            schema_sources_not_compiled,
            descriptors_not_interpreted,
            libraries_not_scanned,
            detect_notes,
        ),
        _rows(report, resolved_config=resolved_config),
        commit,
        catalog_hash,
    )


def write_index(
    bundle: Path,
    *,
    symbols: Rows,
    documents: Rows,
    call_edges: Rows,
    implementations: Rows,
    annotations: Rows,
    endpoints: Rows,
    roots: Rows,
    shapes: Rows,
    shape_fields: Rows,
    source_roots: Sequence[str],
    module_root: Path,
    redactor: Redactor,
) -> list[str]:
    return _index.write_index(
        bundle,
        {
            "located_symbols": symbols,
            "located_documents": documents,
            "call_edges": call_edges,
            "implementations": implementations,
            "located_annotations": annotations,
            "endpoints": endpoints,
            "roots": roots,
            "shapes": shapes,
            "shape_fields": shape_fields,
        },
        source_roots=source_roots,
        module_root=module_root,
        redactor=redactor,
    )


def write_manifest(
    path: Path,
    metadata: dict[str, object],
    source: dict[str, object],
    catalog_hash: str,
    redaction_set_hash: str,
    module_commit: str,
    tables: list[str],
    facts_files: int,
    render: Sequence[str] = (),
    index: Sequence[str] = (),
) -> None:
    _manifest.write_manifest(
        path,
        metadata,
        source,
        catalog_hash,
        redaction_set_hash,
        module_commit,
        _manifest.Contents(tables, facts_files, render, index),
    )
