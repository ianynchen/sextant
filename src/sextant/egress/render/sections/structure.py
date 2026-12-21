"""`## Structure`: the class diagram of the types the module exchanges."""

from sextant.domain.closed_sets import Anchor
from sextant.egress.render.contract_shapes import contract_nodes
from sextant.egress.render.diagrams import class_diagram
from sextant.egress.render.document_model import (
    Block,
    MachineDiagram,
    MachineHeading,
    MachineParagraph,
    runs_of,
)
from sextant.egress.render.section import Built, Document, Section


def build(document: Document) -> Built:
    """`after-component-overview` (2K design §6) is where this section ends: it IS this
    document's component overview, since the contract class diagram is the only place it draws
    the module's own types as a whole."""
    shapes = document.rows["shapes"]
    if shapes:
        nodes, edges = contract_nodes(
            shapes, document.rows["shape_fields"], document.rows["type_hierarchy"]
        )
        body: Block = MachineDiagram(class_diagram(nodes, edges).rstrip("\n"))
    else:
        body = MachineParagraph(runs_of("None derived."))
    return Built(
        (MachineHeading(2, "Structure"), body), places=((Anchor.AFTER_COMPONENT_OVERVIEW, 2),)
    )


SECTION = Section("structure", reads=("shape_fields", "shapes", "type_hierarchy"), build=build)
