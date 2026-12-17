"""Lists the symbols that declare one annotation."""

from sextant.application.ports.workspace import Workspace


def annotated_symbols(workspace: Workspace, annotation: str | None) -> set[str] | None:
    """Every symbol carrying `annotation` itself — `annotations` holds the
    annotations a class file declares, never inherited ones, which is what the
    framework reads (CP-53 row 9). `annotation` is the symbol a catalog's word was read into;
    `None` when the catalog names none."""
    if annotation is None:
        return None
    return {
        str(row["target"])
        for row in workspace.query("annotations")
        if str(row["annotation"]) == annotation
    }
