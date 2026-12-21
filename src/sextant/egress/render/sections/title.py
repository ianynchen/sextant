"""The document's title, and the commit it was generated from."""

from sextant.egress.render.document_model import MachineHeading, MachineParagraph, runs_of
from sextant.egress.render.section import Built, Document, Section


def build(document: Document) -> Built:
    return Built(
        (
            MachineHeading(1, document.module.module_id),
            MachineParagraph(runs_of(f"Generated from commit `{document.commit}`.")),
        )
    )


SECTION = Section("title", reads=(), build=build)
