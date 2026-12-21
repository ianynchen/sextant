"""Renders a module's document from its workspace."""

import json
from pathlib import Path
from typing import Any, cast

from pydantic import ValidationError

from sextant.api.errors import ConfigurationError
from sextant.api.layout import refuse_if_unanalyzed, results_name_of, workspace_dir_of
from sextant.api.module_identity import commit_of
from sextant.api.module_settings import redactor_for
from sextant.api.results import RenderResult
from sextant.api.rows import rows_of
from sextant.application.enrich.validate import stale_claims
from sextant.application.ports.detector import ModuleModel
from sextant.application.query.trace import traces_of
from sextant.application.resolve.base.run import SkippedCatalog
from sextant.application.resolve.passes.pipeline import ResolveReport, report_of
from sextant.domain.enrichment import EnrichmentOverlay, enrichment_file, load_overlay
from sextant.domain.redaction import Redactor
from sextant.egress.render.claim_interleave import ClaimRedactionError
from sextant.egress.render.document import assemble_module_document
from sextant.egress.render.document_model import AssembledDocument
from sextant.egress.render.html import html_document
from sextant.egress.render.markdown_lines import markdown_document
from sextant.egress.render.section import Document
from sextant.egress.render.sections import DOCUMENT_READS
from sextant.storage.duckdb.workspace import DuckDbWorkspace


def _overlay_for(path: Path, results_name: str | None = None) -> EnrichmentOverlay | None:
    """The module's enrichment overlay, or `None` where it has none (2K
    design §6). An overlay that is present and malformed becomes the message
    a caller reads, for the reason `redactor_for` turns a bad `redact:`
    section into one: it is Sextant's own program artifact written wrong,
    and a stack trace would report it as a crash in the tool."""
    try:
        return load_overlay(path, results_name)
    except ValidationError as refused:
        raise ConfigurationError(
            f"{enrichment_file(path, results_name)} is not a valid overlay: {refused}"
        ) from refused


def _reconstructed_report(
    path: Path, workspace: DuckDbWorkspace, metadata: dict[str, Any]
) -> tuple[ModuleModel, ResolveReport]:
    """`analyze`'s own `ModuleModel`/`ResolveReport`, read back from
    `metadata.json` and the workspace rather than re-derived — the "no
    analysis" rule (M00) `render` and `enrich` both keep: neither
    re-detects, re-scans, or re-resolves."""
    module_info = metadata["module"]
    reconstructed = ModuleModel(
        module_id=module_info["id"],
        coordinates=module_info["id"],
        version="unknown",
        root=path,
        kind=module_info["kind"],
        languages=frozenset(module_info["languages"]),
        source_roots=(),
        output_dirs=(),
        libraries_not_resolved=tuple(metadata.get("libraries_not_resolved", [])),
        # Absent from a `metadata.json` written before 2026-10-21, and then the declared
        # set is what that analysis had — which is what the defaults say.
        dependency_source=module_info.get("dependency_source", "declared"),
        dependency_source_reason=module_info.get("dependency_source_reason"),
    )
    skipped_catalogs = [
        SkippedCatalog(
            skipped["catalog_id"],
            tuple(skipped["missing_capabilities"]),
            # Absent from a `metadata.json` written before 2026-10-22; nothing was recorded.
            tuple(skipped.get("feeds", ())),
            # Absent before the final review of 2026-10-22: `None`, which the map counts
            # as a gap and says so.
            skipped.get("cause"),
        )
        for skipped in metadata.get("skipped_catalogs", [])
    ]
    report = report_of(
        workspace,
        facts_loaded=cast(int, workspace.query("facts")[0]["facts"]),
        skipped_catalogs=skipped_catalogs,
        # Absent from a `metadata.json` written before 2026-10-22.
        catalogs_run=metadata.get("catalogs_run", {}),
        unexpanded_types=tuple(metadata.get("shapes", {}).get("unexpanded_types", [])),
        # What `--shadow` recorded belongs to the run that recorded it, and no document says it.
        value_resolutions=0,
    )
    return reconstructed, report


def assembled_sections(
    path: Path,
    workspace: DuckDbWorkspace,
    metadata: dict[str, Any],
    redactor: Redactor,
    overlay: EnrichmentOverlay | None,
    stale: frozenset[int],
) -> tuple[AssembledDocument, str]:
    """One assembly, called by both `render` and `enrich` (2K design §8:
    "the same code path, so the two can never disagree").

    It passes no display choice down at all: there is one document, the
    complete one, for the person and for the model alike. `render --brief`
    was the one exception and was deleted rather than repaired (GUIDELINES
    §8.4's audit list) — it drew a prefix of `## Traces` in table order, which
    is an arbitrary cut presented as a reduced document."""
    reconstructed, report = _reconstructed_report(path, workspace, metadata)
    sections = assemble_module_document(
        Document(
            module=reconstructed,
            report=report,
            commit=commit_of(path),
            rows=rows_of(workspace, DOCUMENT_READS),
            uncovered=tuple(metadata.get("uncovered", [])),
            libraries_not_scanned=tuple(metadata.get("libraries_not_scanned", [])),
            # The walk runs HERE, at the composition root, and its answer is
            # handed to the renderer as data (2Q `G4`/`I3`). `traces_of` reads the
            # workspace once for all roots — the three projections it builds are
            # the expensive part and the walk itself is not — and `egress` never
            # sees a workspace at all, which is what keeps "Egress is read-only"
            # true of a section whose whole content is a graph traversal.
            #
            # Not "re-analysis" in M00's sense: `roots`, `call_edges` and
            # `return_flows` are rows `analyze` already derived, and this reads
            # them exactly as the sections' rows are read back above.
            traces=traces_of(workspace),
            redactor=redactor,
            overlay=overlay,
            stale=stale,
        )
    )
    return sections, reconstructed.module_id


def write_rendered_outputs(
    workspace_dir: Path, sections: AssembledDocument, module_id: str
) -> tuple[Path, Path]:
    render_dir = workspace_dir / "render"
    render_dir.mkdir(parents=True, exist_ok=True)
    markdown_target = render_dir / "architecture.md"
    markdown_target.write_text(markdown_document(sections), encoding="utf-8")
    html_target = render_dir / "architecture.html"
    html_target.write_text(html_document(sections, module_id), encoding="utf-8")
    return markdown_target, html_target


def stale_of(
    overlay: EnrichmentOverlay | None, workspace: DuckDbWorkspace, path: Path, redactor: Redactor
) -> frozenset[int]:
    """The positions in `overlay.claims` whose referents no longer exist
    against `workspace` as it stands now (2K design §6) — empty where there
    is no overlay at all."""
    if overlay is None:
        return frozenset()
    return frozenset(refusal.index for refusal in stale_claims(overlay, workspace, path, redactor))


def render_from_workspace(path: Path, *, workspace_dir: Path | None) -> RenderResult:
    """`render`'s own composition, shared by the public `render()` and
    `cli/app.py`'s `module_render`. Reads the workspace `analyze` left
    behind — it never re-detects, re-scans, or re-resolves (M00).

    It takes no display flag: there is one document and it is the complete
    one (GUIDELINES §8.4)."""
    resolved_workspace_dir = workspace_dir_of(path, workspace_dir)
    refuse_if_unanalyzed(path, resolved_workspace_dir)
    metadata_path = resolved_workspace_dir / "metadata.json"
    db_path = resolved_workspace_dir / "workspace.duckdb"

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    redactor = redactor_for(path)
    overlay = _overlay_for(path, results_name_of(path, workspace_dir))

    workspace = DuckDbWorkspace(db_path)
    try:
        try:
            stale = stale_of(overlay, workspace, path, redactor)
            sections, module_id = assembled_sections(
                path, workspace, metadata, redactor, overlay, stale
            )
        except ClaimRedactionError as refused:
            raise ConfigurationError(str(refused)) from refused
        markdown_target, html_target = write_rendered_outputs(
            resolved_workspace_dir, sections, module_id
        )
    finally:
        workspace.close()
    return RenderResult(markdown=markdown_target, html=html_target)


def render(path: Path) -> RenderResult:
    """Renders the workspace `analyze` left at `path` — the library
    equivalent of `sextant module render`. Raises `NotAnalyzedError` where
    the CLI would refuse for the same reason, `ConfigurationError` for a bad
    `.sextant.yml`/overlay.

    There is one document and it is the complete one: this function carries
    no display parameter, and `## Traces` draws every trace."""
    return render_from_workspace(path, workspace_dir=None)
