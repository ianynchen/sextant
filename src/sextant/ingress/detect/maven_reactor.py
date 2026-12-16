"""Finds the modules that one Maven reactor builds."""

from pathlib import Path
from xml.etree import ElementTree

from sextant.application.ports.detector import LibraryRoot
from sextant.ingress.detect.maven_pom import (
    POM_NS,
    coordinate_of,
    parent_pom_of,
    parsed_pom,
    required_text,
)


def sibling_roots(
    path: Path,
    pom: ElementTree.Element,
    coordinates: tuple[str, ...],
    versions: dict[str, str],
) -> tuple[LibraryRoot, ...]:
    """The compiled output of every reactor sibling this module DEPENDS ON, and of
    every sibling those depend on in turn (F4 §5.2, W24).

    **Declared dependencies, not every module in the reactor.** The first version of
    this walked the parent's whole `<modules>` list, and it was wrong on its face:
    `mall-admin` declares `mall-mbg` and `mall-security`, so `mall-portal` and
    `mall-demo` are not on its classpath at all — yet their documents entered its
    workspace, and `mall-portal`'s `@Scheduled` cron task rendered inside
    `mall-admin`'s own document. A type can only appear in this module's signatures
    if the module compiles against it, so the dependency list IS the right set.

    **Transitive, because the compiler is.** `CommonResult` lives in `mall-common`,
    which `mall-admin` reaches through `mall-security` — the shape 160 of its 160
    endpoints return. Stopping at direct dependencies would miss the type this whole
    item exists to read. The walk keeps a visited set: a reactor is a DAG by Maven's
    own rule, and an unbounded walk here would be a hang triggered by a build file.

    Each sibling's coordinate and version come from ITS OWN POM, never from the
    directory name — a `<module>` entry is a path and Maven does not require it to
    match the artifactId. A sibling whose POM cannot be read, or which has no
    compiled output, contributes nothing rather than a guess.
    """
    by_coordinate = _reactor_modules(path, pom)
    if not by_coordinate:
        return ()
    found: dict[str, LibraryRoot] = {}
    seen: set[str] = set()
    frontier = [c for c in coordinates if c in by_coordinate]
    while frontier:
        coordinate = frontier.pop(0)
        if coordinate in seen:
            continue
        seen.add(coordinate)
        sibling_dir, sibling_pom = by_coordinate[coordinate]
        classes = sibling_dir / "target" / "classes"
        if classes.is_dir() and any(classes.rglob("*.class")):
            # This module's own resolved version where it declared the sibling
            # directly; otherwise the sibling's OWN POM, inherited from the parent
            # the way Maven inherits it. A transitively-reached sibling —
            # `mall-common`, through `mall-security` — appears in neither this
            # module's `<dependencies>` nor its version map, and "unversioned"
            # would then travel into every symbol that sibling declares.
            declared_version = versions.get(coordinate) or required_text(
                sibling_pom, "version", sibling_dir, inherited=True
            )
            found[coordinate] = LibraryRoot(
                coordinate=coordinate,
                version=declared_version or "unversioned",
                archive=classes,
            )
        # Its own declared dependencies, so a sibling reached through a sibling is
        # reached at all.
        for dependency in sibling_pom.findall("m:dependencies/m:dependency", POM_NS):
            nested = coordinate_of(dependency)
            if nested is not None and nested in by_coordinate:
                frontier.append(nested)
    return tuple(found[key] for key in sorted(found))


def reactor_root(path: Path, pom: ElementTree.Element) -> tuple[Path, ElementTree.Element] | None:
    """The POM at the TOP of this module's reactor, with its path — or None where this
    module has no aggregating parent on disk. Pulled out of `_reactor_modules` so the
    Maven invocation (spec 2026-10-21 §3a) starts from the same root the sibling walk
    does, under the same containment rule."""
    parent = pom.find("m:parent", POM_NS)
    if parent is None:
        return None
    parent_path, parent_pom, _reason = parent_pom_of(parent, path)
    if parent_path is None or parent_pom is None:
        return None
    # **AND THE WALK STARTS AT THE TOP OF THE REACTOR, not at this module's parent**
    # (`OI-149`, the other half). A reactor is the whole tree from its root by Maven's
    # own definition, and a dependency can be up AND across:
    # `ruoyi-vue-pro`'s `yudao-module-mall/yudao-module-promotion` depends on
    # `yudao-module-system`, a ROOT-level module, and its neighbour
    # `yudao-module-product` on `yudao-framework/yudao-spring-boot-starter-web`, which
    # is in a different subtree. Descending from `yudao-module-mall` reaches neither.
    #
    # **An ancestor replaces this one only if it AGGREGATES THIS MODULE** — it declares
    # `<modules>`, and its directory contains the module being analysed. Both halves
    # are load-bearing, and the second was learned by breaking a pinned corpus:
    # `macrozheng/mall`'s root pom inherits from `spring-boot-starter-parent`, which
    # `parent_pom_of` resolves out of the local repository, so an unconditional climb
    # left `parent_path` inside `~/.m2` and DISCARDED the real reactor root.
    # `mall-admin` went from 629 shape fields to 73 — the field pin caught it.
    #
    # Containment is the reactor's own property rather than a heuristic: an aggregator
    # reaches its modules by relative `<module>` paths, so one that does not contain
    # this module cannot be the tree this module belongs to. It also ends the climb at
    # the project boundary without having to reason about where a pom was read from.
    climbed: set[Path] = {parent_path.resolve()}
    module_dir = path.resolve()
    while (grandparent := parent_pom.find("m:parent", POM_NS)) is not None:
        up_path, up_pom, _reason = parent_pom_of(grandparent, parent_path.parent)
        if up_path is None or up_pom is None or up_path.resolve() in climbed:
            break
        if up_pom.find("m:modules", POM_NS) is None or not module_dir.is_relative_to(
            up_path.parent.resolve()
        ):
            break
        parent_path, parent_pom = up_path, up_pom
        climbed.add(up_path.resolve())
    return parent_path, parent_pom


def _reactor_modules(
    path: Path, pom: ElementTree.Element
) -> dict[str, tuple[Path, ElementTree.Element]]:
    """Every module of this module's reactor, by coordinate, with its directory and
    its own parsed POM — including the children of a `<module>` that is itself an
    aggregator, which is the whole of `OI-149`.

    Reached through `<parent>` because `analyze` runs against ONE module's path: the
    detector's own `<modules>` walk descends from an aggregator and so never sees
    the siblings of the module being analysed. `parent_pom_of` applies Maven's own
    check that the POM at `<relativePath>` really declares the coordinates the
    `<parent>` names, so an unrelated aggregator sitting at that path is refused
    rather than read.
    """
    top = reactor_root(path, pom)
    if top is None:
        return {}
    parent_path, parent_pom = top

    found: dict[str, tuple[Path, ElementTree.Element]] = {}
    # **A `<module>` may itself be an aggregator, and its children are reactor
    # modules too** (`OI-149`). Resolving one level and stopping is what made a
    # shared type invisible: `YunaiV/ruoyi-vue-pro` puts the envelope every
    # controller returns in `yudao-framework/yudao-common`, and the root names only
    # `yudao-framework` — `<packaging>pom</packaging>`, no `target/classes`, nothing
    # to read. Measured there: 85 open shapes in one module and 45 in another, which
    # is the response contract of all 323 of their endpoints. `macrozheng/mall-swarm`
    # resolves the same envelope correctly for one reason only — its reactor is FLAT.
    #
    # **This widens the CANDIDATES and not the result.** `sibling_roots` still walks
    # this module's declared dependencies, transitively, and reads nothing else; a
    # module in the reactor that nothing here compiles against stays out, which is the
    # refusal that docstring was written for after `mall-portal`'s cron task rendered
    # inside `mall-admin`'s document.
    #
    # Breadth-first from the parent, with each aggregator's own directory as the base
    # its `<module>` paths resolve against — Maven's own rule, and the reason the base
    # travels on the frontier rather than being computed from `parent_path`.
    frontier: list[tuple[Path, ElementTree.Element]] = [(parent_path.parent, parent_pom)]
    # Keyed on the DIRECTORY, because that is what a `<module>` names and what a cycle
    # would repeat. A reactor is a DAG by Maven's own rule, so this bounds a walk that
    # a hand-written build file could otherwise make unbounded — the same guard, and
    # the same reason, as `sibling_roots`' own visited set.
    seen: set[Path] = {parent_path.parent.resolve()}
    while frontier:
        base, aggregator = frontier.pop(0)
        modules = aggregator.find("m:modules", POM_NS)
        if modules is None:
            continue
        for module in modules.findall("m:module", POM_NS):
            name = (module.text or "").strip()
            if not name:
                continue
            sibling = (base / name).resolve()
            if sibling == path.resolve() or sibling in seen:
                continue
            seen.add(sibling)
            sibling_pom = parsed_pom(sibling / "pom.xml")
            if sibling_pom is None:
                continue
            # Descend whatever it turns out to be. An aggregator is not asked for by
            # `<packaging>`: a pom carrying `<modules>` aggregates, and one carrying
            # none contributes nothing to the frontier anyway, so reading the element
            # that decides it is simpler than reading a declaration ABOUT it — and it
            # cannot disagree with itself the way the pair could.
            frontier.append((sibling, sibling_pom))
            # The sibling's OWN coordinates, inherited from its parent the way Maven
            # inherits them — never the directory name.
            group = required_text(sibling_pom, "groupId", sibling, inherited=True)
            artifact = required_text(sibling_pom, "artifactId", sibling)
            if group is None or artifact is None:
                continue
            found[f"{group}:{artifact}"] = (sibling, sibling_pom)
    return found
