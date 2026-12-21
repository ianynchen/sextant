"""`## Catalogs skipped`: the framework knowledge this scan could not feed. Absent where every
catalog ran."""

from sextant.egress.render.document_model import MachineHeading, MachineList, runs_of
from sextant.egress.render.section import Built, Document, Section


def build(document: Document) -> Built:
    skipped_catalogs = document.report.skipped_catalogs
    if not skipped_catalogs:
        return Built(())
    items = tuple(
        runs_of(f"`{skipped.catalog_id}` requires {', '.join(skipped.missing_capabilities)}")
        for skipped in skipped_catalogs
    )
    return Built((MachineHeading(2, "Catalogs skipped"), MachineList(items)))


SECTION = Section("skipped catalogs", reads=(), build=build)
