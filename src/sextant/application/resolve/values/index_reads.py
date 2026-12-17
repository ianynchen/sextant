"""Reads each fact query the value index is built from into its tables."""

import json
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.call_rules import CallRules
from sextant.application.resolve.base.effective_calls import effective_call_sites, settled_owners
from sextant.application.resolve.base.index_records import CallSites, ValueEdges
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import GUARDS, INIT
from sextant.application.resolve.base.written_types import implementations, written_parameter_types
from sextant.application.resolve.values.guards import covers, guards_of
from sextant.application.resolve.values.index_tables import (
    Shapes,
    bind_captures,
    record_hand_offs,
    record_store,
)
from sextant.application.resolve.values.terms import CLASS_BODY
from sextant.domain.symbols import bare_descriptor, method_name, owner_of


def read_call_sites(resolve: Resolve, shapes: Shapes) -> CallSites:
    """Each call site by `(method, ordinal)`, the calls made on each value and parameter, the
    owner the binding gave each, and the hand-offs each records in `shapes`. Its
    `class_receivers` are still empty: they are read through the writes of the fields
    (`class_receivers_of`)."""
    sites: dict[tuple[str, int], Mapping[str, Any]] = {}
    receivers: dict[tuple[str, int], list[int]] = {}
    # The PROJECTION, not the raw fact stream — the rows every engine reads (spec
    # 2026-09-19 §3), and the same rows `call_edges` derived every `bound_to_parameter`
    # edge's callee from. Reading the raw list beside a projected callee answered the
    # bridge's receiver for the sibling's parameter 0; the module docstring has the
    # measurement and the invariant.
    parameter_receivers: dict[tuple[str, int], list[int]] = {}
    rows = effective_call_sites(resolve.workspace)
    for row in rows:
        method, ordinal = str(row["caller"]), int(str(row["ordinal"]))
        sites[(method, ordinal)] = row
        if row["receiver"] is not None:
            receivers.setdefault((method, int(str(row["receiver"]))), []).append(ordinal)
        if row.get("receiver_parameter") is not None:
            parameter_receivers.setdefault(
                (method, int(str(row["receiver_parameter"]))), []
            ).append(ordinal)
        record_hand_offs(row, method, ordinal, shapes)
    return CallSites(
        sites=sites,
        receivers=_final(receivers),
        parameter_receivers=_final(parameter_receivers),
        rows=tuple(rows),
        class_receivers=frozenset(),
        bound_owners={
            (str(rows[position]["caller"]), int(str(rows[position]["ordinal"]))): owner
            for position, owner in settled_owners(resolve).items()
        },
    )


def _final[K, V](table: Mapping[K, Sequence[V]]) -> dict[K, tuple[V, ...]]:
    """`table` as a record holds it, in its own order."""
    return {key: tuple(value) for key, value in table.items()}


def read_value_edges(
    workspace: Workspace,
    sites: Mapping[tuple[str, int], Mapping[str, Any]],
    parameters: Mapping[str, tuple[str | None, ...]],
    returned_values: Mapping[str, tuple[tuple[int, Mapping[str, Any]], ...]],
    rules: CallRules,
) -> tuple[ValueEdges, dict[tuple[str, int], list[tuple[str, int, int]]]]:
    """`produced_by`, `returned_by` and `written_by`, each by the key the walk asks with, and
    the captures. With them, the callers of each parameter that no call edge is needed for:
    `bound_to_parameter` (slot for slot alone), then the captures."""
    producers: dict[tuple[str, int], list[int]] = {}
    returns: dict[tuple[str, int], list[tuple[int, str]]] = {}
    callers: dict[tuple[str, int], list[tuple[str, int, int]]] = {}
    writers: dict[str, list[tuple[str, int]]] = {}
    for edge in workspace.query("value_edges"):
        kind = str(edge["kind"])
        method = str(edge["from_method"])
        # **`to_ordinal` is parsed per BRANCH, not once above**, because not every edge is
        # about a call site: `written_by` is about a field, and a field has no ordinal. The
        # unconditional parse crashed the whole resolve on the first module carrying one —
        # `invalid literal for int() with base 10: 'None'` — which is a reminder that this
        # loop is a union of shapes rather than one shape with optional columns.
        if kind == "produced_by":
            ordinal = int(str(edge["to_ordinal"]))
            producers.setdefault((method, int(str(edge["from_value"]))), []).append(ordinal)
        elif kind == "returned_by":
            value = (method, int(str(edge["from_value"])))
            returns.setdefault(value, []).append(
                (int(str(edge["to_ordinal"])), str(edge["to_symbol"]))
            )
        elif kind == "bound_to_parameter" and not rules.arguments_by_name:
            parameter = (str(edge["to_symbol"]), int(str(edge["to_index"])))
            callers.setdefault(parameter, []).append(
                (method, int(str(edge["to_ordinal"])), parameter[1])
            )
        elif kind == "written_by":
            # The sixth edge: `binding -> (writing method, its parameter N)`. Several
            # writers of one binding are several entries, which is what the walk then
            # answers as several values — spec 2026-10-18 §4, where every writer in this
            # module makes the enumeration closed and therefore exact.
            writers.setdefault(str(edge["to_symbol"]), []).append(
                (method, int(str(edge["to_index"])))
            )
        # `read_from_binding` and `names_declaration` are read off the argument entry at
        # the slot instead — they carry no `to_index`, so neither can say which slot it
        # is about. The module docstring states the consequence.
    captured_as = bind_captures(sites, returned_values, producers, parameters, callers, rules)
    edges = ValueEdges(
        producers=_final(producers),
        returns=_final(returns),
        writers=_final(writers),
        captured_as=captured_as,
    )
    return edges, callers


class Declarations(NamedTuple):
    """What the method and constructor declarations state about each body."""

    parameters: dict[str, tuple[str | None, ...]]
    parameter_types: dict[str, tuple[str | None, ...]]
    call_parameters: dict[str, tuple[tuple[str | None, str | None], ...]]
    instance_methods: set[str]
    coroutines: set[str]
    declared_parameters: dict[tuple[str, int], Mapping[str, Any]]
    evaluated: dict[tuple[str, int], tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]]
    declared_returns: dict[str, Mapping[str, Any] | None]


def read_declarations(workspace: Workspace, rules: CallRules) -> Declarations:
    """Each body's parameters, their written types and defaults, and its written return."""
    parameters: dict[str, tuple[str | None, ...]] = {}
    parameter_types: dict[str, tuple[str | None, ...]] = {}
    call_parameters: dict[str, tuple[tuple[str | None, str | None], ...]] = {}
    instance_methods: set[str] = {
        str(row["symbol"]) for row in workspace.query("constructor_declarations")
    }
    coroutines: set[str] = set()
    for row in workspace.query("method_declarations"):
        modifiers = row.get("modifiers")
        if isinstance(modifiers, dict) and modifiers.get("static") is False:
            instance_methods.add(str(row["symbol"]))
        if isinstance(modifiers, dict) and modifiers.get("async"):
            coroutines.add(str(row["symbol"]))
    declared_parameters: dict[tuple[str, int], Mapping[str, Any]] = {}
    evaluated: dict[tuple[str, int], tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]] = {}
    if rules.written_types:
        declared_parameters.update(written_parameter_types(workspace.query("method_declarations")))
        declared_parameters.update(
            written_parameter_types(workspace.query("constructor_declarations"))
        )
    for row in (
        *implementations(workspace.query("method_declarations")),
        *implementations(workspace.query("constructor_declarations")),
    ):
        declared = row.get("signature")
        parsed = json.loads(str(declared)) if isinstance(declared, str) else declared
        if isinstance(parsed, dict):
            for position, entry in enumerate(parsed.get("parameters") or []):
                if not isinstance(entry, dict):
                    continue
                default, annotation = entry.get("default"), entry.get("annotation_value")
                if isinstance(default, dict) or isinstance(annotation, dict):
                    evaluated[(str(row["symbol"]), position)] = (
                        default if isinstance(default, dict) else None,
                        annotation if isinstance(annotation, dict) else None,
                    )
        if isinstance(parsed, dict):
            call_parameters[str(row["symbol"])] = tuple(
                (
                    position.get("name") if isinstance(position.get("name"), str) else None,
                    position.get("kind") if isinstance(position.get("kind"), str) else None,
                )
                for position in parsed.get("parameters") or []
                if isinstance(position, dict)
            )
    declared_returns: dict[str, Mapping[str, Any] | None] = {}
    for row in workspace.query("method_declarations"):
        declared = row.get("signature")
        if declared is None:
            continue
        parsed = json.loads(str(declared)) if isinstance(declared, str) else declared
        if not isinstance(parsed, dict):
            continue
        if rules.written_types:
            bare = bare_descriptor(str(row["symbol"]))
            written = parsed.get("returns")
            written = written if isinstance(written, dict) else None
            if bare in declared_returns and declared_returns[bare] != written:
                written = None
            declared_returns[bare] = written
    for row in implementations(workspace.query("method_declarations")):
        declared = row.get("signature")
        parsed = json.loads(str(declared)) if isinstance(declared, str) else declared
        if not isinstance(parsed, dict):
            continue
        named: list[str | None] = []
        typed: list[str | None] = []
        for position in parsed.get("parameters") or []:
            found = position.get("name") if isinstance(position, dict) else None
            named.append(str(found) if isinstance(found, str) and found else None)
            erased = position.get("erased_symbol") if isinstance(position, dict) else None
            typed.append(str(erased) if isinstance(erased, str) and erased else None)
        parameters[str(row["symbol"])] = tuple(named)
        parameter_types[str(row["symbol"])] = tuple(typed)
    return Declarations(
        parameters,
        parameter_types,
        call_parameters,
        instance_methods,
        coroutines,
        declared_parameters,
        evaluated,
        declared_returns,
    )


def read_method_returns(
    workspace: Workspace,
) -> tuple[dict[str, tuple[tuple[int, Mapping[str, Any]], ...]], set[str]]:
    """The values each method returns, by ordinal, and the methods that return at all."""
    returned_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]] = {}
    returning: set[str] = set()
    for row in workspace.query("method_returns"):
        returning.add(bare_descriptor(str(row["method"])))
        # DuckDB hands an explicit JSON null back as the four-character text `null`, not
        # as SQL NULL — the projection's own comment says so — so a void return is read
        # here rather than assumed away.
        text = row["value"]
        entry = None if text is None else json.loads(str(text))
        if not isinstance(entry, dict):
            continue
        if row.get(GUARDS) is not None:
            entry = {**entry, GUARDS: str(row[GUARDS])}
        method = str(row["method"])
        returned_values[method] = returned_values.get(method, ()) + (
            (int(str(row["ordinal"])), entry),
        )
    return returned_values, returning


class FieldWrites(NamedTuple):
    """What the `field_writes` say each binding is written with, and how."""

    constants: dict[str, list[tuple[str | None, Mapping[str, Any]]]]
    produced: dict[str, list[tuple[str, Mapping[str, Any]]]]
    stored: set[tuple[str, int]]
    stored_parameters: set[tuple[str, int]]
    field_rows: list[dict[str, object]]
    replaceable: set[str]
    init_writes: set[tuple[str, str | None]]
    parameter_tests: dict[tuple[str, str, int], set[str | None]]


def read_field_writes(workspace: Workspace, rules: CallRules) -> FieldWrites:
    """The constants and call results written into each binding, by a method that can run,
    and the constructor writes made on every object."""
    # Every method something in this module calls, which the dead-write test below reads.
    called = {
        str(row["callee"]) for row in workspace.query("call_edges") if row["callee"] is not None
    }

    # The constants written into bindings, read straight off the fact: a write from a
    # constant has no parameter and therefore no `written_by` edge in `value_edges`, which
    # is why this is a read of its own rather than a seventh arm of that query.
    #
    # **A write by a method that cannot run is skipped**, which the parameter arm gets for
    # free and this one has to ask for: crossing to a writer's callers answers `external`
    # when there are none, while a constant needs no crossing and would otherwise be
    # published however dead the write. The test is `private` AND never called — private is
    # unreachable from outside its class, so no caller means no execution, where a public
    # method with no caller is merely called by something unscanned (a container, a test).
    # Found by review: `private void switchToBackup() { this.topic = "backup"; }`, called by
    # nothing, published `backup` as a `resolved` destination.
    private = {
        str(row["symbol"])
        for row in workspace.query("method_visibility")
        if str(row["visibility"]) == "private"
    }
    dead = private - called
    constants: dict[str, list[tuple[str | None, Mapping[str, Any]]]] = {}
    produced: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    stored: set[tuple[str, int]] = set()
    stored_parameters: set[tuple[str, int]] = set()
    field_rows = list(workspace.query("fields"))
    instance_fields = frozenset(
        bare_descriptor(str(row["symbol"])) for row in field_rows if not row["static"]
    )
    replaceable: set[str] = set()
    init_writes: set[tuple[str, str | None]] = set()
    init_tests: dict[tuple[str, str | None], list[tuple[tuple[str, bool], ...]]] = {}
    parameter_tests: dict[tuple[str, str, int], set[str | None]] = {}
    for row in workspace.query("field_writes"):
        record_store(row, stored, stored_parameters)
        if (
            row.get("from_parameter") is not None
            and row.get("written_by") is not None
            and row["field"] is not None
        ):
            under = row.get(GUARDS)
            parameter_tests.setdefault(
                (str(row["field"]), str(row["written_by"]), int(str(row["from_parameter"]))), set()
            ).add(None if under is None else str(under))
        writer = row.get("written_by")
        if (
            writer is not None
            and row["field"] is not None
            and method_name(bare_descriptor(str(writer))) == INIT
        ):
            key = (bare_descriptor(str(row["field"])), owner_of(bare_descriptor(str(writer))))
            if row.get(GUARDS) is None:
                init_writes.add(key)
            else:
                init_tests.setdefault(key, []).append(
                    tuple((str(g["test"]), bool(g["holds"])) for g in guards_of(str(row[GUARDS])))
                )
        if row.get("replaceable") and row["field"] is not None:
            replaceable.add(str(row["field"]))
        written = row.get("value")
        if written is None or row["field"] is None:
            continue
        if row.get("written_by") is not None and str(row["written_by"]) in dead:
            continue
        # **A class-body value of an instance field is a default, not what an object holds**
        # (plan 3 ruling R23): a model's constructor the code never writes (pydantic's,
        # a dataclass's) sets the field per call, so reading the default as the value would
        # publish a per-call value as a fact. Only the settings rung reads it, as the
        # configuration default it is (`settings_fields`). A JVM class initializer writes
        # static fields alone, so this never applies there.
        if (
            rules.attributes_by_name
            and CLASS_BODY in str(row.get("written_by"))
            and bare_descriptor(str(row["field"])) in instance_fields
        ):
            continue
        entry = json.loads(str(written)) if isinstance(written, str) else written
        if not isinstance(entry, dict):
            continue
        if row.get(GUARDS) is not None:
            entry = {**entry, GUARDS: str(row[GUARDS])}
        # **A `source` makes the entry a value of the WRITER's frame**, which is the one
        # thing that separates the two maps: a constant is a value anywhere, a call's result
        # is a value id that only the method that produced it can resolve. A write naming no
        # method cannot be resolved there, so it stays with the constants and reads as the
        # unreadable entry it is.
        if entry.get("source") is not None and row.get("written_by") is not None:
            produced.setdefault(str(row["field"]), []).append((str(row["written_by"]), entry))
        else:
            writer = row.get("written_by")
            constants.setdefault(str(row["field"]), []).append(
                (None if writer is None else str(writer), entry)
            )
    # A constructor that writes a name in both arms of one test writes it on every object.
    init_writes.update(key for key, tests in init_tests.items() if covers(tests))
    return FieldWrites(
        constants,
        produced,
        stored,
        stored_parameters,
        field_rows,
        replaceable,
        init_writes,
        parameter_tests,
    )


def read_method_yields(
    workspace: Workspace,
) -> dict[str, tuple[tuple[int, Mapping[str, Any]], ...]]:
    """The values each generator yields, by ordinal."""
    yielded_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]] = {}
    for row in workspace.query("method_yields"):
        text = row["value"]
        entry = None if text is None else json.loads(str(text))
        if isinstance(entry, dict):
            method = str(row["method"])
            yielded_values[method] = yielded_values.get(method, ()) + (
                (int(str(row["ordinal"])), entry),
            )
    return yielded_values


class CallEdges(NamedTuple):
    """The `call_edges` the walk crosses, by caller and by callee."""

    edges: list[dict[str, object]]
    reached: frozenset[tuple[str, int]]
    called_at: dict[str, list[tuple[str, int]]]
    callees: dict[tuple[str, int], list[str]]


def read_call_edges(
    workspace: Workspace, value_edges: ValueEdges, writes: FieldWrites
) -> CallEdges:
    """The call edges that name a callee, the callees of each call site, and the calls of each
    writing method."""
    writers = value_edges.writers
    constants, produced = writes.constants, writes.produced
    edges = [row for row in workspace.query("call_edges") if row["callee"] is not None]
    reached = frozenset((str(row["caller"]), int(str(row["ordinal"]))) for row in edges)
    writing = (
        {method for entries in writers.values() for method, _ in entries}
        | {str(writer) for entries in constants.values() for writer, _ in entries if writer}
        | {writer for entries in produced.values() for writer, _ in entries}
    )
    called_at: dict[str, list[tuple[str, int]]] = {}
    callees: dict[tuple[str, int], list[str]] = {}
    for row in edges:
        callees.setdefault((str(row["caller"]), int(str(row["ordinal"]))), []).append(
            str(row["callee"])
        )
        if str(row["callee"]) in writing:
            called_at.setdefault(str(row["callee"]), []).append(
                (str(row["caller"]), int(str(row["ordinal"])))
            )
    return CallEdges(edges, reached, called_at, callees)


def read_declared_fields(
    workspace: Workspace, field_rows: list[dict[str, object]], rules: CallRules
) -> tuple[frozenset[str], dict[str, Mapping[str, Any] | None]]:
    """The static fields, and the type each field or property is written to hold."""
    static_fields = frozenset(
        bare_descriptor(str(row["symbol"])) for row in field_rows if row["static"]
    )
    declared_fields: dict[str, Mapping[str, Any] | None] = {}
    method_rows = workspace.query("method_fields") if rules.written_types else []
    for row in [*field_rows, *method_rows] if rules.written_types else ():
        written = row.get("returns")
        written = json.loads(str(written)) if isinstance(written, str) else written
        written = written if isinstance(written, dict) else None
        bare = bare_descriptor(str(row["symbol"]))
        if bare in declared_fields and declared_fields[bare] != written:
            written = None
        declared_fields[bare] = written
    return static_fields, declared_fields
