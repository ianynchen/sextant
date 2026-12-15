"""Reads the identities a module's results are stamped with."""

import hashlib
import subprocess
from pathlib import Path


def _git(path: Path, *args: str) -> str:
    """One git query, or `"unknown"` — also when no `git` binary exists at all
    (a slim CI container), which `subprocess.run` raises as `OSError` rather
    than reporting as a non-zero exit."""
    try:
        result = subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "unknown"
    return result.stdout.strip() or "unknown"


def _commit_of(path: Path) -> str:
    return _git(path, "rev-parse", "--short", "HEAD")


def _remote_of(path: Path) -> str:
    return _git(path, "remote", "get-url", "origin")


def _module_commit_of(path: Path) -> str:
    return _git(path, "log", "-1", "--format=%H", "--", ".")


def _catalog_hash(catalogs: Path) -> str:
    """The identity of the framework knowledge a run was produced with: every file
    under the catalogs folder, by its path from that folder and its bytes, in sorted
    order.

    The model folders beside the catalogs (`shape-models/`, D02 §1b; `bean-models/`,
    §1c; `step-models/`, spec 2026-09-21 §5; `value-models/`, §1f; `client-models/`,
    spec 2026-10-26 §3g; `server-models/` and `type-models/`) hold knowledge no catalog
    repeats, so an edit to any of them is an edit to what the run read. The whole tree
    is walked rather than a list of folders: the list named five and missed
    `server-models/` and `type-models/`, which `yaml_source` reads, so a re-run kept a
    resolve its changed `server.servlet.context-path` rule would not give (OI-325 fix
    round 1). A folder added later is walked without this function changing. The path
    is included, not just the file name, so a model and a catalog of the same name
    cannot collide; each part is prefixed by its length, so two trees cannot spell one
    stream of bytes.
    """
    digest = hashlib.sha256()
    for path in sorted(catalogs.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(catalogs).as_posix().encode("utf-8")
        data = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big") + relative)
        digest.update(len(data).to_bytes(8, "big") + data)
    return "sha256:" + digest.hexdigest()
