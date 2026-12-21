"""What a section of the document states about itself (`egress/render/section.py`): its name, the
tables it reads, and the function that builds it. `SECTIONS` lists each once, in the document's
order, and the assembly asks nothing else."""

import importlib
import pkgutil
import shutil
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

import pytest
from test_render import MODULE
from test_render_assembly import PROVENANCE

from fixture_build import compile_fixture
from sextant import api
from sextant.api.rows import rows_of
from sextant.application.resolve.passes.pipeline import ResolveReport
from sextant.domain.enrichment import EnrichmentOverlay
from sextant.egress.render import sections
from sextant.egress.render.document import assemble_module_document
from sextant.egress.render.document_model import (
    EnrichmentSection,
    MachineHeading,
    MachineParagraph,
    runs_of,
)
from sextant.egress.render.section import Built, Document, Section
from sextant.egress.render.sections import DOCUMENT_READS, SECTIONS
from sextant.storage.duckdb.named_sql import NAMED_QUERIES
from sextant.storage.duckdb.workspace import DuckDbWorkspace

FIXTURE = Path(__file__).parents[2] / "fixtures" / "orders-service"


class _Recorded(Mapping[str, Sequence[dict[str, object]]]):
    """A document's rows that remember which tables were asked for."""

    def __init__(self, rows: Mapping[str, Sequence[dict[str, object]]]) -> None:
        self._rows = rows
        self.asked: set[str] = set()

    def __getitem__(self, name: str) -> Sequence[dict[str, object]]:
        self.asked.add(name)
        return self._rows[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)


def _document(rows: Mapping[str, Sequence[dict[str, object]]], **named: object) -> Document:
    return Document(MODULE, ResolveReport(facts_loaded=0), "a3f91c", rows, **named)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def fixture_rows(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[dict[str, object]]]:
    """Every table the document reads, of the analysed `orders-service` fixture: it has a row of
    most of them, so no section stops at its "None found."."""
    compile_fixture(FIXTURE)
    root = tmp_path_factory.mktemp("sections") / "orders-service"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns(".sextant"))
    api.analyze(root)
    workspace = DuckDbWorkspace(root / ".sextant" / "workspace.duckdb")
    try:
        return rows_of(workspace, DOCUMENT_READS)
    finally:
        workspace.close()


def test_a_section_reads_exactly_the_tables_it_states(fixture_rows):
    """One missing would be hidden by another section that states it, and one too many loads a
    table for nothing."""
    read = {}
    for section in SECTIONS:
        rows = _Recorded(fixture_rows)
        section.build(_document(rows))
        read[section.name] = rows.asked
    assert read == {section.name: set(section.reads) for section in SECTIONS}


def test_every_module_of_the_package_is_in_the_list():
    modules = [
        importlib.import_module(f"{sections.__name__}.{one.name}")
        for one in pkgutil.iter_modules(sections.__path__)
    ]
    assert len(modules) == len(SECTIONS) == len({section.name for section in SECTIONS})
    assert {id(module.SECTION) for module in modules} == {id(section) for section in SECTIONS}


def test_every_table_a_section_states_is_a_named_read():
    assert set(DOCUMENT_READS) - set(NAMED_QUERIES) == set()
    assert set(DOCUMENT_READS) == {name for section in SECTIONS for name in section.reads}


def test_an_addition_is_one_place():
    """A section is added by stating it and listing it: its blocks go at the end, its tables are
    its own, and a claim about the place it names lands between its blocks."""
    identity = ("http", None, "/planted", "planted_question")

    def planted(document: Document) -> Built:
        [row] = document.rows["planted"]
        return Built(
            (MachineHeading(2, "Planted"), MachineParagraph(runs_of(str(row["said"])))),
            places=((identity, 1),),
        )

    extra = Section("planted", reads=("planted",), build=planted)
    protocol, method, path, kind = identity
    overlay = EnrichmentOverlay.model_validate(
        {
            "produced_by": PROVENANCE,
            "claims": [
                {
                    "kind": "verdict",
                    "evidence": "llm",
                    "anchor": "beside-open-question",
                    "question": {
                        "protocol": protocol,
                        "method": method,
                        "path": path,
                        "kind": kind,
                    },
                    "assessment": "an answer",
                    "because": "a reason",
                }
            ],
        }
    )
    rows = {**dict.fromkeys(DOCUMENT_READS, ()), "planted": [{"said": "a planted line"}]}

    blocks = assemble_module_document(_document(rows, overlay=overlay), (*SECTIONS, extra))

    heading, claim, line = blocks[-3:]
    assert heading == MachineHeading(2, "Planted")
    assert isinstance(claim, EnrichmentSection)
    assert line == MachineParagraph(runs_of("a planted line"))
