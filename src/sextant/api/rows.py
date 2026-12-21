"""Loads the rows that a document's sections, `metadata.json` and a bundle's index read."""

from collections.abc import Iterable

from sextant.application.ports.workspace import Workspace


def rows_of(workspace: Workspace, names: Iterable[str]) -> dict[str, list[dict[str, object]]]:
    """The rows of each named read, each read once however often it is named."""
    return {name: workspace.query(name) for name in dict.fromkeys(names)}
