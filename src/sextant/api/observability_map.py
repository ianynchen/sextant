"""Reads the observability map a module's analysis wrote."""

import json
from pathlib import Path

from sextant.api.errors import NotAnalyzedError
from sextant.api.layout import _refuse_if_shared_folder, _workspace_dir_of
from sextant.application.boundary.observability import ObservabilityMap, observability_of


def observability(path: Path) -> ObservabilityMap:
    """Which boundary kinds this analysis could see, per kind and with the reasons — the
    library equivalent of reading `observability` out of `metadata.json` (FR-23). `path` is
    a module, its `.sextant` workspace, or an exported bundle directory.

    The map is the one the analysis RECORDED (a workspace's `metadata.json`, or a bundle's
    `manifest.json`, which copied it), returned as written and never re-derived. Only a file
    written before the map existed has none, and then it is computed from the measurements
    that file carries — the labelled degraded map, never an error.

    Raises `NotAnalyzedError` where `path` holds neither a bundle nor a workspace."""
    if (path / "manifest.json").is_file():
        document = path / "manifest.json"
    else:
        found = [one / "metadata.json" for one in (path, _workspace_dir_of(path, None))]
        document = next((one for one in found if one.is_file()), found[0])
    try:
        recorded = json.loads(document.read_text(encoding="utf-8"))
    except (OSError, ValueError) as refused:
        # Like `diff`, this takes a results folder: a folder of several modules names
        # each one (Android design M6).
        _refuse_if_shared_folder(path)
        raise NotAnalyzedError(
            f"no analysis found at {path} — run `sextant module analyze {path}` first."
        ) from refused
    if not isinstance(recorded, dict):
        raise NotAnalyzedError(
            f"{document} is not a JSON object — run `sextant module analyze {path}` again."
        )
    if isinstance(recorded.get("observability"), dict):
        return ObservabilityMap.from_json(recorded["observability"])
    return observability_of(recorded)
