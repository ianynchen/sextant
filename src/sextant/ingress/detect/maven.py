"""Turns the POMs of a repository into modules."""

import os
from pathlib import Path
from xml.etree import ElementTree

from sextant.application.ports.detector import LibraryRoot, ModuleModel, RepositoryModel
from sextant.ingress.detect.conventions import (
    CONTAINER_FILES,
    RESOURCE_SCHEMA_SUFFIXES,
    SOURCE_SCHEMA_NAMES,
)
from sextant.ingress.detect.maven_classpath import from_maven
from sextant.ingress.detect.maven_libraries import library_roots_of
from sextant.ingress.detect.maven_model import resolved_dependencies
from sextant.ingress.detect.maven_pom import POM_NS, required_text
from sextant.ingress.detect.maven_reactor import sibling_roots
from sextant.ingress.detect.maven_repository import local_repository_archive
from sextant.ingress.detect.maven_run import ask_maven

_MAIN_CLASS = f"{{{POM_NS['m']}}}mainClass"

# Maven's own non-code build directories. Named here because they are build
# layout, not languages: everything else under src/main is a source root, and
# the name of that directory is what the build says is compiled there.
_NON_SOURCE_DIRECTORIES = frozenset({"resources", "webapp", "filters"})

# Schema dirs are not languages, so this detector must not report one from
# them (protobuf-maven-plugin/avro-maven-plugin convention) — shared with
# `GradleDetector` (2M Task 3 fix round 1, M2).
_SCHEMA_DIRECTORIES = frozenset(SOURCE_SCHEMA_NAMES)

# Every schema root, as its path segments under `src/main`, in the order
# `schema_roots` reports them. Spring GraphQL's SDL directory is the one that
# is not a sibling of the source roots: SDL ships on the classpath, so it
# lives UNDER `src/main/resources`. It needs no entry in _SCHEMA_DIRECTORIES
# for that reason — `resources` is already a non-source directory, so no
# language was ever going to be reported from under it. The three WSDL/XSD
# directories (2I design §3) are classpath resources for the same reason: a
# SOAP contract is served at runtime, and `META-INF/wsdl` is where the JAX-WS
# packaging convention puts it. Conventional directories only — Maven has no
# declaration of a contract directory for this detector to read instead, so a
# WSDL kept anywhere else is a stated boundary rather than a guess.
_SCHEMA_ROOT_PATHS = (
    *((name,) for name in SOURCE_SCHEMA_NAMES),
    *(("resources", *suffix) for suffix in RESOURCE_SCHEMA_SUFFIXES),
)


# Gradle's own build/settings files (2M design §1): when a directory this
# detector accepts ALSO holds one of these, Maven still wins outright — one
# build system per run, stated, never merged — and the coexistence becomes a
# detect note rather than a silent choice.
_GRADLE_BUILD_FILES = (
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
)
_GRADLE_COEXISTENCE_NOTE = "gradle build files present; maven selected"


class MavenDetector:
    """Reads a Maven repository through the detector port.

    It reads the build, never a convention. Offline by default (M02): the
    prerequisite is a successful build, so the local cache already has the
    classpath. `maven_run` asks Maven for that classpath, offline first, and
    online only where Maven refuses offline and `allow_resolve` is set. A
    module Maven gave no answer for keeps what its POMs declare and inherit,
    labelled (`dependency_source`).

    A single-module POM is read directly. An aggregation-only POM (one
    declaring `<modules>`, never a module in its own right — 2M design §2)
    is walked recursively instead, each child read by the same
    `_module_of` every leaf goes through, so a reactor child is detected
    identically whether it was reached through the walk or handed to
    `detect` on its own.
    """

    def accepts(self, path: Path) -> bool:
        return (path / "pom.xml").is_file()

    def detect(self, path: Path, allow_resolve: bool = False) -> RepositoryModel:
        # Read directly, not via `bool(self._walk(...))` or `len(modules) >
        # 1`: whether `path` ITSELF declared `<modules>` is the multi-module
        # gate the CLI branches on (2M Task 2 fix round 1, F1) — a reactor
        # naming exactly one child is still a reactor (that child analyzes
        # into ITS OWN workspace, not the aggregator's), and `fixtures/
        # pom.xml` today names exactly one (`orders-soap-client`).
        top_pom = self._parse_pom(path)
        is_reactor = top_pom.find("m:modules", POM_NS) is not None
        # Asked ONCE per analysis, from the reactor root, before any module is read
        # (spec 2026-10-21 §3a): every module then finds its own file beside its classes,
        # or inherits the one reason none of them can.
        classpath_reason = ask_maven(path, top_pom, is_reactor, allow_resolve)
        modules = self._walk(path, visited=(), seen=set(), classpath_reason=classpath_reason)
        return RepositoryModel(
            root=path, modules=modules, notes=self._notes(path), multi_module=is_reactor
        )

    def _walk(
        self,
        path: Path,
        visited: tuple[Path, ...],
        seen: set[Path],
        classpath_reason: str | None = None,
    ) -> tuple[ModuleModel, ...]:
        """Every buildable module reachable from `path` (2M design §2): a leaf
        POM (no `<modules>`) becomes one `ModuleModel`, exactly as `detect`
        always read a single module; a POM declaring `<modules>` is
        AGGREGATION-ONLY — it names no module of its own, only the children
        named there, walked recursively so a reactor of reactors is read the
        same way a flat one is.

        `visited` is every aggregator directory already on this walk's own
        path to `path`, checked before `path` is read again: a `<modules>`
        entry that leads back to one of them is a cycle, refused loudly
        (DR-6's own discipline — a cycle is not a shape this detector can
        silently skip past) rather than walked forever. `seen` is every LEAF
        already turned into a `ModuleModel`, checked so a parent naming the
        same child by two different spellings (`a` and `./a` — 2M Task 2 fix
        round 1, F6) is analyzed once, not once per spelling.
        """
        resolved = path.resolve()
        if resolved in visited:
            chain = " -> ".join(str(step) for step in (*visited, resolved))
            raise ValueError(f"pom.xml <modules> cycle: {chain}")
        pom = self._parse_pom(path)
        modules_element = pom.find("m:modules", POM_NS)
        if modules_element is None:
            if resolved in seen:
                return ()
            seen.add(resolved)
            return (self._module_of(path, pom, classpath_reason),)
        module_elements = modules_element.findall("m:module", POM_NS)
        if not module_elements:
            # An aggregator that names no child analyzes nothing and used to
            # succeed silently — a `render`/`enrich`/`export` pointed at it
            # afterwards then hit the bare "one of: " listing with nothing
            # after it (2M final review wave, MINOR 4). Refused here instead,
            # by the pom that declares the empty `<modules>`.
            raise ValueError(f"{path / 'pom.xml'} declares <modules> but names none")
        children: list[ModuleModel] = []
        for module_element in module_elements:
            text = (module_element.text or "").strip()
            if not text:
                raise ValueError(f"{path / 'pom.xml'} has an empty <module/> entry")
            # `normpath`, not `resolve`: a `<module>` path collapses its own
            # `..` segments lexically, the same way Maven itself reads one,
            # without following symlinks or forcing every `ModuleModel.root`
            # to absolute — `path` stays in whatever form the caller passed
            # `detect` (2M Task 2 review: `fixtures/orders-service`, adopted
            # by `../orders-service`, must report the identical root a
            # direct `detect(FIXTURE)` call would).
            child = Path(os.path.normpath(path / text))
            if not (child / "pom.xml").is_file():
                # Named, not a bare `FileNotFoundError` from the recursive
                # parse below (2M Task 2 fix round 1, F2): a `<module>`
                # naming a directory with no POM is a mistake in the
                # analysed repository, the same class of refusal every other
                # detect-time `ValueError` here already is.
                raise ValueError(
                    f"{path / 'pom.xml'} names <module>{text}</module>, but {child} has no pom.xml"
                )
            children.extend(self._walk(child, (*visited, resolved), seen, classpath_reason))
        return tuple(children)

    @staticmethod
    def _parse_pom(path: Path) -> ElementTree.Element:
        """`path`'s own `pom.xml`, parsed — or a `ValueError` naming that
        file when it is not well-formed XML (2M final review wave, I2/MINOR
        3): a raw `ElementTree.ParseError` names a line and column, never a
        file, which is unactionable the moment a reactor has more than one
        pom to suspect."""
        pom_path = path / "pom.xml"
        try:
            return ElementTree.parse(pom_path).getroot()
        except ElementTree.ParseError as malformed:
            raise ValueError(f"{pom_path} is not well-formed XML: {malformed}") from malformed

    @staticmethod
    def _module_of(
        path: Path, pom: ElementTree.Element, classpath_reason: str | None = None
    ) -> ModuleModel:
        # A reactor child inherits groupId and version from <parent> and may
        # omit its own elements entirely (Maven's inheritance rule) —
        # artifactId alone is never inherited. Reading the parent's value is
        # Maven convention data, not a guess.
        group = required_text(pom, "groupId", path, inherited=True)
        artifact = required_text(pom, "artifactId", path)
        version = required_text(pom, "version", path, inherited=True)
        source_roots = MavenDetector._source_roots(path, pom)
        resources = path / "src" / "main" / "resources"
        library_roots, libraries_not_resolved = library_roots_of(path, pom)
        coordinates, versions, not_resolved, declared_release = resolved_dependencies(
            path, pom, group, artifact, version
        )
        # **Maven's own answer, where it gave one** (spec 2026-10-21 §3b). The file
        # `dependency:build-classpath` wrote beside this module's classes replaces three
        # things the POM parse approximates: the dependency set becomes the TRANSITIVE
        # closure with the version Maven chose (what Gradle has always reported), the
        # archives the header read walks become every jar on it, and the reactor siblings
        # become the directories it lists rather than the result of walking sibling POMs.
        # Where it gave none — the user's ruling (b) — the declared set stands, labelled.
        resolved, dependency_source_reason = from_maven(path, classpath_reason)
        if resolved is not None:
            coordinates = tuple(sorted(resolved.versions))
            versions = dict(sorted(resolved.versions.items()))
            # The declared read's shortfall list described a parse that is no longer the
            # source; a version Maven chose is not "unresolved" because a POM left it to
            # a BOM this detector could not open.
            not_resolved = ()
            siblings = resolved.siblings
            libraries_not_resolved = libraries_not_resolved + resolved.unresolvable
        else:
            # F4 §5.2 (W24). Reactor siblings this module DEPENDS ON, as library roots —
            # appended to whatever `.sextant.yml` opted into, because a sibling is a
            # dependency in every sense that matters here: it is on the classpath, its
            # types appear in this module's signatures, and the only difference from a
            # resolved jar is that it was built from source next door rather than fetched.
            siblings = sibling_roots(path, pom, coordinates, versions)
        library_roots = library_roots + siblings
        return ModuleModel(
            module_id=f"{group}:{artifact}",
            coordinates=f"{group}/{artifact}",
            version=version,
            root=path,
            kind=MavenDetector._classify(path, pom),
            packaging=MavenDetector._packaging(pom),
            # Observed, never asserted: a module records the languages
            # present (M02), and this detector is keyed by build system, so
            # it has no business naming one.
            languages=frozenset(root.name for root in source_roots),
            source_roots=source_roots,
            output_dirs=(path / "target" / "classes",),
            # Conventional, unlike source_roots: Maven has no
            # `<resourceDirectory>` override worth reading yet, so this
            # stays the one layout it recognises. Present only when it
            # actually exists — the same "no guess" discipline source_roots
            # already follows.
            resource_roots=(resources,) if resources.is_dir() else (),
            # Task 4: the protobuf-maven-plugin/avro-maven-plugin convention,
            # present only when it actually exists — the same "no guess"
            # discipline `resource_roots` keeps.
            schema_roots=tuple(
                root
                for parts in _SCHEMA_ROOT_PATHS
                if (root := path.joinpath("src", "main", *parts)).is_dir()
            ),
            # What this module DECLARES or INHERITS, sorted (NFR-1), with the
            # version each one resolved to beside it (F1 — see
            # `maven_model.resolved_dependencies` for what that reads and what it refuses
            # to) — or Maven's own set, where it answered. TRANSITIVES are absent from
            # the first: a coordinate it omits was not declared or inherited HERE, which
            # is a weaker statement than "absent from the classpath", and
            # `ModuleModel.dependency_source` is where a reader sees which one it holds.
            dependency_coordinates=coordinates,
            dependency_versions=versions,
            declared_release=declared_release,
            dependencies_not_resolved=not_resolved,
            library_roots=library_roots,
            sibling_coordinates=tuple(root.coordinate for root in siblings),
            libraries_not_resolved=libraries_not_resolved,
            # The classpath the header read walks: Maven's own, where it answered; else
            # each declared dependency whose version resolved AND whose jar is in the
            # local repository. One that is not is simply absent —
            # `dependencies_not_resolved` already names the version case, and a jar Maven
            # has not fetched is a jar nothing on this machine can read.
            # Reactor SIBLINGS ride along as directories (spec 2026-10-21 §3b, amended): the
            # extractor reads no header from one — a sibling is scanned WHOLE as a library
            # root above — but a referenced type it finds there is a type that was read, and
            # must not be counted "in no archive". MEASURED on `mall-admin`: its siblings are
            # also installed jars, so the declared set read 233 headers from them while
            # Maven's answer, listing them as directories, read 128 and reported 203 unread.
            dependency_archives=resolved.archives + resolved.siblings
            if resolved is not None
            else tuple(
                LibraryRoot(coordinate=coordinate, version=version, archive=archive)
                for coordinate, version in sorted(versions.items())
                if version is not None
                and (archive := local_repository_archive(coordinate, version)).is_file()
            ),
            dependency_source="declared" if resolved is None else "maven",
            dependency_source_reason=dependency_source_reason,
        )

    @staticmethod
    def _notes(path: Path) -> tuple[str, ...]:
        """Detect-time observations, sorted (RepositoryModel's own
        determinism rule) — today the one Gradle-coexistence note, since this
        detector reads nothing else worth remarking on."""
        notes = (
            [_GRADLE_COEXISTENCE_NOTE]
            if any((path / name).is_file() for name in _GRADLE_BUILD_FILES)
            else []
        )
        return tuple(sorted(notes))

    @staticmethod
    def _source_roots(path: Path, pom: ElementTree.Element) -> tuple[Path, ...]:
        """The directories this build compiles from, as they actually exist.

        A declared `<sourceDirectory>` wins, because it is the build saying
        so. Otherwise every directory under `src/main` that is not one of
        Maven's own non-code directories is a source root, and each one's
        name is the language compiled there — which is how a module holding
        a second JVM language is reported as holding it, without any language
        name appearing in this file to say so.

        Returns an empty tuple where the module has no source directory at
        all. A root that does not exist is never returned: a path nothing
        can read is worse than an absence, because everything downstream
        treats it as a place it already looked.
        """
        declared = pom.find("m:build/m:sourceDirectory", POM_NS)
        if declared is not None and declared.text:
            root = path / declared.text.strip()
            return (root,) if root.is_dir() else ()
        main = path / "src" / "main"
        if not main.is_dir():
            return ()
        return tuple(
            sorted(
                (
                    child
                    for child in main.iterdir()
                    if child.is_dir()
                    and child.name not in _NON_SOURCE_DIRECTORIES
                    and child.name not in _SCHEMA_DIRECTORIES
                ),
                key=lambda child: child.name,
            )
        )

    @staticmethod
    def _classify(path: Path, pom: ElementTree.Element) -> str:
        """Service, library, or undetermined, from evidence (M02): a boot
        plugin applied, a declared main class, a container file, or inbound
        endpoints make it a service; publishing an artifact with none of
        those makes it a library; absent evidence, `undetermined` — never a
        guess.

        Two of those are cheap and framework-neutral, and are read here: a
        container file beside the POM, and a `<mainClass>` anywhere in the
        build. The rest are not. A boot plugin is a framework name, which
        belongs in a catalog and not in this module; inbound endpoints are
        not known until after M04, which M02 records as an open decision.

        `library` is never returned. It requires knowing that the module
        publishes an artifact, and every POM declares coordinates whether
        anything is published or not — reading that as evidence would be the
        guess this method exists to refuse.
        """
        if any((path / name).is_file() for name in CONTAINER_FILES):
            return "service"
        if any(node.tag == _MAIN_CLASS for node in pom.iter()):
            return "service"
        return "undetermined"

    @staticmethod
    def _packaging(pom: ElementTree.Element) -> str:
        """Maven's own `<packaging>`, defaulting to `jar` — Maven's own
        default when the element is absent or empty, not a guess this
        detector invents (2M design §2, ruled amendment). Read for a LEAF
        module only: an aggregation-only POM's own `<packaging>pom</packaging>`
        never reaches here, since it never becomes a `ModuleModel`."""
        node = pom.find("m:packaging", POM_NS)
        return node.text.strip() if node is not None and node.text else "jar"
