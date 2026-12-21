"""`## Traces`: one walk per root, drawn in full (`trace_tables.py`).

Always present, `None found.` included: "nothing in this module starts any work" is a finding."""

from sextant.egress.render.document_model import MachineHeading
from sextant.egress.render.section import Built, Document, Section
from sextant.egress.render.trace_candidates import candidate_sites
from sextant.egress.render.trace_tables import trace_sections


def build(document: Document) -> Built:
    return Built(
        (
            MachineHeading(2, "Traces"),
            *trace_sections(document.traces, document.redactor, candidate_sites(document)),
        )
    )


SECTION = Section("traces", reads=("candidate_presence",), build=build)
