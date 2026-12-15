"""Reads one `pom.xml`, or the parent it names."""

from pathlib import Path
from xml.etree import ElementTree

from sextant.ingress.detect.maven_repository import _local_repository_pom, _repository_layout

_POM_NS = {"m": "http://maven.apache.org/POM/4.0.0"}


def _text_of(element: ElementTree.Element, tag: str) -> str | None:
    """One child element's stripped text, or `None` where the child is absent
    or empty. An empty element is an absence rather than an empty value: a
    `<version/>` names no version."""
    child = element.find(f"m:{tag}", _POM_NS)
    if child is None or child.text is None or not child.text.strip():
        return None
    return child.text.strip()


def _coordinate_of(dependency: ElementTree.Element) -> str | None:
    """`groupId:artifactId`, or `None` for a declaration missing either — a
    dependency with no coordinate is a broken POM element, and skipping it is
    what this detector already did before it had a name for it."""
    group = _text_of(dependency, "groupId")
    artifact = _text_of(dependency, "artifactId")
    return None if group is None or artifact is None else f"{group}:{artifact}"


def _coordinates_of(pom: ElementTree.Element) -> str | None:
    """A POM's own `groupId:artifactId`, with groupId falling back to its
    parent's the way Maven's inheritance does. Read to CHECK a `<relativePath>`
    candidate is the parent it claims to be, never to identify a module."""
    group = _text_of(pom, "groupId")
    if group is None:
        parent = pom.find("m:parent", _POM_NS)
        group = None if parent is None else _text_of(parent, "groupId")
    artifact = _text_of(pom, "artifactId")
    return None if group is None or artifact is None else f"{group}:{artifact}"


def _parsed_pom(path: Path) -> ElementTree.Element | None:
    """A POM this resolution went looking for, or `None` where it is absent or
    unreadable.

    `None` rather than a raise, unlike `MavenDetector._parse_pom` (which reads the
    module's OWN pom, where malformed XML is a refusal): an ANCESTOR that
    cannot be parsed is a shortfall in reach, the caller names it in
    `dependencies_not_resolved`, and failing the whole detection over somebody
    else's published pom would answer a question nobody asked.
    """
    if not path.is_file():
        return None
    try:
        return ElementTree.parse(path).getroot()
    except ElementTree.ParseError:
        return None


def _parent_pom(
    parent: ElementTree.Element, pom_dir: Path
) -> tuple[Path | None, ElementTree.Element | None, str]:
    """The `<parent>` this POM names, as a file this detector opened.

    Maven's own order, and its own check: `<relativePath>` (defaulting to
    `../pom.xml`, and empty meaning "do not look on disk") is tried first
    and is ACCEPTED ONLY IF the pom there declares the coordinates the
    `<parent>` element names — an aggregator that is not this module's
    parent sits at exactly that path in plenty of real layouts, and reading
    its properties as inherited would be a fabrication. Otherwise the
    published pom in the local repository, which is where a parent from
    outside the repository lives once anything has built.
    """
    group = _text_of(parent, "groupId")
    artifact = _text_of(parent, "artifactId")
    version = _text_of(parent, "version")
    if group is None or artifact is None or version is None:
        return None, None, "a <parent> naming no groupId/artifactId/version cannot be read"
    coordinate = f"{group}:{artifact}"
    relative = parent.find("m:relativePath", _POM_NS)
    spelled = "../pom.xml" if relative is None else (relative.text or "").strip()
    if spelled:
        candidate = pom_dir / spelled
        if candidate.is_dir():
            candidate = candidate / "pom.xml"
        found = _parsed_pom(candidate)
        if found is not None and _coordinates_of(found) == coordinate:
            return candidate, found, ""
    published = _local_repository_pom(coordinate, version)
    found = _parsed_pom(published)
    if found is not None:
        return published, found, ""
    published_at = _repository_layout(coordinate, version)[: -len(".jar")]
    reason = (
        f"{coordinate}:{version}: no parent pom on disk at `{spelled or '(none declared)'}` "
        f"and none in the local repository (expected at {published_at}.pom)"
    )
    return None, None, reason


def _text(pom: ElementTree.Element, tag: str, path: Path, inherited: bool = False) -> str:
    # Named by its pom (2M final review wave, MINOR 3): "pom.xml has no
    # <groupId>" points nowhere in a many-pom reactor — the reader needs
    # to know WHICH pom.xml.
    node = pom.find(f"m:{tag}", _POM_NS)
    if node is None and inherited:
        node = pom.find(f"m:parent/m:{tag}", _POM_NS)
    if node is None or node.text is None:
        raise ValueError(f"{path / 'pom.xml'} has no <{tag}>")
    return node.text.strip()
