"""Where the composition root finds the files Sextant ships with.

Resolved through the installed package rather than from this file's position on
disk. `Path(__file__).parents[3]` assumed a source checkout: from a wheel it
points above `site-packages`, where neither the catalogs nor the extractor
exist — and a catalog directory that is merely absent globs to nothing, so a
packaged Sextant would report no endpoints and no skipped catalogs. That is the
failure capability reporting exists to prevent, arriving through packaging.

**The one implementation, full stop** (2N Task 5, §5b introduced it because
the library facade, `sextant.api`, needed these lookups and the import-linter
layering puts `api` BELOW `cli` — a lookup both sides needed could not live
inside the `cli` package alone; 2N Task 6 finished the move by retiring
`sextant.cli.resources`, the delegating copy that briefly existed for fix
round 1's `_package_root` whitebox reasons, once its one unique test —
`tests/cli/test_resources.py::test_a_missing_extractor_says_how_to_build_it`,
which whiteboxed `_package_root` with `monkeypatch.setattr` — was ported to
target THIS module's own `_package_root` instead, in
`tests/test_sextant_resources.py`). Every lookup below still takes an
optional `root`, defaulting to THIS module's `_package_root()` when omitted
(every real caller's own path, `sextant.api` included) — the parameter
remains as the seam that test uses to point at a directory with nothing in
it, without touching the installed package.
"""

import hashlib
import os
from functools import cache
from importlib import resources
from pathlib import Path


class MissingResourceError(FileNotFoundError):
    """A file Sextant ships with is not where the install put it."""


def catalogs_dir(root: Path | None = None) -> Path:
    """The built-in catalogs (D02 §6).

    One location, checkout and wheel alike, because they live inside the
    package — they travel with the code that interprets them or a version
    mismatch becomes possible. `root` overrides where "the package" is taken
    to be (module docstring); omitted, it is this module's own
    `_package_root()`.
    """
    package_root = root if root is not None else _package_root()
    directory = package_root / "catalogs"
    if not directory.is_dir():
        raise MissingResourceError(f"the built-in catalogs are not at {directory}")
    return directory


def extractor_jar(root: Path | None = None) -> Path:
    """The JVM extractor. ARCHITECTURE §9 ships it inside the distribution
    because version drift between extractor and loader is a silent correctness
    fault — the two must travel as one artifact.

    One location, like the catalogs: Gradle builds the jar straight into the
    package. It is git-ignored rather than committed, so a fresh clone has none
    until the extractor is built — which is why this reports the remedy instead
    of failing at install time. Making the wheel force-include it did exactly
    that, breaking `pip install -e .` on any clone. `root` — see `catalogs_dir`.
    """
    package_root = root if root is not None else _package_root()
    jar = package_root / "extractor-jvm" / "sextant-extractor.jar"
    if not jar.is_file():
        raise MissingResourceError(
            f"the JVM extractor is not at {jar} — build it with "
            "`cd extractor-jvm && ./gradlew build`"
        )
    return jar


def instructions_path(root: Path | None = None) -> Path:
    """The enrichment instructions document (2K design §5) — the text every
    `sextant module enrich` run reads as its system prompt, and whose sha256
    is the overlay's `instructions_hash`. Shipped inside the package, one
    location like the catalogs and the extractor: it travels with the code
    that reads it, so a version mismatch cannot happen. `root` — see
    `catalogs_dir`."""
    package_root = root if root is not None else _package_root()
    path = package_root / "enrich" / "INSTRUCTIONS.md"
    if not path.is_file():
        raise MissingResourceError(f"the enrichment instructions are not at {path}")
    return path


def typeshed_dir(root: Path | None = None) -> Path:
    """The pinned copy of typeshed the Python scanner reads (spec 2026-11-06 §3e): the
    standard library's type files and the stub packages of libraries that ship no types
    of their own. Fetched once, at development time, from the commit `COMMIT` names;
    Sextant downloads nothing when it runs. `root` — see `catalogs_dir`."""
    package_root = root if root is not None else _package_root()
    directory = package_root / "resources" / "typeshed"
    if not (directory / "COMMIT").is_file():
        raise MissingResourceError(f"the typeshed copy is not at {directory}")
    return directory


def stubs_dir(root: Path | None = None) -> Path:
    """The pinned type packages of libraries whose types typeshed does not hold, each folder
    laid out as typeshed's `stubs` are, by distribution name (`django`, the files of
    `django-stubs`). `root` — see `catalogs_dir`."""
    directory = (root if root is not None else _package_root()) / "resources" / "stubs"
    if not directory.is_dir():
        raise MissingResourceError(f"the type packages are not at {directory}")
    return directory


def libraries_dir(root: Path | None = None) -> Path:
    """The copy of the Python libraries that have a catalog, laid out as a `site-packages`
    folder: read where a project declares one of them and does not have it installed (spec
    2026-12-31). It is data beside the package, never imported. `root` — see `catalogs_dir`."""
    package_root = root if root is not None else _package_root()
    directory = package_root.parent / "sextant_libraries"
    if not (directory / "libraries.txt").is_file():
        raise MissingResourceError(f"the copy of the libraries is not at {directory}")
    return directory


def code_identity(root: Path | None = None) -> str:
    """A digest of Sextant's own code: every file of the installed package, by path and
    bytes. A re-run reuses facts and derived tables only where this is the same (OI-325,
    D01 §7): `sextant_version` moves on a release, and the code of a development checkout
    changes many times between two releases, so the version alone would keep a result the
    changed code no longer gives.

    Every file, not only the `.py` ones (OI-325 fix round 1): the derivations' `.sql`, the
    catalogs, the extractor jar and every other file the code runs or reads are code as
    much as the Python is, and a list of suffixes misses the next one. Three folders are left
    out: typeshed and the type packages beside it, whose 31 MB a scan keys by their own `COMMIT`
    and versions (`Libraries.identity`), and `__pycache__`, the interpreter's copy of the
    `.py` files, which it rewrites on its own.
    Worked out once per process and package root; the code does not change while it runs.
    `root` — see `catalogs_dir`."""
    return _code_identity(root if root is not None else _package_root())


@cache
def _code_identity(root: Path) -> str:
    types = {root / "resources" / "typeshed", root / "resources" / "stubs"}
    files: list[Path] = []
    for current, folders, names in os.walk(root):
        here = Path(current)
        # Not entered at all: the walk of the type files cost more than hashing the rest.
        folders[:] = [
            folder for folder in folders if folder != "__pycache__" and here / folder not in types
        ]
        files.extend(here / name for name in names)
    digest = hashlib.sha256()
    for path in sorted(files):
        relative = path.relative_to(root).as_posix().encode()
        data = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big") + relative)
        digest.update(len(data).to_bytes(8, "big") + data)
    return "sha256:" + digest.hexdigest()


def _package_root() -> Path:
    return Path(str(resources.files("sextant")))
