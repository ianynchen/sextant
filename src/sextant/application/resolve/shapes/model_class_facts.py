"""Reads a model's class and call facts once per pass."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.value_index import UNPACKED_SLOT, argument_slot
from sextant.domain.symbols import bare_descriptor, owner_of

# A class body's own method (D00 §5a): the value a class-body annotation writes is made there.
_CLASS_BODY = "<clinit>("
# An argument written as something no literal reading answers.
_UNREAD = object()


# `_paths`' answers where the class body writes no value, and where it writes one no path of
# which the walk gives.
_NO_VALUE: Mapping[str, Any] = {}
_VALUE_NOT_READ: Mapping[str, Any] = {"arguments": []}


def _class_bodies(workspace: Workspace) -> dict[str, str]:
    """Each class's body method, `<clinit>`, by bare class symbol (D00 §5a). Read through
    `Workspace.once`: facts only."""
    found: dict[str, str] = {}
    for row in workspace.query("declared_symbols"):
        symbol = str(row["symbol"])
        bare = bare_descriptor(symbol)
        owner = owner_of(bare)
        if owner is not None and bare.startswith(owner + _CLASS_BODY):
            found[owner] = symbol
    return found


@dataclass(frozen=True)
class LibraryBody:
    """A library class whose type header read its body (fact schema 12, task 9c): the
    functions it defines, by name. Its names, their values and the calls that made them are
    the header document's own facts, read as a module class's are."""

    methods: Mapping[str, Mapping[str, Any]]


def library_bodies(workspace: Workspace) -> dict[str, LibraryBody]:
    """Each library class whose header read its body, by bare class symbol. Read through
    `Workspace.once`: facts only."""
    return {
        bare_descriptor(str(row["symbol"])): LibraryBody(
            methods={str(entry["name"]): entry for entry in _json(row["methods"]) or []}
        )
        for row in workspace.query("type_header_bodies")
    }


def _class_keywords(workspace: Workspace) -> dict[str, list[Any]]:
    """Each class's class-statement keywords, a module class's and a library class's alike, by
    bare class symbol. Read through `Workspace.once`: facts only."""
    return {
        bare_descriptor(str(row["symbol"])): list(_json(row["keywords"]) or [])
        for row in workspace.query("class_keywords")
    }


def _json(value: Any) -> Any:
    """A JSON column as the workspace hands it back: text, or already read."""
    return json.loads(value) if isinstance(value, str) else value


def _class_methods(workspace: Workspace) -> dict[str, dict[str, Any]]:
    """Each module class's methods, by bare class symbol, each name to its declared return.
    Read through `Workspace.once`: facts only."""
    found: dict[str, dict[str, Any]] = {}
    for row in workspace.query("method_declarations"):
        bare = bare_descriptor(str(row["symbol"]))
        owner = owner_of(bare)
        if owner is None:
            continue
        name = bare[len(owner) :].split("(")[0]
        signature = _json(row["signature"]) or {}
        found.setdefault(owner, {}).setdefault(
            name, signature.get("returns") if isinstance(signature, dict) else None
        )
    return found


def _class_body_writes(workspace: Workspace) -> dict[str, list[tuple[str, Mapping[str, Any]]]]:
    """Each field's writes its own class's body makes, `(writer, value)`, by bare field symbol.
    Read through `Workspace.once`: facts only."""
    found: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    for row in workspace.query("field_writes"):
        written, writer, symbol = row.get("value"), row.get("written_by"), row.get("field")
        if written is None or writer is None or symbol is None:
            continue
        owner = owner_of(str(symbol))
        if owner is None or not bare_descriptor(str(writer)).startswith(owner + _CLASS_BODY):
            continue
        entry = json.loads(str(written)) if isinstance(written, str) else written
        if isinstance(entry, dict):
            found.setdefault(str(symbol), []).append((str(writer), entry))
    return found


def _closure(start: str, ancestry: Mapping[str, list[tuple[str, str, bool]]]) -> list[str]:
    """`start` and its ancestors, breadth-first in written order."""
    order: list[str] = []
    queue = [start]
    while queue:
        current = queue.pop(0)
        if current in order:
            continue
        order.append(current)
        queue.extend(parent for parent, _, _ in ancestry.get(current, []))
    return order


def _call_of(site: Mapping[str, Any] | None) -> tuple[str, str] | None:
    if not site:
        return None
    return (str(site.get("owner")), str(site.get("name")))


def _argument(arguments: list[Any], reference: Any) -> dict[str, Any] | None:
    """The argument a catalog reference names, None where it is not written; an unpacked value
    that may be it is not read."""
    if reference is None or not arguments:
        return None
    slot = argument_slot(arguments, reference)
    if slot == UNPACKED_SLOT:
        return {"kind": "unresolved"}
    return None if slot is None else arguments[slot]


def _literal(argument: dict[str, Any] | None) -> Any:
    """An argument's literal value; None where it is not written or written `None`, `_UNREAD`
    where it is written as anything else."""
    if argument is None or argument.get("kind") == "null":
        return None
    if argument.get("kind") in ("string", "int", "long", "boolean"):
        return argument.get("value")
    return _UNREAD


def _first(
    arguments: list[Any],
    call: tuple[str, str] | None,
    entries: tuple[tuple[tuple[str, str], Any], ...],
) -> Any:
    """The first of `entries` written on `call` as a string, `_UNREAD` where the first written
    is anything else, None where none is written."""
    for declared, reference in entries:
        if declared != call:
            continue
        value = _literal(_argument(arguments, reference))
        if value is None:
            continue
        return value if isinstance(value, str) else _UNREAD
    return None


def _merged(earlier: Any, later: Any) -> Any:
    """One attribute merged over two calls: the later call's where it writes one."""
    return earlier if later is None else later


def _named(written: Any, generated: str | None) -> str | None:
    """A name: the one written, else the generator's (None where it is not read)."""
    if isinstance(written, str):
        return written
    return generated
