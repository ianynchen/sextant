"""Finds the calls on an attribute of `cls` that a class below the caller's writes again.

`cls.objects.live()` in a base class runs on the class the method is called through: where
`class Doc(Base): objects = LiveManager()`, the call may run `LiveManager.live`, whatever the
base's own `objects` is. The facts name what the base's is; the binder reads the rest.
"""

from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import VIRTUAL, dispatch_of
from sextant.domain.symbols import bare_descriptor, member_name, owner_of

# The method a class body runs as (D00 §5a).
_CLASS_BODY = "<clinit>("
# The key of a projected call that holds the owner its facts name.
WRITTEN_OWNER = "written_owner"


def reads_below(workspace: Workspace, sites: list[dict[str, Any]]) -> dict[tuple[str, int], str]:
    """Each such call, `(caller, ordinal)`, to the attribute as one of the caller's class.
    Empty where an attribute is not looked up by its name on the object (`CallRules`)."""
    dispatch = workspace.once(dispatch_of)
    if not dispatch.rules.attributes_by_name:
        return {}
    on_class = {
        str(row["symbol"])
        for row in workspace.query("method_declarations")
        if isinstance(row["modifiers"], dict) and row["modifiers"].get("static")
    }
    written = {
        bare_descriptor(str(row["field"]))
        for row in workspace.query("field_writes")
        if row["field"] is not None and _CLASS_BODY in str(row["written_by"])
    }
    found: dict[tuple[str, int], str] = {}
    for site in sites:
        field = site["receiver_field"]
        if (
            field is None
            or site["owner"] is None
            or site["invoke_kind"] != VIRTUAL
            or site["receiver_field_kind"] is not None
            or str(site["caller"]) not in on_class
        ):
            continue
        reader, name = owner_of(bare_descriptor(str(site["caller"]))), member_name(str(field))
        if (
            reader is not None
            and owner_of(str(field)) in dispatch.lookup_order(reader)
            and any(f"{one}{name}." in written for one in dispatch.subtypes.get(reader, ()))
        ):
            found[(str(site["caller"]), int(site["ordinal"]))] = f"{reader}{name}."
    return found


def as_read_below(row: dict[str, Any], below: dict[tuple[str, int], str]) -> dict[str, Any]:
    """`row`, its owner left to the binder where it is one of `below`; else `row` itself."""
    field = below.get((str(row["caller"]), int(row["ordinal"])))
    if field is None:
        return row
    return {**row, "owner": None, "receiver_field": field, WRITTEN_OWNER: row["owner"]}
