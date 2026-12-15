"""Finds the archives that `.sextant.yml` lets a Maven module's reader open."""

from pathlib import Path
from xml.etree import ElementTree

from sextant.application.ports.detector import LibraryRoot
from sextant.ingress.detect.maven_pom import POM_NS
from sextant.ingress.detect.maven_repository import local_repository_archive, repository_layout
from sextant.ingress.detect.sextant_config import read_extract_libraries


def _no_version_reason(declared_as_a_dependency: bool) -> str:
    """Why a coordinate reached no version — the half of the gap that says what
    to do about it. Both answers end at the same remedy, which is why both name
    it: the three-segment form in `.sextant.yml` states the version outright and
    asks the POM nothing."""
    if declared_as_a_dependency:
        return (
            "this module declares the dependency in a form this detector does not read a "
            "version from (a managed version, a `${...}` property, or a classifier/type) "
            "— pin it as `groupId:artifactId:version`"
        )
    return (
        "this module's pom.xml declares no such dependency — declare it, or pin the "
        "version as `groupId:artifactId:version`"
    )


def library_roots_of(
    path: Path, pom: ElementTree.Element
) -> tuple[tuple[LibraryRoot, ...], tuple[str, ...]]:
    """The libraries `.sextant.yml` names, resolved to the archives Maven
    itself would put on this module's compile classpath — and, for every
    coordinate that resolved to nothing, that coordinate with the REASON.

    **Two pieces of Maven convention, no invention.** The VERSION is the
    author's own, where the coordinate carries a third segment, and
    otherwise the one this module's POM declares for that dependency —
    the only place the build states which release it compiles against.
    The ARCHIVE is then the local repository's own layout,
    `~/.m2/repository/<group as directories>/<artifact>/<version>/
    <artifact>-<version>.jar`, which is where a successful build — M02's
    stated prerequisite — has already left it.

    Anything not found is REPORTED **with its reason**, never guessed at:
    no version scanned for in the repository, no nearest match, no second
    location searched. The reason is the whole value of the report — "the
    POM declares no such dependency", "its version is a property this
    detector does not interpolate" and "the archive is not in the local
    repository" are three different things to go and do, and a bare
    coordinate would leave a reader to work out which. The three
    POM-side reasons are all reachable by pinning the version in
    `.sextant.yml` instead, which is what that form is for.
    """
    declared = read_extract_libraries(path)
    if not declared:
        return (), ()
    versions = _dependency_versions(pom)
    roots: list[LibraryRoot] = []
    unresolved: list[str] = []
    for entry in declared:
        group, artifact, *pinned = entry.split(":")
        coordinate = f"{group}:{artifact}"
        # A pinned version wins outright and asks the POM nothing: the
        # author stated which release to read, and that statement is the
        # escape hatch for every form below the detector cannot read.
        version = pinned[0] if pinned else versions.get(coordinate)
        if version is None:
            unresolved.append(f"{coordinate}: {_no_version_reason(coordinate in versions)}")
            continue
        archive = local_repository_archive(coordinate, version)
        if not archive.is_file():
            # The RELATIVE layout path, never the absolute one. This string
            # travels — metadata.json, the rendered gaps list, a published
            # bundle — and D00 §2's rule holds for every one of them: a path
            # under someone's home directory identifies nothing off the
            # machine that wrote it. The layout is the useful half anyway,
            # because it says where to look in whichever local repository
            # the reader has.
            unresolved.append(
                f"{coordinate}: no {version} archive in the local repository "
                f"(expected at {repository_layout(coordinate, version)})"
            )
            continue
        roots.append(LibraryRoot(coordinate=coordinate, version=version, archive=archive))
    return tuple(roots), tuple(unresolved)


def _dependency_versions(pom: ElementTree.Element) -> dict[str, str | None]:
    """Every `groupId:artifactId` this POM declares as a dependency, mapped
    to the version it states — or to `None` where that version is not one
    this detector can use.

    Present-with-`None` and absent are different answers, and the caller
    reports them differently: a dependency nobody declared is a coordinate
    that is not this module's library at all, while one declared in a form
    this detector cannot read is a library it could reach if the author
    pinned the version. Three such forms, none of them guessed at:

    * no `<version>` element — a parent POM or a BOM manages it, and THIS
      function reads the one pom;
    * a `${…}` property reference — interpolation is not done here either;
    * a `<classifier>` or a non-default `<type>` — the archive is then not
      `<artifact>-<version>.jar` at all, and composing that name anyway
      would name a file that either does not exist or is the wrong one.

    **The first two are reached by `maven_model.resolved_dependencies` and NOT by
    this function, and the split is deliberate rather than an oversight (F1).**
    This one answers a different question: which ARCHIVE to open for a
    `.sextant.yml` library opt-in, where a classifier or a non-jar type
    makes the file name wrong however well the version resolves. Routing it
    through the fuller resolution would widen library extraction on the same
    change that widened the dependency gate, with no measurement of either —
    so a library whose version only a parent manages still asks the author
    to pin it, and that shortfall is registered in `docs/open-issues.md`
    rather than closed by a change nobody sized.
    """
    versions: dict[str, str | None] = {}
    for dependency in pom.findall("m:dependencies/m:dependency", POM_NS):
        group = dependency.find("m:groupId", POM_NS)
        artifact = dependency.find("m:artifactId", POM_NS)
        if group is None or artifact is None or group.text is None or artifact.text is None:
            continue
        coordinate = f"{group.text.strip()}:{artifact.text.strip()}"
        version = dependency.find("m:version", POM_NS)
        declared = None if version is None or version.text is None else version.text.strip()
        if declared is not None and (
            "${" in declared
            or dependency.find("m:classifier", POM_NS) is not None
            or _non_default_type(dependency)
        ):
            declared = None
        versions[coordinate] = declared
    return versions


def _non_default_type(dependency: ElementTree.Element) -> bool:
    """A `<type>` other than Maven's own default. `jar` spelled out is the
    default written down, not a different artifact, so it must not read as
    one."""
    declared = dependency.find("m:type", POM_NS)
    return declared is not None and (declared.text or "").strip() not in ("", "jar")
