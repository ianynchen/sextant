"""Reads the classpath file that Maven wrote for one module."""

import os
from dataclasses import dataclass
from pathlib import Path

from sextant.application.ports.detector import LibraryRoot
from sextant.ingress.detect.maven_pom import (
    POM_NS,
    coordinates_of,
    parent_pom_of,
    parsed_pom,
    required_text,
)

# Where `dependency:build-classpath` writes. RELATIVE, so Maven resolves it against each
# module's own basedir and a reactor run leaves one file per module under the build output
# directory every checkout already ignores.
CLASSPATH_FILE = Path("target") / "sextant-classpath.txt"


@dataclass(frozen=True)
class _ResolvedClasspath:
    """One module's compile classpath as MAVEN resolved it (spec 2026-10-21 §3b): the jars
    under the local repository as archives with the coordinate and version their path
    spells, the reactor siblings it lists as `target/classes` directories, and every entry
    that is neither — named, so a reader can see what the resolved set left unnamed."""

    archives: tuple[LibraryRoot, ...]
    versions: dict[str, str]
    siblings: tuple[LibraryRoot, ...]
    unresolvable: tuple[str, ...]


def classpath_is_current(module_dir: Path) -> bool:
    """Spec §3d: the file is re-used while it is newer than every POM this module's
    model is read from — its own, and each ancestor on disk up the `<parent>` chain. A
    published parent in the local repository never changes, so it is not consulted."""
    file = module_dir / CLASSPATH_FILE
    if not file.is_file():
        return False
    written = file.stat().st_mtime
    return all(pom.stat().st_mtime <= written for pom in _poms_read(module_dir))


def _poms_read(module_dir: Path) -> list[Path]:
    poms = [module_dir / "pom.xml"]
    pom = parsed_pom(poms[0])
    here = module_dir
    repository = (Path.home() / ".m2" / "repository").resolve()
    while pom is not None and len(poms) < 32:
        parent = pom.find("m:parent", POM_NS)
        if parent is None:
            break
        located, pom, _reason = parent_pom_of(parent, here)
        if located is None or located.resolve().is_relative_to(repository):
            break
        poms.append(located)
        here = located.parent
    return poms


def from_maven(
    path: Path, classpath_reason: str | None
) -> "tuple[_ResolvedClasspath | None, str | None]":
    """This module's resolved classpath, or the reason it has none: the analysis-wide
    reason where Maven was not asked or did not answer, else that Maven ran and still
    wrote nothing current for THIS module (a `-pl` run that did not reach it)."""
    if classpath_reason is not None:
        return None, classpath_reason
    if not (path / "target" / "classes").is_dir():
        return None, (
            f"nothing is built under {path / 'target' / 'classes'}, so there is no "
            "classpath to read for"
        )
    if not classpath_is_current(path):
        return None, (
            f"Maven wrote no current {CLASSPATH_FILE.as_posix()} for this module, so the "
            "dependency set is what the POM declares"
        )
    return _classpath_entries(path / CLASSPATH_FILE), None


def _classpath_entries(file: Path) -> _ResolvedClasspath:
    """The file `dependency:build-classpath` wrote, read — never interpreted. A jar under
    the local repository names its coordinate and version by the layout
    `maven_repository.repository_layout` spells (`<group dirs>/<artifact>/<version>/<file>`);
    a directory is a reactor sibling's output, named by ITS OWN POM; anything else is
    reported by its path with the reason, the way Gradle's path-only entries are."""
    repository = (Path.home() / ".m2" / "repository").resolve()
    archives: list[LibraryRoot] = []
    versions: dict[str, str] = {}
    siblings: dict[str, LibraryRoot] = {}
    unresolvable: list[str] = []
    for raw in file.read_text(encoding="utf-8").strip().split(os.pathsep):
        entry = Path(raw.strip())
        if not raw.strip():
            continue
        if entry.is_dir():
            sibling = _sibling_root_of(entry)
            if sibling is not None:
                siblings.setdefault(sibling.coordinate, sibling)
            else:
                unresolvable.append(
                    f"{entry}: a directory on the compile classpath that is not a reactor "
                    "module's own target/classes, so it has no coordinate this analysis "
                    "can name"
                )
            continue
        try:
            relative = entry.resolve().relative_to(repository)
        except ValueError:
            unresolvable.append(
                f"{entry}: on the compile classpath but outside the local repository, so "
                "it has no coordinate this analysis can name"
            )
            continue
        if len(relative.parts) < 4 or entry.suffix != ".jar" or not entry.is_file():
            unresolvable.append(f"{entry}: not a jar in the local repository's layout")
            continue
        *group, artifact, version, _name = relative.parts
        coordinate = f"{'.'.join(group)}:{artifact}"
        archives.append(LibraryRoot(coordinate=coordinate, version=version, archive=entry))
        versions.setdefault(coordinate, version)
    return _ResolvedClasspath(
        archives=tuple(archives),
        versions=versions,
        siblings=tuple(siblings[key] for key in sorted(siblings)),
        unresolvable=tuple(unresolvable),
    )


def _sibling_root_of(classes: Path) -> LibraryRoot | None:
    """A `<module>/target/classes` directory as the library root
    `maven_reactor.sibling_roots` would have made of it: coordinate and version from the
    module's own POM, never from the directory name. None where the directory is not that
    shape or holds no class."""
    if classes.name != "classes" or classes.parent.name != "target":
        return None
    module_dir = classes.parent.parent
    pom = parsed_pom(module_dir / "pom.xml")
    if pom is None or not any(classes.rglob("*.class")):
        return None
    coordinate = coordinates_of(pom)
    if coordinate is None:
        return None
    version = required_text(pom, "version", module_dir, inherited=True)
    return LibraryRoot(coordinate=coordinate, version=version or "unversioned", archive=classes)
