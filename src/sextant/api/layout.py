"""Finds a module's analysis results on disk."""

import json
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from sextant.api.errors import NotAnalyzedError
from sextant.domain.version import FACT_SCHEMA_VERSION, GRAPH_SCHEMA_VERSION, SEXTANT_VERSION


def _modules_json_path(path: Path) -> Path:
    """`modules.json`'s own location (ARCHITECTURE §8's file layout:
    `<repo-root>/.sextant/modules.json`) — named once so the write site in
    `_analyze_reactor` and the read site in `_refuse_if_unanalyzed`'s
    refusal cannot drift apart."""
    return path / ".sextant" / "modules.json"


def _workspace_dir_of(
    path: Path, workspace_dir: Path | None, results_name: str | None = None
) -> Path:
    """Where the results of the module at `path` go — the one place that states the
    layout (Android design M6). `workspace_dir` when the caller gives one
    (`--workspace`). Else `<path>/.sextant/<results_name>` for a module whose folder
    holds more than one module, and `<path>/.sextant` for a module alone in its folder."""
    if workspace_dir is not None:
        return workspace_dir
    if results_name is not None:
        return path / ".sextant" / results_name
    return path / ".sextant"


# What one module's analysis, render, enrich and export write at the top of its results
# folder. A repository root's `.sextant` also holds `modules.json`, `system.duckdb` and the
# system document, so a removal names these and nothing else. `bundles/` is kept: an export
# is read only where a person names it, never as the current analysis.
_MODULE_RESULT_FILES = (
    "workspace.duckdb",
    "workspace.duckdb.wal",
    "metadata.json",
    "enrich-brief.json",
    "enrich-instructions.md",
    "enrich-transcript.jsonl",
)
_MODULE_RESULT_FOLDERS = ("facts",)
_MODULE_RENDERED = ("architecture.md", "architecture.html")


def _remove_other_layout(path: Path, results_name: str | None) -> None:
    """Removes the results the OTHER layout left in `<path>/.sextant` (Android design
    M6), so a single-module command never reads them as current. A module written to
    `<path>/.sextant/<results_name>` removes the one-module results at the top of
    `<path>/.sextant`. A module written to `<path>/.sextant` removes each sub-folder that
    holds a `workspace.duckdb`. Call it only for the default location, never for a
    `--workspace` the caller named."""
    sextant = _workspace_dir_of(path, None)
    if not sextant.is_dir():
        return
    if results_name is None:
        for child in sextant.iterdir():
            if child.is_dir() and (child / "workspace.duckdb").is_file():
                shutil.rmtree(child)
        return
    _remove_module_results(sextant)


def _remove_module_results(folder: Path) -> None:
    """Removes the results of one module from `folder`: the named files and folders above,
    and nothing else. A repository root's `modules.json`, `system.duckdb` and system
    document stay."""
    for name in _MODULE_RESULT_FILES:
        (folder / name).unlink(missing_ok=True)
    for name in _MODULE_RESULT_FOLDERS:
        if (folder / name).is_dir():
            shutil.rmtree(folder / name)
    for name in _MODULE_RENDERED:
        (folder / "render" / name).unlink(missing_ok=True)


def _results_of(root: Path, entry: Mapping[str, object]) -> Path:
    """The results folder of one `modules.json` row, for the repository at `root`
    (Android design M6): the row's `results`, which is relative to `root`. A row
    without it was written before the key existed, and means `<dir>/.sextant`."""
    results = entry.get("results")
    if results:
        return root / str(results)
    return _workspace_dir_of(root / str(entry.get("dir") or ""), None)


def _modules_sharing(workspace_dir: Path) -> list[tuple[str, Path]]:
    """The modules whose results are in sub-folders of `workspace_dir`, as
    `(module id, results folder)` sorted by id — empty where `workspace_dir`
    holds one module's results itself, or none (Android design M6). A
    single-module command at a folder of several modules uses this to name each
    one; it never picks one."""
    if (workspace_dir / "workspace.duckdb").is_file() or not workspace_dir.is_dir():
        return []
    found = []
    for results in sorted(workspace_dir.iterdir()):
        if not (results / "workspace.duckdb").is_file():
            continue
        try:
            metadata = json.loads((results / "metadata.json").read_text(encoding="utf-8"))
            module_id = str(metadata["module"]["id"])
        except (OSError, ValueError, KeyError, TypeError):
            # An analysis that did not finish writing: its folder name identifies it.
            module_id = results.name
        found.append((module_id, results))
    return sorted(found)


def _refuse_if_shared(
    path: Path, workspace_dir: Path, how: Callable[[Path], str], then: str = ""
) -> None:
    """Refuses a single-module command at a folder that holds several modules'
    results (Android design M6). It names each module with `how(results folder)`,
    the way to give that module to this command, and adds `then` after the list."""
    sharing = _modules_sharing(workspace_dir)
    if sharing:
        listed = ", ".join(f"{module_id} ({how(results)})" for module_id, results in sharing)
        raise NotAnalyzedError(f"{path} holds {len(sharing)} modules: {listed}{then}")


def _refuse_if_shared_folder(path: Path) -> None:
    """The refusal of `_refuse_if_shared` for a command that takes a results folder
    itself (`diff`, `observability`): `path` is the module folder or its `.sextant`."""
    for folder in (path, _workspace_dir_of(path, None)):
        _refuse_if_shared(path, folder, str, " — pass the results folder itself")


def _stale_stamps(metadata: dict[str, Any]) -> tuple[str, ...]:
    """Which of the three stamps `metadata.json` carries disagree with the
    build now running — empty for a workspace this build could have written
    (OI-24, D01 §7).

    **The rule was documentation until here.** D01 §7 says every result
    records what produced it and *"any Sextant version change re-derives,
    because derivation logic may have changed and there is no cheap way to
    know"*, and its table gives `graph_schema_version` (derived tables) and
    `fact_schema_version` (facts, and everything after) their own
    invalidation costs. All three were WRITTEN — by `egress/render/metadata.py`
    — and read back for comparison by nothing, so the gate below checked only
    that two files exist.

    **Compared, never repaired.** A mismatch is answered by a refusal naming
    the stamp, not by a silent re-analysis: re-deriving inside a `render`
    would make the verb that promises to read what `analyze` left behind
    (M00's "no analysis" rule) the one that quietly re-runs the pipeline. The
    reader is told which stamp moved and what to run.

    An ABSENT stamp is a mismatch, not an exemption. `write_metadata` has
    always written all three, so a document missing one was written by
    something else — and treating `None` as "close enough" is exactly the
    silent acceptance this exists to stop.
    """
    provenance = metadata.get("provenance", {})
    recorded = (
        # `schema_version` at the top level, not under `provenance`:
        # `write_metadata` puts the graph stamp there, and D01 §7's table
        # calls it the workspace's own rather than a document's.
        ("graph_schema_version", metadata.get("schema_version"), GRAPH_SCHEMA_VERSION),
        ("sextant_version", provenance.get("sextant_version"), SEXTANT_VERSION),
        ("fact_schema_version", provenance.get("fact_schema_version"), FACT_SCHEMA_VERSION),
    )
    return tuple(
        f"{name} is {found!r}, this build is {running!r}"
        for name, found, running in recorded
        if found != running
    )


def _refuse_if_unanalyzed(
    path: Path,
    workspace_dir: Path,
    how: Callable[[Path], str] = lambda results: f"--workspace {results}",
) -> None:
    """The `no analysis found` refusal `render`/`enrich`/`export` share
    (M00's "no analysis" rule). Widened for a multi-module root (2M design
    §2): `modules.json`'s presence with no per-module workspace at
    `workspace_dir` means the caller pointed at the reactor root rather than
    at one of the modules it names, so the refusal reads out that list
    instead of the generic message.

    **And widened again for a STALE one** (OI-24). A workspace whose stamps
    do not match this build is refused here rather than read: its derived
    tables were built by different derivation logic, and a table this build
    added is simply absent from it — which reads as a module that has none,
    not as a workspace that predates the table. `## Traces` is the first
    section where that becomes a wrong answer a reader would act on rather
    than a silence nobody could see.
    """
    metadata_path = workspace_dir / "metadata.json"
    db_path = workspace_dir / "workspace.duckdb"
    if metadata_path.is_file() and db_path.is_file():
        stale = _stale_stamps(json.loads(metadata_path.read_text(encoding="utf-8")))
        if stale:
            raise NotAnalyzedError(
                f"the analysis at {workspace_dir} was produced by a different Sextant "
                f"build ({'; '.join(stale)}), so its derived tables are a different "
                f"vintage from this one — re-run `sextant module analyze {path}`."
            )
        return
    _refuse_if_shared(path, workspace_dir, how)
    modules_path = _modules_json_path(path)
    if modules_path.is_file():
        modules = json.loads(modules_path.read_text(encoding="utf-8"))["modules"]
        dirs = ", ".join(sorted(str(module["dir"]) for module in modules))
        raise NotAnalyzedError(
            f"{path} is a multi-module root; analyze it, then run this command against "
            f"one of: {dirs}"
        )
    raise NotAnalyzedError(
        f"no analysis found at {workspace_dir} — run `sextant module analyze {path}` first."
    )


def _results_name_of(path: Path, workspace_dir: Path | None) -> str | None:
    """The `results_name` of the module whose results are in `workspace_dir` (Android
    design M7): the folder name where `workspace_dir` is a sub-folder of
    `<path>/.sextant`, else `None`. It picks the module's description file."""
    if workspace_dir is None:
        return None
    if workspace_dir.resolve().parent == _workspace_dir_of(path, None).resolve():
        return workspace_dir.name
    return None
