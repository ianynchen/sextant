"""Reads one file's facts until its module-level types settle."""

import ast
from dataclasses import dataclass, field

from sextant.domain.facts import Fact
from sextant.ingress.extract.python.body_reader import BodyReader
from sextant.ingress.extract.python.calls import FileContext
from sextant.ingress.extract.python.frames import ModuleType
from sextant.ingress.extract.python.module_names import rebound_names


@dataclass(frozen=True)
class FileFacts:
    """One file's facts, and what in it was not read: one line per class whose parents
    stop early, for the document's `partial_reason` (D00 §2)."""

    facts: list[Fact]
    not_read: list[str]
    # What the reading could not settle about the file as a whole, for the uncovered list.
    notes: list[str] = field(default_factory=list)


def file_facts(tree: ast.Module, context: FileContext, last_line: int) -> FileFacts:
    """Every structural fact of one parsed file, in source order.

    A module-level name's type is that of every value written to it in the file (design
    2026-11-06-reading-decorators §3b), and a value's type can rest on another name's
    (`module` is made by `cli.group()`). The first reading answers from the writes read
    so far, and is kept where every answer is the one all the writes give: a name
    written before it is read, the usual order. Else the file is read again from no
    types, each time with the types the reading before found, until a reading finds no
    new type for a name it asked about. A type is only ever added there (a write whose
    type is known stays known), so those readings end, at most one per name."""
    rebound = rebound_names(tree, context.index, context.here)
    reader = BodyReader(context, rebound, None)
    reader.declarations.module(tree, last_line)
    if reader.module_types.agrees(reader.module_types.collect()):
        return FileFacts(reader.state.facts, reader.declarations.not_read)
    known: dict[str, ModuleType] = {}
    # Each reading that does not end adds a type to at least one name.
    limit = len(reader.module_types.written_names()) + 1
    for _ in range(limit):
        reader = BodyReader(context, rebound, known)
        reader.declarations.module(tree, last_line)
        found = reader.module_types.collect()
        if reader.module_types.agrees(found):
            return FileFacts(reader.state.facts, reader.declarations.not_read)
        known = found
    # A defect in the rule (it only ever adds a type): the file keeps a reading with no
    # module-level types at all, which claims nothing, and a note names it.
    reader = BodyReader(context, rebound, {})
    reader.declarations.module(tree, last_line)
    note = (
        f"the types of its module-level names did not settle in {limit} readings, "
        "so none is written"
    )
    return FileFacts(reader.state.facts, reader.declarations.not_read, [note])
