"""Compares the boundaries of two analyzed sides."""

import json
from pathlib import Path

from sextant.api.errors import DiffRefusedError, NotAnalyzedError
from sextant.api.layout import _refuse_if_shared_folder, _workspace_dir_of
from sextant.api.module_settings import _redactor_for
from sextant.api.results import DiffOptions, DiffResult
from sextant.application.boundary.diff import DiffRefused, diff_sources
from sextant.application.boundary.source import BoundarySource, NotABoundarySource
from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.read_only import open_read_only

_DEFAULT_DIFF_OPTIONS = DiffOptions()


def _side_redactor(path: Path, side: BoundarySource) -> Redactor:
    """The exit one diff side is masked through: the built-ins for a bundle (masked at
    export; its recorded hash is what it is compared on), its module's own for a workspace.

    A workspace is its module's only where it IS that module's `.sextant` — the layout
    `analyze` writes by default. One placed by `--workspace DIR` has `DIR.parent` above it,
    which is not known to be the module, and reading that directory's `.sextant.yml` (or
    none) would mask the side by rules nobody declared for it: refused, by name."""
    if side.is_bundle:
        return Redactor.from_rules()
    root = side.module_root
    # A results sub-folder (`<module>/.sextant/<name>`, Android design M6) is one level
    # deeper: its module is the folder that holds that `.sextant`.
    if root is not None and root.name == ".sextant":
        root = root.parent
    if root is None or path.resolve() not in (
        root.resolve(),
        _workspace_dir_of(root, None).resolve(),
        _workspace_dir_of(root, None, path.name).resolve(),
    ):
        raise DiffRefusedError(
            f"cannot diff {path}: it is a workspace outside its module's `.sextant` "
            "directory, so which `.sextant.yml` names its redaction rules is unknown — "
            "diff `<module>`, `<module>/.sextant` or `<module>/.sextant/<name>`"
        )
    return _redactor_for(root)


def diff(
    a: Path,
    b: Path,
    *,
    options: DiffOptions = _DEFAULT_DIFF_OPTIONS,
    out: Path | None = None,
) -> DiffResult:
    """What changed at the boundary from `a` to `b`, two analyses of one module
    — the library equivalent of `sextant module diff`. Each side is a module,
    its `.sextant` workspace, or an exported bundle directory.

    Each side is masked under its OWN rules (spec §3d): a workspace side's module's
    `.sextant.yml` (`_redactor_for` at its module root, exactly as `export` would mask it),
    a bundle side's the rules its exporter recorded, the bundle being masked already. Two
    sides whose rule sets differ are refused like the other producer stamps; allowed, both
    are masked by the union of the two — except that a BUNDLE side's own extra `redact:`
    rules cannot be applied to the other side, because only their hash travels in its
    manifest. When `out` is given the diff's JSON is written there, parents created.

    Raises `NotAnalyzedError` where a side is neither a workspace nor a bundle (naming what
    was looked for — a bundle exported by an older Sextant lacks a table), and
    `DiffRefusedError` where the two cannot be compared or a workspace side sits outside
    its module's `.sextant` directory, so no `.sextant.yml` is known to mask it. Both sides
    are opened read-only and closed before returning."""
    sources: list[BoundarySource] = []
    try:
        for path in (a, b):
            try:
                sources.append(BoundarySource.open(path, open_read_only))
            except NotABoundarySource as refused:
                # `diff` takes a results folder, not `--workspace`, so a folder of several
                # modules names each results folder to give it (Android design M6).
                _refuse_if_shared_folder(path)
                raise NotAnalyzedError(
                    f"cannot diff {path}: {refused.looked_for} — analyze the module "
                    f"(`sextant module analyze`), or export the bundle again with this Sextant."
                ) from refused
        redactors = [_side_redactor(path, side) for path, side in zip((a, b), sources)]
        try:
            found = diff_sources(
                sources[0],
                sources[1],
                redactors[0],
                redactors[1],
                allow_producer_change=options.allow_producer_change,
            )
        except DiffRefused as refused:
            raise DiffRefusedError(str(refused)) from refused
    finally:
        for source in sources:
            source.close()

    if out is None:
        return DiffResult(diff=found, written=None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(found.to_json(), sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return DiffResult(diff=found, written=out)
