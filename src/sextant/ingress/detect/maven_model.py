"""Resolves what a POM declares or inherits, each version with its properties applied."""

import re
from pathlib import Path
from xml.etree import ElementTree

from sextant.ingress.detect.maven_pom import (
    POM_NS,
    coordinate_of,
    parent_pom_of,
    parsed_pom,
    text_of,
)
from sextant.ingress.detect.maven_repository import local_repository_pom, repository_layout

# How far the inheritance walk goes before it refuses (F1). A real chain is
# three or four deep — module, company parent, `spring-boot-starter-parent`,
# `spring-boot-dependencies` — and a cycle is a broken build, which the `seen`
# set below already refuses by identity. This cap is the second belt: a chain
# longer than this is either generated or wrong, and reading it is neither
# cheap nor informative.
_MAX_INHERITANCE_DEPTH = 16


# `${…}` interpolation passes. A property whose value names another property
# is ordinary; one that is not settled when the last pass starts is read as a
# loop, and a loop must terminate as "unresolved" rather than spin.
_MAX_INTERPOLATION_PASSES = 8


_IMPORT_SCOPE = "import"


_PLACEHOLDER = re.compile(r"\$\{([^{}]+)\}")


def _interpolated(raw: str, properties: dict[str, str]) -> str | None:
    """`raw` with every `${…}` replaced, or `None` where one of them names
    something these properties do not define.

    Repeated passes because a property's value may itself be a property, and
    capped because a pair that name each other is a loop the build itself
    would refuse. `None` is the honest answer for an unresolved placeholder —
    an unexpanded `${spring.version}` written into a version column would be a
    version nobody released.
    """
    value = raw.strip()
    for _ in range(_MAX_INTERPOLATION_PASSES):
        if "${" not in value:
            return value
        replaced = _PLACEHOLDER.sub(lambda hit: properties.get(hit.group(1), hit.group(0)), value)
        if replaced == value:
            return None
        value = replaced
    return None


# --- F1: the RESOLVED dependency set, with versions -------------------
#
# **What this reads, and what it refuses to.** Maven's own answer is
# `dependency:build-classpath`, and `maven_run` asks for it: offline first,
# online once where Maven refuses offline and `--allow-resolve` is set. The
# dependency set that is read below is the FALLBACK for a module Maven gave no
# answer for — `mvn` may not be installed, or the module not built — and
# `dependency_source: declared` labels it. `declared_release` is read here for
# every module, because the classpath file does not state it. The reading starts
# no process and is done from POM FILES alone — the module's own, every ancestor
# it can open, and every BOM those import — which reaches four of the five things
# a POM parse used to miss:
#
#   * a dependency INHERITED from a parent's own `<dependencies>` (the case
#     that had `resolve/base/dependencies.py` skipping a Spring Cloud Stream
#     module whose starter came from a company parent);
#   * a version managed by a parent's `<dependencyManagement>`;
#   * a version managed by an IMPORTED BOM (`<type>pom</type>`,
#     `<scope>import</scope>`) — which is how `spring-boot-dependencies`
#     answers for most of a Boot application;
#   * a `${…}` property, interpolated against the merged `<properties>` of
#     the whole chain plus Maven's own `project.*` built-ins.
#
# **The fifth is not reached and is not approximated: TRANSITIVES.** A
# third-party artifact's own dependencies are in ITS pom in the local
# repository, and following them means implementing Maven's mediation —
# nearest-wins, scopes, exclusions, optionality, version ranges — which is
# a resolver, not a parse, and a wrong one silently ADDS coordinates the
# classpath does not have. So the set here is "declared by this module or
# inherited by it", stated as that in `docs/COVERAGE.md`, and a reader must
# still not read an absence as "not on the classpath".
#
# **Its input is the repository AND the local Maven repository.** An
# ancestor or a BOM that is neither on disk beside the POM nor unpacked
# under `~/.m2/repository` cannot be read, and every coordinate that leaves
# unversioned because of it is named in `dependencies_not_resolved` rather
# than dropped. Determinism (NFR-1) is unaffected in its own terms — same
# inputs, same bytes — but the local repository IS one of the inputs, the
# same way it already is for `library_roots`, and a machine that never
# built the module resolves less. That is why the shortfall is a reported
# list and not a silence.


def resolved_dependencies(
    path: Path, pom: ElementTree.Element, group: str, artifact: str, version: str
) -> tuple[tuple[str, ...], dict[str, str], tuple[str, ...], int | None]:
    """`(coordinates, versions, not_resolved, declared_release)` for one module.

    The release rides along rather than taking a walk of its own: it is read
    from the SAME `<properties>` merged across parent inheritance that the
    versions are, and walking the ancestor chain twice per module to answer
    two questions about one merge would be I/O for nothing.

    `coordinates` is every `groupId:artifactId` this module declares or
    inherits, sorted (NFR-1). `versions` maps the subset whose version
    this resolution could settle — sorted by key, so the mapping's own
    serialization is stable. `not_resolved` names the rest, each with why,
    plus every ancestor or BOM that could not be opened: an under-report
    this analysis can SEE is one it must state (FR-17).
    """
    properties, managed, declared, unreadable = inherited_model(pom, path, 0, frozenset())
    # Maven's own `project.*` are model values, not properties, and no
    # `<properties>` block can shadow them — so they are applied LAST.
    properties.update(
        {
            "project.groupId": group,
            "project.artifactId": artifact,
            "project.version": version,
            # The pre-3.x spellings, still written in real POMs and still
            # honoured by Maven.
            "pom.groupId": group,
            "pom.artifactId": artifact,
            "pom.version": version,
        }
    )
    versions: dict[str, str] = {}
    not_resolved = list(unreadable)
    for coordinate in sorted(declared):
        raw = declared[coordinate]
        if raw is None:
            raw = managed.get(coordinate)
        if raw is None:
            not_resolved.append(
                f"{coordinate}: no version on the declaration and none managed by any pom "
                f"this analysis could read"
            )
            continue
        resolved = _interpolated(raw, properties)
        if resolved is None:
            not_resolved.append(
                f"{coordinate}: version `{raw}` names a property no pom this analysis "
                f"could read defines"
            )
            continue
        versions[coordinate] = resolved
    return (
        tuple(sorted(declared)),
        versions,
        tuple(sorted(set(not_resolved))),
        _declared_release(pom, properties),
    )


def inherited_model(
    pom: ElementTree.Element, pom_dir: Path, depth: int, seen: frozenset[Path]
) -> tuple[dict[str, str], dict[str, str], dict[str, str | None], list[str]]:
    """One POM merged with every ancestor this detector could open:
    `(properties, managed versions, declared dependencies, unreadable)`.

    NEAREST WINS on all three maps, which is Maven's own inheritance rule
    and the reason the recursion collects the ancestor first and then
    `update`s the child's own entries over it. `declared` keeps the RAW
    `<version>` text — `None` where the element is absent — because the
    managed lookup and the interpolation both happen afterwards, in the
    child's property context, and nulling a `${…}` here (which
    `maven_libraries._dependency_versions` does, for its own different purpose)
    would send the caller looking for a managed version that does not exist.
    """
    unreadable: list[str] = []
    properties: dict[str, str] = {}
    managed: dict[str, str] = {}
    declared: dict[str, str | None] = {}
    parent = pom.find("m:parent", POM_NS)
    if parent is not None:
        located, ancestor, reason = parent_pom_of(parent, pom_dir)
        if located is None or ancestor is None:
            unreadable.append(reason)
        elif depth >= _MAX_INHERITANCE_DEPTH or located in seen:
            unreadable.append(
                f"{located.name}: inheritance stopped at depth {depth} — a chain this long "
                f"is a cycle or a generated pom, and neither is read further"
            )
        else:
            properties, managed, declared, unreadable = inherited_model(
                ancestor, located.parent, depth + 1, seen | {located}
            )
    properties.update(_properties(pom))
    # Last, and after the ancestor's: `${project.version}` in an entry this pom
    # declares means THIS pom's version, never the parent's and never an importer's.
    properties.update(_project_properties(pom))
    own_managed, imported_unreadable = _managed_versions(pom, properties, depth, seen)
    unreadable.extend(imported_unreadable)
    managed.update(own_managed)
    declared.update(_declared_versions(pom))
    return properties, managed, declared, unreadable


def _managed_versions(
    pom: ElementTree.Element, properties: dict[str, str], depth: int, seen: frozenset[Path]
) -> tuple[dict[str, str], list[str]]:
    """This POM's own `<dependencyManagement>`, with every BOM it imports
    already folded in underneath it.

    Maven's precedence, kept: an entry written here beats one an imported
    BOM manages, and among imports the FIRST declared wins — so the
    imported map is built first and the POM's own entries `update` over it.
    A BOM is read through the same inheritance walk a parent is, because a
    BOM's own versions are routinely properties defined in ITS parent.
    """
    unreadable: list[str] = []
    own: dict[str, str] = {}
    imported: dict[str, str] = {}
    for dependency in pom.findall("m:dependencyManagement/m:dependencies/m:dependency", POM_NS):
        coordinate = coordinate_of(dependency)
        raw = text_of(dependency, "version")
        if coordinate is None or raw is None:
            continue
        scope = text_of(dependency, "scope")
        kind = text_of(dependency, "type")
        if scope != _IMPORT_SCOPE or kind != "pom":
            own[coordinate] = raw
            continue
        version = _interpolated(raw, properties)
        if version is None:
            unreadable.append(
                f"{coordinate}: imported BOM version `{raw}` names a property no pom this "
                f"analysis could read defines"
            )
            continue
        located = local_repository_pom(coordinate, version)
        bom = parsed_pom(located)
        if bom is None or depth >= _MAX_INHERITANCE_DEPTH or located in seen:
            unreadable.append(
                f"{coordinate}:{version}: imported BOM not in the local repository "
                f"(expected at {repository_layout(coordinate, version)[: -len('.jar')]}.pom)"
            )
            continue
        bom_properties, bom_managed, _, up = inherited_model(
            bom, located.parent, depth + 1, seen | {located}
        )
        unreadable.extend(up)
        for managed_coordinate, managed_raw in bom_managed.items():
            # Resolved in the BOM's OWN property context, here, rather than
            # carried raw: `${spring-framework.version}` means whatever the
            # BOM's chain says it means, and the importing module's
            # properties are a different namespace that must not answer it.
            settled = _interpolated(managed_raw, bom_properties)
            if settled is not None:
                imported.setdefault(managed_coordinate, settled)
            else:
                # REPORTED, never dropped. This branch did not exist, so an entry whose
                # version named nothing readable vanished from the map AND from the
                # reasons — and a module then reported a dependency unresolved for a
                # cause nothing in `metadata.json` could explain. Four wrong theories
                # about `OI-139` survived on that silence.
                unreadable.append(
                    f"{managed_coordinate}: managed by {coordinate}:{version} at version "
                    f"`{managed_raw}`, which names a property no pom this analysis "
                    f"could read defines"
                )
    imported.update(own)
    return imported, unreadable


def _declared_release(pom: ElementTree.Element, properties: dict[str, str]) -> int | None:
    """The compiler target release this module's BUILD declares, or `None`.

    §8.2 admits it: a value written in the pom is code, not a deployment
    possibility. It is the primary source for multi-release SELECTION —
    which overlay of a class actually loads is a property of the module
    doing the depending, and this is where that module says so.

    **Order, and it is Maven's own rather than the spec's listing order.**
    maven-compiler-plugin's `<configuration><release>` is read FIRST because
    `maven.compiler.release` is merely the default EXPRESSION for that
    parameter, so an explicit configuration overrides the property. Then the
    properties in decreasing specificity: `release`, `target`, `source`, and
    finally the version property the Spring Boot parent sets and nothing else.

    `1.8` and `8` both mean 8 — the legacy `1.x` spelling is still what
    `<source>`/`<target>` carry in older builds, and reading only one of the
    two would silently miss half the estate. A value that is neither is
    ignored rather than guessed at: a `${property}` nothing defines, or a
    toolchain expression, is not a release this detector can honestly claim.
    """
    # `build/plugins` ONLY — not `.//plugin`, which also matches
    # `build/pluginManagement/plugins`, `reporting/plugins` and every
    # `profile`. Measured: with pluginManagement pinning 11 and
    # build/plugins overriding to 21, a document-order search answers 11
    # where Maven uses 21. pluginManagement declares a DEFAULT for plugins
    # a module chooses to use; it is not itself a use. And a profile is a
    # §8.2 possibility — active in some invocations, not others — so
    # reading one as though it were the declared release states a value
    # this analysis cannot know applies.
    for element in pom.iterfind("m:build/m:plugins/m:plugin", POM_NS):
        artifact = element.find("m:artifactId", POM_NS)
        if artifact is None or (artifact.text or "").strip() != "maven-compiler-plugin":
            continue
        release = element.find("m:configuration/m:release", POM_NS)
        if release is not None:
            parsed = _release_number(_interpolated((release.text or "").strip(), properties))
            if parsed is not None:
                return parsed
    for key in (
        "maven.compiler.release",
        "maven.compiler.target",
        "maven.compiler.source",
        "java.version",
    ):
        if key in properties:
            parsed = _release_number(_interpolated(properties[key], properties))
            if parsed is not None:
                return parsed
    return None


def _release_number(declared: str | None) -> int | None:
    """`17` and `1.8` both parse; anything else is None rather than a guess."""
    if not declared:
        return None
    text = declared.strip()
    if text.startswith("1.") and text[2:].isascii() and text[2:].isdigit():
        text = text[2:]
    # `isascii()` as well as `isdigit()`: the latter is TRUE for superscript
    # `²` (which `int()` then refuses, crashing the detector) and for
    # Arabic-Indic digits (which `int()` silently accepts as a release
    # nobody wrote). Measured both.
    if not (text.isascii() and text.isdigit()):
        return None
    release = int(text)
    # A release below 1 is not a release, and the upper bound is what keeps
    # an unbounded value out of a `::BIGINT` cast downstream — measured:
    # `str.isdigit()` accepted a 21-digit number that reached it.
    return release if 1 <= release <= 1000 else None


def _project_properties(pom: ElementTree.Element) -> dict[str, str]:
    """Maven's built-in `project.*` properties for THIS pom.

    They are not `<properties>` entries and no pom declares them, so a reader that
    interpolates only from `<properties>` resolves nothing for them — and
    `${project.version}` is how a Spring Cloud component BOM versions its own
    artifacts: 6 of 8 managed entries in `spring-cloud-gateway-dependencies:5.0.0`,
    and every one of the four starters `spring-petclinic-api-gateway` declares
    (`scripts/probes/cp35_bom_chain.md`). Before this existed those entries were
    dropped, so a gateway's whole route table derived nothing (`OI-139`).

    **Scoped to this pom, which is the whole point.** `inherited_model` calls this
    once per pom it opens, so an imported BOM's entries are settled against the BOM's
    own version rather than the importing module's. Answering them from the module
    would write a coordinate that does not exist into the version map — a silent wrong
    answer where there is otherwise an honest `dependencies_not_resolved` entry.

    `groupId` and `version` fall back to `<parent>`'s, which is Maven's rule for a pom
    that omits them. The three spelled here are the ones a version string uses;
    `project.name` and the rest are not version material and are left out rather than
    half-supported.
    """
    parent = pom.find("m:parent", POM_NS)
    group = text_of(pom, "groupId")
    version = text_of(pom, "version")
    if parent is not None:
        group = group or text_of(parent, "groupId")
        version = version or text_of(parent, "version")
    artifact = text_of(pom, "artifactId")
    return {
        f"project.{name}": value
        for name, value in (
            ("groupId", group),
            ("artifactId", artifact),
            ("version", version),
        )
        if value is not None
    }


def _properties(pom: ElementTree.Element) -> dict[str, str]:
    """This POM's own `<properties>`, by their bare names."""
    block = pom.find("m:properties", POM_NS)
    if block is None:
        return {}
    return {
        child.tag.removeprefix(f"{{{POM_NS['m']}}}"): (child.text or "").strip()
        for child in block
        if isinstance(child.tag, str)
    }


def _declared_versions(pom: ElementTree.Element) -> dict[str, str | None]:
    """Every dependency this POM declares, mapped to its RAW `<version>`
    text — `None` where the element is absent, which is the shape that
    sends the caller to the managed versions.

    Scope is deliberately not read, and the cost is stated: a `test`-scoped
    dependency is in this set, so the Maven side over-states the COMPILE
    classpath where the Gradle side reports exactly it. It matched what a
    POM parse recorded before F1 and narrowing it is a separate decision
    with its own evidence, not a detail to slip into a widening.
    """
    return {
        coordinate: text_of(dependency, "version")
        for dependency in pom.findall("m:dependencies/m:dependency", POM_NS)
        if (coordinate := coordinate_of(dependency)) is not None
    }
