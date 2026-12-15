"""Exports a module's workspace as a bundle."""

import json
import re
from pathlib import Path

from sextant.api.layout import refuse_if_unanalyzed, workspace_dir_of
from sextant.api.module_identity import catalog_hash, module_commit_of, remote_of
from sextant.api.module_settings import redactor_for
from sextant.api.results import ExportResult
from sextant.egress.export.index import write_index
from sextant.egress.export.manifest import write_manifest
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace


def export_from_workspace(
    path: Path, *, workspace_dir: Path | None, out_dir: Path | None = None
) -> ExportResult:
    """`export`'s own composition, shared by the public `export()` and
    `cli/app.py`'s `module_export`. Reads what `analyze` left — it never
    re-analyzes (M08)."""
    resolved_workspace_dir = workspace_dir_of(path, workspace_dir)
    refuse_if_unanalyzed(path, resolved_workspace_dir)
    metadata_path = resolved_workspace_dir / "metadata.json"
    db_path = resolved_workspace_dir / "workspace.duckdb"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    commit = str(metadata["provenance"]["commit"])
    bundle_name = re.sub(r"[^A-Za-z0-9._-]", "-", str(metadata["module"]["id"])) + "@" + commit
    bundle = (out_dir or resolved_workspace_dir / "bundles") / bundle_name

    redactor = redactor_for(path)
    workspace = DuckDbWorkspace(db_path)
    try:
        tables = workspace.export_tables(bundle, redactor)
        facts_files = workspace.export_facts(bundle, redactor)
        # F8 §9.3 (W35). A third projection beside `graph/` and `render/`: the same rows,
        # joined to a file and a line, in the shape a machine reader greps. Derived from
        # the tables inside the same open workspace, so the index and the dataset it
        # indexes can never be two different runs.
        index_files = write_index(
            bundle,
            symbols=workspace.query("located_symbols"),
            documents=workspace.query("located_documents"),
            call_edges=workspace.query("call_edges"),
            implementations=workspace.query("implementations"),
            annotations=workspace.query("located_annotations"),
            endpoints=workspace.query("endpoints"),
            roots=workspace.query("roots"),
            shapes=workspace.query("shapes"),
            shape_fields=workspace.query("shape_fields"),
            source_roots=[str(root) for root in metadata["module"].get("source_roots", [])],
            module_root=path,
            redactor=redactor,
        )
    finally:
        workspace.close()

    # Both rendered documents travel with the bundle when `render` has
    # already produced them (2K design §6b) — copied verbatim, already
    # masked at the render exit.
    render_dir = resolved_workspace_dir / "render"
    shipped_render: list[str] = []
    for rendered in ("architecture.md", "architecture.html"):
        source = render_dir / rendered
        if source.is_file():
            (bundle / "render").mkdir(parents=True, exist_ok=True)
            (bundle / "render" / rendered).write_bytes(source.read_bytes())
            shipped_render.append(rendered)

    write_manifest(
        bundle / "manifest.json",
        metadata,
        source={"repo": remote_of(path), "commit": commit},
        # Copied from what `analyze` recorded. Recomputed ONLY for a workspace analysed before
        # `analyze` recorded it, whose metadata has no such key.
        catalog_hash=metadata.get("catalog_hash") or catalog_hash(catalogs_dir()),
        redaction_set_hash=redactor.rule_set_hash,
        module_commit=module_commit_of(path),
        tables=tables,
        facts_files=facts_files,
        render=shipped_render,
        index=index_files,
    )
    return ExportResult(bundle=bundle)


def export(path: Path) -> ExportResult:
    """Exports the workspace `analyze` left at `path` as a D06 bundle
    (Parquet plus a manifest) — the library equivalent of `sextant module
    export`. Raises `NotAnalyzedError` where the CLI would refuse for the
    same reason."""
    return export_from_workspace(path, workspace_dir=None)
