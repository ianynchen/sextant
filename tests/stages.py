"""Runs a stage out of the parts a test names, and builds the records the stage takes."""

from collections.abc import Sequence
from pathlib import Path

from sextant.application.ports.artifacts import ArtifactReader
from sextant.application.ports.catalogs import CatalogSource
from sextant.application.ports.descriptors import DescriptorInterpreter
from sextant.application.ports.detector import Detector
from sextant.application.ports.enrichment import EnrichmentAnswers
from sextant.application.ports.progress import Progress
from sextant.application.ports.scanner import Scanner
from sextant.application.ports.workspace import Workspace
from sextant.application.stages import analyze as _analyze
from sextant.application.stages import enrich as _enrich
from sextant.domain.redaction import Redactor


def analyze(
    path: Path,
    workspace: Workspace,
    detectors: Sequence[Detector],
    scanners: Sequence[Scanner],
    catalogs: CatalogSource,
    fact_root: Path,
    progress: Progress,
    readers: Sequence[ArtifactReader] = (),
    interpret: DescriptorInterpreter | None = None,
    **choices: object,
) -> _analyze.AnalyzeResult:
    return _analyze.analyze(
        path,
        workspace,
        _analyze.Adapters(detectors, scanners, catalogs, readers, interpret),
        fact_root,
        progress,
        _analyze.AnalyzeChoices(**choices),  # type: ignore[arg-type]
    )


def validate_and_finish(
    answers_text: str,
    workspace: Workspace,
    module_root: Path,
    redactor: Redactor,
    agent_name: str,
    model_name: str,
    instructions_hash: str,
    workspace_fingerprint: str,
    partial: bool = False,
    partial_reason: str | None = None,
    transcript: tuple[dict[str, object], ...] = (),
    run_at: str | None = None,
) -> _enrich.EnrichResult:
    return _enrich.validate_and_finish(
        EnrichmentAnswers(answers_text, list(transcript), partial, partial_reason),
        workspace,
        module_root,
        redactor,
        _enrich.RunLabel(agent_name, model_name, instructions_hash, workspace_fingerprint, run_at),
    )
