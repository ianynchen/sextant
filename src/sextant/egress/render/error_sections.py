"""Builds the error-handler sections of the document."""

from collections.abc import Callable, Sequence

from sextant.domain.symbols import bare_descriptor, member_name
from sextant.egress.render.condition_words import BeanConditions, condition_entries
from sextant.egress.render.document_model import (
    NONE_RECORDED,
    DetailEntry,
    MachineDetail,
    MachineParagraph,
    MachineTable,
    Section,
    code_run,
    runs_of,
    text_run,
)
from sextant.egress.render.viewmodel import simple_name

_ERROR_HEADERS = ("Exception", "Status", "Handler", "Declared by", "Scope", "Response")


def error_handler_sections(
    rows: Sequence[dict[str, object]], beans: BeanConditions
) -> list[Section]:
    """The `error_handlers` table, exception first.

    Exception first because that is what a reader looks a row up BY — "what
    does this service answer when an order is missing" — while the handler is
    the answer. The status is rendered through `member_name` rather than
    `simple_name`: the value is an enum REFERENCE, so the constant is the part
    after the type marker, and `simple_name` would keep the declaring type
    glued to it. `Declared by` and `Scope` sit together deliberately: they are
    one claim in two columns, and reading either alone gets a controller's own
    handler and an application-wide advice the wrong way round.

    A handler whose bean is conditional gets a detail block under the table stating where it
    exists (`condition_entries`); an unconditional handler gets none.
    """
    if not rows:
        return [MachineParagraph(runs_of("None found."))]
    table = tuple(
        (
            code_run(simple_name(str(row["exception"]))),
            text_run(_cell(row["status"], member_name)),
            code_run(bare_descriptor(str(row["handler"]))),
            text_run(_cell(row["declared_by"], simple_name)),
            text_run(_cell(row["scope"], str)),
            text_run(_cell(row["response_shape"], simple_name)),
        )
        for row in rows
    )
    sections: list[Section] = [MachineTable(_ERROR_HEADERS, table)]
    for row in rows:
        conditions = condition_entries(row["handler"], beans)
        if conditions:
            identity = code_run(simple_name(str(row["exception"]))) + text_run(" — ")
            header = DetailEntry(
                identity + code_run(bare_descriptor(str(row["handler"]))), None, None
            )
            sections.append(MachineDetail((header, *conditions)))
    return sections


def _cell(value: object, render: Callable[[str], str]) -> str:
    """One optional column, rendered or marked as not recorded. NULL keeps
    exactly one meaning in both tables — nothing evidenced it — and never
    becomes a guess at what the framework would have done."""
    return NONE_RECORDED if value is None else render(str(value))
