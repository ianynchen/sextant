"""Names the path of one artifact in the local Maven repository."""

from pathlib import Path


def _repository_layout(coordinate: str, version: str) -> str:
    """Where one coordinate sits WITHIN a Maven repository —
    `<group as directories>/<artifact>/<version>/<artifact>-<version>.jar`,
    relative to the repository root and never anchored to one.

    The half of the location that is true on every machine, which is what makes
    it safe to publish: the reader supplies the root they actually have.
    """
    group, _, artifact = coordinate.partition(":")
    return f"{'/'.join(group.split('.'))}/{artifact}/{version}/{artifact}-{version}.jar"


def _local_repository_archive(coordinate: str, version: str) -> Path:
    """Maven's own local-repository layout for one coordinate — resolved at
    call time rather than at import, so a test or a caller that moves `HOME`
    is not answered from whatever it was when this module loaded."""
    return Path.home() / ".m2" / "repository" / _repository_layout(coordinate, version)


def _local_repository_pom(coordinate: str, version: str) -> Path:
    """The same layout, for the POM beside the archive. A parent and an
    imported BOM are both published as `.pom` and nothing else, so this is the
    only file there is to read for either."""
    return Path(_local_repository_archive(coordinate, version).as_posix()[: -len(".jar")] + ".pom")
