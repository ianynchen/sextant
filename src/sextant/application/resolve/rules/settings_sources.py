"""Which modules of the program are settings modules, and the names each holds (ruling R3 of
2026-11-25). A settings module holds the setting a catalog names (`matches.root_setting`), by
its own write or by a `from m import *`, and its module name is the environment."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.rules.config import (
    TEST_TOOL_LANGUAGE,
    config_model_of,
    settings_named,
)
from sextant.application.resolve.values import shared_index
from sextant.application.resolve.values.statements import StatedReturns
from sextant.domain.symbols import bare_descriptor, dotted_type, member_name, owner_of


@dataclass(frozen=True)
class SettingsSource:
    environment: str
    # name -> (field symbol, writer, document) of one write of it.
    held: Mapping[str, tuple[str, str, str]]

    def read_of(self, name: str) -> dict[str, Any]:
        """A read of `name` in the module's own body, as a site the value walk takes."""
        symbol, writer, _ = self.held[name]
        return {
            "caller": writer,
            "ordinal": -1,
            "arguments": [{"kind": "field", "symbol": symbol}],
        }


def settings_sources(resolve: Resolve) -> list[SettingsSource]:
    """Every settings module that is an environment, in the order of their names."""
    workspace, catalogs = resolve.workspace, resolve.catalogs
    settings = settings_named(catalogs)
    if not settings:
        return []
    declared = {
        bare_descriptor(str(row["symbol"])): str(row["document_id"])
        for row in workspace.query("fields")
        if row["static"]
    }
    held: dict[str, dict[str, tuple[str, str, str]]] = {}
    for row in workspace.query("field_writes"):
        bare = bare_descriptor(str(row["field"]))
        module = owner_of(bare)
        if (
            module is None
            or bare != f"{module}{member_name(bare)}."
            or bare not in declared
            or row["written_by"] is None
        ):
            continue  # a field of a class, or a write no method is named for
        held.setdefault(module, {}).setdefault(
            member_name(bare), (str(row["field"]), str(row["written_by"]), declared[bare])
        )
    modules = sorted(module for module, names in held.items() if settings & names.keys())
    if not modules:
        return []
    modules = _environments(workspace, catalogs, shared_index(resolve), modules, held)
    return [SettingsSource(dotted_type(module), held[module]) for module in modules]


def _environments(
    workspace: Workspace,
    catalogs: Sequence[Catalog],
    index: ValueIndex,
    modules: list[str],
    held: Mapping[str, Mapping[str, tuple[str, str, str]]],
) -> list[str]:
    """`modules`, the settings modules, without the building blocks and the test settings
    (ruled 2026-11-26, D3).

    A building block is a module another settings module takes a name of (`from m import
    *`), unless code starts a process with it. A start is a stated environment read of a key
    the model's `profiles.active_keys` names whose default is the module's name as a written
    text (`os.environ.setdefault("DJANGO_SETTINGS_MODULE", "app.settings")`).

    Test settings are the module the test tool's settings file names with such a key
    (`DJANGO_SETTINGS_MODULE = app.settings_test` under `[pytest]`), where it builds on
    another settings module: only the tests select it, so it is test code, and a start with
    it (a benchmark script) is test code too. It is no environment and no builder. A module
    the file names that builds on no other is the one the deployment runs as well
    (bookwyrm). A model with no such key keeps every module."""
    selectors = set(config_model_of(catalogs).get("profiles", {}).get("active_keys") or ())
    if not selectors:
        return modules
    # settings module -> the settings modules it takes a name of.
    builds_on: dict[str, set[str]] = {}
    for module in modules:
        for name, (symbol, _, _) in held[module].items():
            for _, entry in index.writes.constants.get(symbol, ()):
                source = bare_descriptor(str(entry.get("symbol") or ""))
                giver = owner_of(source) if entry.get("kind") == "field" else None
                if giver in modules and giver != module and member_name(source) == name:
                    builds_on.setdefault(module, set()).add(giver)
    tool = {
        str(row["document_id"])
        for row in workspace.query("documents")
        if row["language"] == TEST_TOOL_LANGUAGE
    }
    named = {
        str(row["value"])
        for row in workspace.query("config_entries")
        if str(row["document_id"]) in tool and row["key_path"] in selectors
    }
    tests = {m for m in modules if dotted_type(m) in named and builds_on.get(m)}
    blocks = {
        giver for module, givers in builds_on.items() if module not in tests for giver in givers
    }
    started: set[str] = set()
    reads = index.code.fold(StatedReturns).environment_reads
    for row in index.calls.sites.values() if blocks else ():
        stated = reads.get((str(row.get("owner")), str(row["name"])))
        if stated is None or stated[1] is None:
            continue
        arguments = row["arguments"] or []
        written = [
            None if slot is None or slot == UNPACKED_SLOT else arguments[slot].get("value")
            for slot in (argument_slot(arguments, stated[0]), argument_slot(arguments, stated[1]))
        ]
        if written[0] in selectors and written[1] is not None:
            started.add(str(written[1]))
    return [m for m in modules if m not in tests and (m not in blocks or dotted_type(m) in started)]
