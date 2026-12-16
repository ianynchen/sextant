"""Turns the document `sextant-model.init.gradle` wrote into a `RepositoryModel`."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from sextant.application.ports.detector import LibraryRoot, ModuleModel, RepositoryModel
from sextant.domain.symbols import NOT_APPLICABLE
from sextant.ingress.detect.conventions import (
    CONTAINER_FILES,
    RESOURCE_SCHEMA_SUFFIXES,
    SOURCE_SCHEMA_NAMES,
)
from sextant.ingress.detect.sextant_config import read_extract_libraries

_COMPOSITE_BUILD_NOTE_PREFIX = "composite build: included builds not analyzed: "


class _Identity(NamedTuple):
    """A project's module id, the `<package> <version>` its symbols carry, whether it
    has Maven coordinates at all, and the name of the folder its results go in when the
    part is built in more than one version (`_identity`)."""

    module_id: str
    coordinates: str
    version: str
    published: bool
    results_name: str | None


def _records_by_path(reactor: Sequence[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """The reactor's records by project path. A path can hold more than one record: a
    part built in more than one version writes one record per version (Android design
    M1)."""
    by_path: dict[str, list[dict[str, Any]]] = {}
    for record in reactor:
        by_path.setdefault(str(record["path"]), []).append(record)
    return by_path


def repository_model(path: Path, data: dict[str, Any], wrapper_note: str | None) -> RepositoryModel:
    """The init script's own JSON, translated into a `RepositoryModel` —
    pulled out of `GradleDetector.detect` so the unit suite drives it straight from a
    CAPTURED document (2M design §4: "no Gradle invocation in unit
    tests"), the same separation `GradleDetector._invoke` keeps for the
    subprocess half. A key the init script's own schema promises but this
    JSON does not carry (2M Task 3 fix round 1, I6) is a named refusal,
    not a bare `KeyError` reading as a crash in the tool.

    The root project (Gradle's own `:` path) is never itself a
    `ModuleModel`, the same way an aggregation-only POM's own element
    never becomes one (2M design §2) — only when it names no OTHER
    project is it the sole module, exactly as a single-module Gradle
    build (no settings file) has none to name. A root project with more than one
    record is then more than one module, and the build is walked as a reactor."""
    try:
        projects = data["projects"]
        subprojects = [project for project in projects if project["path"] != ":"]
        selected = subprojects or [p for p in projects if p["path"] == ":"]
        # A root project built in more than one version or edition gives more than one
        # module (Android design M1, M3). A single-module analysis reads only one of
        # them, so this build is walked as a reactor too.
        multi_module = bool(subprojects) or len(selected) > 1
        by_path = _records_by_path(projects)
        modules = tuple(_module_of(Path(project["dir"]), project, by_path) for project in selected)
        notes: list[str] = [note for note in (wrapper_note,) if note]
        notes.extend(_composite_build_notes(data))
        notes.extend(_project_jars_notes(selected, by_path))
        notes.extend(data.get("notes", []))
        if subprojects:
            notes.extend(_root_sources_notes(projects))
            notes.extend(_root_not_built_notes(projects))
    except KeyError as missing:
        raise ValueError(
            f"gradle's own model JSON is missing the {missing} key — the init script "
            "and this detector may be out of step"
        ) from missing
    return RepositoryModel(
        root=path, modules=modules, notes=tuple(sorted(notes)), multi_module=multi_module
    )


def _composite_build_notes(data: dict[str, Any]) -> tuple[str, ...]:
    """`includeBuild` composite builds are invisible to `allprojects`
    (2M design §1c) — stated, not silent (2M Task 3 fix round 1, I1):
    the init script names every included build, and a non-empty list
    becomes one note naming all of them."""
    included = data.get("includedBuilds", [])
    if not included:
        return ()
    return (f"{_COMPOSITE_BUILD_NOTE_PREFIX}{', '.join(sorted(included))}",)


def _project_jars_notes(
    projects: Sequence[dict[str, Any]], by_path: Mapping[str, Sequence[dict[str, Any]]]
) -> tuple[str, ...]:
    """The class jars AGP lists for an Android build beside its class directories
    (Android design 2e.5). Sextant reads only the directories; the jar AGP adds is
    `R.jar`, generated resource-id constants with no calls in it. The jars are named
    in a note, so they are not left out silently."""
    notes = []
    for project in projects:
        jars = project.get("projectJars") or []
        if not jars:
            continue
        module_id = _identity(project, by_path).module_id
        names = ", ".join(sorted(Path(str(jar)).name for jar in jars))
        notes.append(f"{module_id}: AGP also lists class jars Sextant does not read: {names}")
    return tuple(notes)


def _root_sources_notes(projects: list[dict[str, Any]]) -> tuple[str, ...]:
    """A root project that carries its own source alongside subprojects
    loses that source the same way an aggregation-only POM's own
    element does (2M design §2) — stated, not silent (2M Task 3 fix
    round 1, I2)."""
    root = next((project for project in projects if project["path"] == ":"), None)
    if root is None or (not root["sourceRoots"] and not root["classesDirs"]):
        return ()
    message = (
        f"gradle root project at {root['dir']} declares its own source but is not "
        "analyzed — it aggregates subprojects (2M design §2's aggregation-only convention)"
    )
    return (message,)


def _root_not_built_notes(projects: list[dict[str, Any]]) -> tuple[str, ...]:
    """A root project that Gradle did not build is never a module in a build with
    subprojects (2M design §2), so it has no skip row to carry its reason. The reason
    becomes a note, so the failure is stated, not silent (Android design M5)."""
    root = next((project for project in projects if project["path"] == ":"), None)
    if root is None or root.get("buildFailure") is None:
        return ()
    return (f"gradle root project at {root['dir']} was not built: {root['buildFailure']}",)


def _module_of(
    path: Path,
    project: dict[str, Any],
    by_path: Mapping[str, Sequence[dict[str, Any]]] | None = None,
) -> ModuleModel:
    # `by_path` is the reactor's records by project path (`_records_by_path`), made
    # once per build by the caller. It defaults to EMPTY, which yields no siblings —
    # the honest answer for a caller that does not know the rest of the build, and
    # what every single-project build gets anyway. The detector's own call site
    # passes the real records; tests that build one project pass nothing and get the
    # pre-W55 behaviour, which is what they are about.
    by_path = by_path or {}
    identity = _identity(project, by_path)
    # Gradle NAMES a source/resource root as a build convention; it does
    # not promise the directory exists on disk (2M Task 3 fix round 1,
    # M1) — the same "no guess" discipline `MavenDetector`'s own
    # `resource_roots` already keeps, applied here to a report this
    # detector did not derive itself.
    source_roots = tuple(
        root for root in (Path(entry) for entry in project["sourceRoots"]) if root.is_dir()
    )
    resource_roots = tuple(
        root for root in (Path(entry) for entry in project["resourceRoots"]) if root.is_dir()
    )
    library_roots, libraries_not_resolved = _library_roots(path, project["classpath"])
    # W55: reactor siblings as library roots, the way `MavenDetector` has done
    # since W24 — appended to whatever `.sextant.yml` opted into, because a
    # sibling is a dependency in every sense that matters: it is on the
    # classpath, its types appear in this module's signatures, and the only
    # difference from a resolved jar is that it was built next door.
    siblings, siblings_not_resolved = _sibling_roots(project, by_path)
    library_roots = library_roots + siblings
    libraries_not_resolved = libraries_not_resolved + siblings_not_resolved
    return ModuleModel(
        module_id=identity.module_id,
        coordinates=identity.coordinates,
        version=identity.version,
        root=path,
        kind=_classify(path, project),
        # Gradle's own default is `jar` in every sense that matters here:
        # a project without a source-set-owning plugin applied has
        # nothing this detector can scan (empty `classesDirs`), the exact
        # shape a Maven leaf packaged `pom` has — reusing `"pom"` lets
        # the CLI's existing skip gate (`_skip_reason`, 2M design §2)
        # recognise it without any Gradle-specific case there.
        packaging="jar" if project["classesDirs"] else "pom",
        languages=_languages(project, source_roots),
        source_roots=source_roots,
        output_dirs=tuple(Path(entry) for entry in project["classesDirs"]),
        resource_roots=resource_roots,
        schema_roots=_schema_roots(project),
        # Asked of Gradle rather than parsed out of a build script (W3b):
        # the value can come from a convention plugin, a toolchain or a
        # property, and only the evaluated model knows which one won.
        # `.get(...)` rather than `[...]`: a workspace analysed by an
        # OLDER init script has no such key, and a missing key is the same
        # absence as a project that declares nothing.
        declared_release=project.get("declaredRelease"),
        # The RESOLVED compile classpath's own coordinates, transitives
        # included — sorted and deduplicated (NFR-1). Only entries Gradle
        # gave a component id: an inter-project dependency and a
        # `files()` entry carry no coordinate at all (the init script's
        # own rule), and inventing one for them would name an artifact
        # nobody published.
        dependency_coordinates=tuple(
            sorted(
                {
                    f"{entry['group']}:{entry['name']}"
                    for entry in project["classpath"]
                    if entry.get("group") and entry.get("name")
                }
            )
        ),
        # The version Gradle resolved for each of them (F1). No resolution
        # of our own is needed or wanted on this side: the report is the
        # output of Gradle's own conflict resolution, so the version here
        # is the one that would actually be on the classpath — which is a
        # STRONGER answer than the Maven side's fallback, where a version is
        # read off the poms that declare it and transitives are out of reach.
        #
        # An entry with no `version` is skipped rather than defaulted: a
        # `files()` entry and an inter-project dependency carry no
        # coordinate at all (they are already excluded above), and a
        # coordinate Gradle reported without a version is a shape nothing
        # here has seen — inventing one would be a release nobody cut.
        dependency_versions=_dependency_versions(project["classpath"]),
        # Gradle has only ever answered from its own resolved compile classpath, which
        # is what this label means (spec 2026-10-21 §3c); the Maven detector earns it
        # per module and falls back to `declared`, Gradle never does.
        dependency_source="gradle",
        library_roots=library_roots,
        sibling_coordinates=tuple(root.coordinate for root in siblings),
        libraries_not_resolved=libraries_not_resolved,
        # Gradle resolved the compile classpath itself and the init script records
        # each artifact's `path` beside its coordinate, so the header read's classpath
        # is read straight off it. Entries with no coordinate (a flat `files()` jar, an
        # inter-project dependency) have nothing to name a fact's `origin` by and are
        # left out — the same rule `dependency_coordinates` above applies.
        dependency_archives=tuple(
            LibraryRoot(
                coordinate=f"{entry['group']}:{entry['name']}",
                version=str(entry["version"]),
                archive=Path(str(entry["path"])),
            )
            for entry in sorted(
                (
                    e
                    for e in project["classpath"]
                    if e.get("group") and e.get("name") and e.get("version") and e.get("path")
                ),
                key=lambda e: (str(e["group"]), str(e["name"]), str(e["version"])),
            )
            if Path(str(entry["path"])).is_file()
        ),
        # Gradle's own reason this project was not built (Android design M5). Read from
        # every record, not only from one `gradle_parts.assemble` made for a project with
        # no file: a record the init script writes may carry one too.
        build_failure=project.get("buildFailure"),
        # The init script's reason that a project it read holds nothing Sextant reads
        # (Android outbound Task 7). It is not a build failure: nothing in it
        # compiles to JVM bytecode.
        skip_reason=project.get("skipReason"),
        results_name=identity.results_name,
    )


def _languages(project: dict[str, Any], source_roots: tuple[Path, ...]) -> frozenset[str]:
    """The source-directory sets Gradle says registered each source directory (OI-273
    round 2) — never a directory's name, which a plugin's `srcDirs("src")` makes `src`.

    Two kinds of directory count. An EXISTING source root counts as it stands. A
    directory Gradle reports that is not a root — generated, under the build directory —
    counts when it holds a file (fix round 2, review N1): a module whose only code is
    generated (OpenAPI generator, jOOQ, protobuf) is written in the language of the set
    that compiles it, and without this it had classes and no language and stopped the
    reactor. Holding a file, because the JDK's compiling plugin creates its
    annotation-processor output directory on every compile, empty when no processor ran
    — a compiler's scratch space, which must not name a language the module lacks."""
    roots = {str(root) for root in source_roots}
    found: set[str] = set()
    for directory, languages in project["sourceLanguages"].items():
        if directory in roots or (
            Path(directory).is_dir()
            and any(entry.is_file() for entry in Path(directory).rglob("*"))
        ):
            found.update(languages)
    return frozenset(found)


def _identity(
    project: dict[str, Any], by_path: Mapping[str, Sequence[dict[str, Any]]]
) -> "_Identity":
    """The identity Gradle itself gives the project (OI-273, ruled 2026-11-03 from
    Gradle 9.8.2's measured behaviour). A group with no version publishes as
    `<group>/<name>/unspecified`, so `unspecified` IS the version and is kept. No
    group publishes as nothing at all — `publishToMavenLocal` refuses with "groupId
    cannot be empty" — so the project has no coordinates, its symbols carry `. . .`
    (D00 §1), and its only identity is its place in its build: the root project's
    name, then the project path with every segment kept (`Acme:libs:core`); the
    root project itself is its name alone. Both come from Gradle's own records, the
    root's being the reactor entry at path `:`. One rule for a module and for a
    sibling read as its library root, so the two spell one project the same way.

    A part built in more than one version (a multiplatform part, Android design M2)
    has one record per version under one path. Each version is its own module: a dash
    and the version name the build file gives are added to the last part of the name
    (`com.acme:shared-jvm`, `ShopApp:shared-jvm`), the spelling the multiplatform
    plugin uses when it uploads each version, and that version name is the folder its
    results go in. A part built once keeps its name.

    `by_path` is the reactor's records by project path (`_records_by_path`)."""
    name = project["name"]
    group = project["group"]
    path_in_build = project["path"]
    results_name = None
    suffix = ""
    if len(by_path.get(str(path_in_build), ())) > 1:
        # Only an Android record has no version name beside others: a multiplatform
        # part with `com.android.library` and no `androidTarget()`.
        results_name = str(project["target"] or "android")
        suffix = f"-{results_name}"
    if group:
        return _Identity(
            f"{group}:{name}{suffix}",
            f"{group}/{name}{suffix}",
            project["version"],
            True,
            results_name,
        )
    if path_in_build == ":":
        module_id = name
    else:
        root = by_path[":"][0]
        module_id = f"{root['name']}{path_in_build}"
    return _Identity(f"{module_id}{suffix}", NOT_APPLICABLE, NOT_APPLICABLE, False, results_name)


def _sibling_roots(
    project: dict[str, Any], by_path: Mapping[str, Sequence[dict[str, Any]]]
) -> tuple[tuple[LibraryRoot, ...], tuple[str, ...]]:
    """The compiled output of every reactor sibling on this project's compile
    classpath (W55), as library roots, and the siblings it could not tell apart.

    **The design question this had to settle first, and its answer.** Gradle
    reports an inter-project dependency as a `ProjectComponentIdentifier`,
    which carries a project PATH — `:pricing-lib` — and no group, name or
    version at all. So the path is used to JOIN to that project's own record,
    and the identity is the one `_identity` forms from it, the same one the
    sibling has when it is analysed as a module — which is what
    `drop_borrowed_endpoints.sql` matches `documents.origin` against.

    For a grouped sibling that is its `group:artifact`, the spelling Maven's
    siblings carry. For a sibling with NO group (OI-273, ruled 2026-11-03) it is
    the root project's name plus the project path, because that is the only
    identity such a project has: Gradle will not publish it. The path does become
    part of the identity then, and D00 §2's portability holds anyway — the root
    name and the path are the build's own declarations, the same on every
    machine that checks the build out, never a filesystem location.

    **No transitive walk, because Gradle already did it.** `compileClasspath`
    is a RESOLVED configuration: an inter-project dependency's own api
    dependencies are on it as their own entries. `MavenDetector` walks the
    reactor itself only where Maven gave no answer, because a POM's
    `<dependencies>` list is declarations, not a resolution — a difference in
    the two build systems, not in the rule.

    A project the reactor does not name, or one with no compiled output, is
    skipped rather than guessed at: `LibraryRoot` points at bytecode, and a
    root naming a directory that does not exist would be a scan target the
    scanner has to refuse later.

    **A sibling built in more than one version (Android design M1).** A multiplatform
    part has one record per version under one path, and Gradle picked
    one of them for this project. The init script records the label Gradle put on
    what it picked (`platform`: `jvm`, `androidJvm`), and the record with that label
    is joined. A label no version carries, or no label, is not guessed at: it is
    named in the second list, which joins `libraries_not_resolved`. A sibling that
    was not built (Android design M5) is named there too, with its reason.

    `by_path` is the reactor's records by project path (`_records_by_path`).
    """
    found: dict[tuple[str, str], LibraryRoot] = {}
    not_resolved: list[str] = []
    for entry in project["classpath"]:
        if not entry.get("internal"):
            continue
        sibling_path = str(entry.get("projectPath") or "")
        candidates = by_path.get(sibling_path, [])
        if len(candidates) > 1:
            candidates = [
                candidate
                for candidate in candidates
                if entry.get("platform") is not None
                and candidate.get("platform") == entry.get("platform")
            ]
            if len(candidates) != 1:
                not_resolved.append(
                    f"could not tell which version of {sibling_path} this part uses"
                )
                continue
        if not candidates:
            continue
        sibling = candidates[0]
        # A sibling that was not built has no classes (Android design M5). Its reason
        # is named, so the part that uses it does not lose it with nothing said.
        if sibling.get("buildFailure") is not None:
            not_resolved.append(f"{sibling_path} was not built: {sibling['buildFailure']}")
            continue
        # A sibling with no group is read too (OI-273 round 2): it is on the
        # classpath like any other. It has no coordinates, so it is named by its module
        # id and marked unpublished — `.` for package and version — the identity its
        # symbols carry when it is analysed as a module itself.
        identity = _identity(sibling, by_path)
        coordinate = identity.module_id
        # ONE ROOT PER CLASSES DIRECTORY, because `LibraryRoot.archive` is one
        # path and Gradle's `classesDirs` is a SET: it carries one entry per
        # compiled source set, so a project built from more than one of them
        # has more than one, and taking only the first would silently drop
        # everything the others hold. Maven's sibling walk passes a single
        # directory because a POM has one `target/classes` — a difference
        # between the build systems, not between the rules. All of them share
        # a coordinate, which is what `origin` records and what
        # `sibling_coordinates` names.
        for directory in (Path(each) for each in sibling.get("classesDirs") or ()):
            if not directory.is_dir():
                continue
            found.setdefault(
                (coordinate, str(directory)),
                LibraryRoot(
                    coordinate=coordinate,
                    version=str(identity.version or "unversioned"),
                    archive=directory,
                    package=None if identity.published else NOT_APPLICABLE,
                ),
            )
    return tuple(found[key] for key in sorted(found)), tuple(sorted(set(not_resolved)))


def _dependency_versions(classpath: list[dict[str, Any]]) -> dict[str, str]:
    """`groupId:artifactId` to resolved version, in sorted key order so the
    mapping serializes the same way twice (NFR-1).

    Two entries for one coordinate cannot disagree — Gradle already
    resolved the conflict before it reported — so the first wins and no
    tiebreak is invented for a case the report cannot produce."""
    versions: dict[str, str] = {}
    for entry in sorted(
        classpath, key=lambda item: (str(item.get("group")), str(item.get("name")))
    ):
        if not (entry.get("group") and entry.get("name") and entry.get("version")):
            continue
        versions.setdefault(f"{entry['group']}:{entry['name']}", str(entry["version"]))
    return versions


def _schema_roots(project: dict[str, Any]) -> tuple[Path, ...]:
    """The same schema-root conventions `MavenDetector` reads (2M design
    §1), with one gap closed (2M Task 3 fix round 1, I5): the three
    classpath-resource conventions (SDL/WSDL/XSD) are probed under
    whichever resource root(s) the build ACTUALLY reports, not a
    hardcoded `src/main/resources` guess — a non-conventional resources
    directory (`sourceSets.main.resources.srcDir(...)`) is exactly what
    Maven's own hardcoded equivalent cannot see. `proto`/`avro` stay a
    sibling-to-source convention, the same as Maven's own: no per-build
    override exists for either to read instead."""
    dir_path = Path(project["dir"])
    found = [
        root
        for name in SOURCE_SCHEMA_NAMES
        if (root := dir_path.joinpath("src", "main", name)).is_dir()
    ]
    for resource_root in (Path(entry) for entry in project["resourceRoots"]):
        for suffix in RESOURCE_SCHEMA_SUFFIXES:
            candidate = resource_root.joinpath(*suffix)
            if candidate.is_dir():
                found.append(candidate)
    return tuple(found)


def _classify(path: Path, project: dict[str, Any]) -> str:
    """Service or undetermined, from evidence — the same two answers
    `MavenDetector._classify` gives, from the same framework-neutral
    container-file evidence.

    **`library` is never returned, and publishing is never read** (user
    ruling, 2026-09-04). A publishing plugin says where artifacts GO, not
    what the module CONTAINS: a user has many ways to publish, may publish
    by a mechanism invisible to us, or may build locally and never publish
    at all. Whether a module is worth reading is decided by code
    reference, not by distribution. `MavenDetector` already refuses the
    same guess in almost these words — "every POM declares coordinates
    whether anything is published or not — reading that as evidence would
    be the guess this method exists to refuse" — and this function used to
    make exactly that guess for Gradle, which made the SAME repo analyze
    differently under the two build systems.

    This holds as long as skipping is decided from module kind at all; a
    future skip rule must rest on there being provably nothing to scan
    (`packaging=pom`), never on an inference about a module's purpose."""
    if any((path / name).is_file() for name in CONTAINER_FILES):
        return "service"
    return "undetermined"


def _library_roots(
    path: Path, classpath: list[dict[str, Any]]
) -> tuple[tuple[LibraryRoot, ...], tuple[str, ...]]:
    """`extract_libraries` (2I design §5) works for Gradle through its
    OWN route (2M design §1): the archive is the path Gradle already
    resolved, never a guessed `~/.gradle/caches` layout, and the version
    is the one Gradle's own component id reports (or the one pinned in
    `.sextant.yml`, for the same escape-hatch reason `MavenDetector`
    keeps one).

    A classpath entry Gradle reports with NO component id splits two
    ways (2M Task 3 fix round 1, I3). An INTER-PROJECT dependency
    (`project(":other")`) is internal wiring Gradle resolved just fine —
    the init script marks it `internal` (its component id is a
    `ProjectComponentIdentifier`, never a `ModuleComponentIdentifier`),
    and this detector excludes it from the gap list outright: the
    project it names is already its own entry in `projects[]`, not a
    library nobody could find. Anything else with no component id (a
    local `files()` dependency, a flat-dir repository entry) genuinely
    has no coordinate `extract_libraries` could ever have named, so
    opt-in cannot gate it either way; it joins `libraries_not_resolved`
    unconditionally, by its path, with its own distinct reason.
    """
    unresolved: list[str] = [
        f"{entry['path']}: gradle resolved this classpath entry to no component id "
        "(a local file() or flatDir dependency, most likely) — cannot form a library "
        "coordinate"
        for entry in classpath
        if not entry.get("internal") and (not entry.get("group") or not entry.get("name"))
    ]
    declared = read_extract_libraries(path)
    if not declared:
        return (), tuple(unresolved)

    by_coordinate: dict[str, list[dict[str, Any]]] = {}
    for entry in classpath:
        group, name = entry.get("group"), entry.get("name")
        if group and name:
            by_coordinate.setdefault(f"{group}:{name}", []).append(entry)

    roots: list[LibraryRoot] = []
    for item in declared:
        group, artifact, *pinned = item.split(":")
        coordinate = f"{group}:{artifact}"
        candidates = by_coordinate.get(coordinate, [])
        version: str | None
        if pinned:
            version = pinned[0]
            match = next((c for c in candidates if c.get("version") == version), None)
        else:
            match = candidates[0] if candidates else None
            version = match.get("version") if match else None
        if match is None or not version:
            unresolved.append(
                f"{coordinate}: this module's compile classpath does not resolve this "
                "dependency — declare it, or pin the version in .sextant.yml"
            )
            continue
        roots.append(
            LibraryRoot(coordinate=coordinate, version=version, archive=Path(match["path"]))
        )
    return tuple(roots), tuple(unresolved)
