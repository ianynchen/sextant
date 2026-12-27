"""Which names of a module are a class and nothing else: what `app/a#Session.` names where another
file imports it. A file that reads the name cannot see that it is a class; the workspace holds
the class and every write of the name, so the resolver can. One rule for a call of the name
(`effective_calls`) and for the name given as an argument (`written_types`)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.domain.closed_sets import ConstructKind
from sextant.domain.symbols import bare_descriptor, field_type, is_type_descriptor

# A library module's construct kind (D00 §5 `type_header`).
_MODULE = ConstructKind.MODULE.value
_CHECKER_ONLY = "typing/type_check_only#"


@dataclass(frozen=True)
class ClassNames:
    """The classes the workspace declares or holds a header for, and the module names that are
    variables."""

    _types: frozenset[str]
    _variables: frozenset[str]

    def named(self, field: str) -> str | None:
        """The class the module name `field` (`app/a#Session.`) is, `app/a/Session#`; None
        where no class has that name, or the module also writes the name or declares it as a
        field: `Session = Client` after `class Session` makes it a variable, whatever it held
        first."""
        type_ = field_type(field)
        return type_ if type_ in self._types and field not in self._variables else None


def checker_only(workspace: Workspace) -> frozenset[str]:
    """The classes only a type checker sees (`@type_check_only`): a type file states them, and
    no program makes an object of one."""
    return frozenset(
        bare_descriptor(str(row["target"]))
        for query in ("type_header_annotations", "annotations")
        for row in workspace.query(query)
        if row["annotation"] == _CHECKER_ONLY
    )


def class_names(workspace: Workspace) -> ClassNames:
    """The names of the load, built once."""
    return workspace.once(_class_names)


def _class_names(workspace: Workspace) -> ClassNames:
    declared = {bare_descriptor(str(row["symbol"])) for row in workspace.query("declared_symbols")}
    # A library module's header is a type (ruling R4) that no call constructs: a module is
    # not callable, so `tenacity.retry(...)` is the function, never the submodule `retry`.
    headers = {
        bare_descriptor(str(row["symbol"]))
        for row in workspace.query("type_headers")
        if row["construct_kind"] != _MODULE
    }
    written = {
        bare_descriptor(str(row["field"]))
        for row in workspace.query("field_writes")
        if row["field"] is not None
    }
    return ClassNames(
        frozenset(symbol for symbol in declared if is_type_descriptor(symbol)) | headers,
        frozenset(declared | written),
    )


def makes_an_object(site: Mapping[str, Any], dispatch: Dispatch | None) -> bool:
    """Whether call `site` makes an object of a class: a construction, or a class the scanner
    wrote as a function of its module (a `TypedDict` runs no constructor), known by its header
    or its source."""
    if site.get("name") == "<init>":
        return True
    made = field_type(f"{site.get('owner')}{site.get('name')}.")
    return dispatch is not None and (made in dispatch.headers or made in dispatch.scanned)
