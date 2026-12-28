"""Reads each fact query the value index is built from into its tables, and folds the
projected rows into the tables derived from them."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import call_slots
from sextant.application.resolve.base.call_rules import CallRules
from sextant.application.resolve.base.declared_types import implementations, written_parameter_types
from sextant.application.resolve.base.dispatch import DYNAMIC, Dispatch
from sextant.application.resolve.base.effective_calls import effective_call_sites, settled_owners
from sextant.application.resolve.base.index_records import (
    CallEdges,
    CallSites,
    Declarations,
    FieldWrites,
    MethodReturns,
    ValueEdges,
)
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import GUARDS, INIT, Code
from sextant.application.resolve.values.guards import covers, guards_of
from sextant.application.resolve.values.rows import named_type
from sextant.application.resolve.values.terms import CLASS_BODY, POST_INIT
from sextant.domain.json_texts import decoded
from sextant.domain.symbols import bare_descriptor, method_name, owner_of, with_descriptor


def read_call_sites(resolve: Resolve) -> CallSites:
    """Each call site by `(method, ordinal)`, the calls made on each value and parameter, and the
    owner the binding gave each. Its `class_receivers` are still empty: they are read through
    the writes of the fields (`class_receivers_of`)."""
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
        setter_calls={},
    )
    return edges, callers


def read_declarations(
    workspace: Workspace, field_rows: Sequence[Mapping[str, object]], rules: CallRules
) -> Declarations:
    """Each body's parameters, their written types and defaults, and its written return; and
    what `field_rows`, the `fields`, state."""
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
        parameters=parameters,
        parameter_types=parameter_types,
        call_parameters=call_parameters,
        instance_methods=frozenset(instance_methods),
        coroutines=frozenset(coroutines),
        declared_parameters=declared_parameters,
        evaluated=evaluated,
        declared_returns={key: value for key, value in declared_returns.items() if value},
        declared_fields=_declared_fields(workspace, field_rows, rules),
        static_fields=frozenset(
            bare_descriptor(str(row["symbol"])) for row in field_rows if row["static"]
        ),
    )


def _declared_fields(
    workspace: Workspace, field_rows: Sequence[Mapping[str, object]], rules: CallRules
) -> dict[str, Mapping[str, Any]]:
    """The type each field or property is written to hold."""
    declared_fields: dict[str, Mapping[str, Any] | None] = {}
    if not rules.written_types:
        return {}
    rows = [*field_rows, *workspace.query("method_fields")]
    types = decoded(text for row in rows if isinstance(text := row.get("returns"), str))
    for row in rows:
        written = row.get("returns")
        written = types[written] if isinstance(written, str) else written
        written = written if isinstance(written, dict) else None
        bare = bare_descriptor(str(row["symbol"]))
        if bare in declared_fields and declared_fields[bare] != written:
            written = None
        declared_fields[bare] = written
    return {key: value for key, value in declared_fields.items() if value}


def read_method_returns(workspace: Workspace) -> MethodReturns:
    """The values each method returns, by ordinal, and the methods that return at all."""
    returned_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]] = {}
    returning: set[str] = set()
    rows = workspace.query("method_returns")
    entries = decoded(str(row["value"]) for row in rows if row["value"] is not None)
    for row in rows:
        returning.add(bare_descriptor(str(row["method"])))
        # DuckDB hands an explicit JSON null back as the four-character text `null`, not
        # as SQL NULL — the projection's own comment says so — so a void return is read
        # here rather than assumed away.
        text = row["value"]
        entry = None if text is None else entries[str(text)]
        if not isinstance(entry, dict):
            continue
        if row.get(GUARDS) is not None:
            entry = {**entry, GUARDS: str(row[GUARDS])}
        method = str(row["method"])
        returned_values[method] = returned_values.get(method, ()) + (
            (int(str(row["ordinal"])), entry),
        )
    return MethodReturns(values=returned_values, returning=frozenset(returning))


def read_field_writes(
    workspace: Workspace, field_rows: Sequence[Mapping[str, object]], rules: CallRules
) -> FieldWrites:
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
    instance_fields = frozenset(
        bare_descriptor(str(row["symbol"])) for row in field_rows if not row["static"]
    )
    replaceable: set[str] = set()
    defaults: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    init_writes: set[tuple[str, str | None]] = set()
    init_tests: dict[tuple[str, str | None], list[tuple[tuple[str, bool], ...]]] = {}
    parameter_tests: dict[tuple[str, str, int], set[str | None]] = {}
    rows = workspace.query("field_writes")
    entries = decoded(text for row in rows if isinstance(text := row.get("value"), str))
    for row in rows:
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
            and method_name(bare_descriptor(str(writer))) in (INIT, POST_INIT)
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
        # publish a per-call value as a fact. The settings rung reads it, as the
        # configuration default it is (`settings_fields`), and so does the read of an object
        # whose construction gives the field no value (`GivenFields`). A JVM class initializer
        # writes static fields alone, so this never applies there.
        entry = entries[written] if isinstance(written, str) else written
        if not isinstance(entry, dict):
            continue
        if (
            rules.attributes_by_name
            and CLASS_BODY in str(row.get("written_by"))
            and owner_of(bare_descriptor(str(row["written_by"])))
            == owner_of(bare_descriptor(str(row["field"])))
            and bare_descriptor(str(row["field"])) in instance_fields
        ):
            defaults.setdefault(str(row["field"]), []).append((str(row["written_by"]), entry))
            continue
        if row.get(GUARDS) is not None:
            entry = {**entry, GUARDS: str(row[GUARDS])}
        # **A `source` makes the entry a value of the WRITER's frame**, which is the one
        # thing that separates the two maps: a constant is a value anywhere, a call's result
        # is a value id that only the method that produced it can resolve. A write naming no
        # method cannot be resolved there, so it stays with the constants and reads as the
        # unreadable entry it is. A `field` entry names its field, so it stays with the constants
        # though it has a `source`: every constant is read in its writer's frame.
        in_frame = entry.get("source") is not None and entry.get("kind") != "field"
        if in_frame and row.get("written_by") is not None:
            produced.setdefault(str(row["field"]), []).append((str(row["written_by"]), entry))
        else:
            writer = row.get("written_by")
            constants.setdefault(str(row["field"]), []).append(
                (None if writer is None else str(writer), entry)
            )
    # A constructor that writes a name in both arms of one test writes it on every object.
    init_writes.update(key for key, tests in init_tests.items() if covers(tests))
    return FieldWrites(
        constants=_final(constants),
        produced=_final(produced),
        defaults=_final(defaults),
        instance_fields=instance_fields if rules.attributes_by_name else frozenset(),
        stored=frozenset(stored),
        stored_parameters=frozenset(stored_parameters),
        replaceable=frozenset(replaceable),
        init_writes=frozenset(init_writes),
        writers_under={
            key: str(next(iter(tests)))
            for key, tests in parameter_tests.items()
            if len(tests) == 1 and None not in tests
        },
    )


def writing_methods(code: Code) -> set[str]:
    """The methods that write a field, whose calls `CallEdges.called_at` holds."""
    return (
        {method for entries in code.edges.writers.values() for method, _ in entries}
        | {
            str(writer)
            for entries in code.writes.constants.values()
            for writer, _ in entries
            if writer
        }
        | {writer for entries in code.writes.produced.values() for writer, _ in entries}
    )


def read_call_edges(
    code: Code, callers: dict[tuple[str, int], list[tuple[str, int, int]]]
) -> CallEdges:
    """The call edges that name a callee, the callees of each call site, and the calls of each
    writing method. The callers of each parameter are `callers`, those that need no call edge
    (`read_value_edges`), and after them, where arguments are bound by name, those each edge
    binds (R2): these are added to the `callers` handed in."""
    rows = [row for row in code.workspace.query("call_edges") if row["callee"] is not None]
    called_at = {setter: list(sites) for setter, sites in code.edges.setter_calls.items()}
    for setter, sites in called_at.items():
        callers.setdefault((setter, 0), []).extend((*site, 0) for site in sites)
    return call_edges_with(code, rows, callers, {}, called_at)


def call_edges_with(
    code: Code,
    rows: Sequence[Mapping[str, Any]],
    callers: dict[tuple[str, int], list[tuple[str, int, int]]],
    callees: dict[tuple[str, int], list[str]],
    called_at: dict[str, list[tuple[str, int]]],
) -> CallEdges:
    """The call edges `callers`, `callees` and `called_at` hold, with the edges `rows` added,
    in their order: each a callee of its site, a call of its callee where that writes a field,
    and, where arguments are bound by name, the callers of the callee's parameters it binds
    (R2). Where they are bound slot for slot, `read_value_edges` gives every caller, and a round
    of the receiver binding adds no edge, because every virtual call there names its owner. The
    one rule for an edge, for the edges of the facts (`read_call_edges`) and for those a round
    of the receiver binding draws."""
    if code.rules.arguments_by_name:
        bind_by_name(callers, rows, code)
    writing = writing_methods(code)
    for row in rows:
        site = (str(row["caller"]), int(str(row["ordinal"])))
        callees.setdefault(site, []).append(str(row["callee"]))
        if str(row["callee"]) in writing:
            called_at.setdefault(str(row["callee"]), []).append(site)
    return CallEdges(
        callers=_final(callers),
        callees=_final(callees),
        called_at=_final(called_at),
        reached=frozenset(callees),
    )


def class_receivers_of(
    sites: Mapping[tuple[str, int], Mapping[str, Any]],
    dispatch: Dispatch,
    writers: Mapping[str, Any],
    constants: Mapping[str, Sequence[tuple[str | None, Mapping[str, Any]]]],
    produced: Mapping[str, Any],
    rules: CallRules,
) -> frozenset[tuple[str, int]]:
    """The calls made through a CLASS rather than an instance: a `static` call naming an
    owner (to an instance method only where the class is the owner — a module function is
    `static` itself), and a `virtual` one whose receiver is a name that is a class on every
    write (`named_type`): an import used as a value, or one bound to classes on branches.
    None where the module's calls are not made through a class (`classes_receive_calls`)."""
    if not rules.classes_receive_calls:
        return frozenset()

    def names_classes(field: str) -> bool:
        if writers.get(field) or produced.get(field):
            return False
        written = constants.get(field, ())
        if not written:
            return named_type(field, dispatch) is not None
        return all(
            entry.get("kind") == "field"
            and entry.get("symbol") is not None
            and named_type(str(entry["symbol"]), dispatch) is not None
            for _, entry in written
        )

    return frozenset(
        key
        for key, site in sites.items()
        if (site.get("invoke_kind") == "static" and site.get("owner") is not None)
        or (
            site.get("invoke_kind") == "virtual"
            and site.get("receiver_field") is not None
            and names_classes(str(site["receiver_field"]))
        )
    )


def bind_by_name(
    callers: dict[tuple[str, int], list[tuple[str, int, int]]],
    edges: Sequence[Mapping[str, Any]],
    code: Code,
) -> None:
    """`bound_to_parameter` where arguments are bound by name (R2): each edge's callee's
    parameters, each with the argument slot `parameter_slots` says fills it, or `UNFILLED`
    — a caller whose call fills that parameter with nothing the walk can name, which it
    answers `not_readable` on that path rather than with a neighbour's value. A callee whose
    parameter names are not known binds none. One entry per (call, callee), in the edges'
    order, as `value_edges` orders `bound_to_parameter`; a `dynamic` site binds none there."""
    seen: set[tuple[str, int, str]] = set()
    for row in edges:
        if str(row["invoke_kind"]) == "dynamic":
            continue
        caller, ordinal, callee = str(row["caller"]), int(str(row["ordinal"])), str(row["callee"])
        if (caller, ordinal, callee) in seen:
            continue
        seen.add((caller, ordinal, callee))
        declared = code.declared.call_parameters.get(callee)
        site = code.calls.sites.get((caller, ordinal))
        if declared is None or site is None:
            continue
        slots = call_slots(
            site.get("arguments") or [],
            declared,
            (caller, ordinal) in code.calls.class_receivers
            and callee in code.declared.instance_methods,
        )
        for position, slot in enumerate(slots):
            callers.setdefault((callee, position), []).append((caller, ordinal, slot))


def record_store(
    row: Mapping[str, Any], stored: set[tuple[str, int]], stored_parameters: set[tuple[str, int]]
) -> None:
    """One `field_writes` row into `FieldWrites.stored` / `.stored_parameters`: the writer and
    the value id or parameter it stored. A row naming no writer stores nothing anyone can
    place."""
    writer = row.get("written_by")
    if writer is None:
        return
    if row.get("from_parameter") is not None:
        stored_parameters.add((str(writer), int(str(row["from_parameter"]))))
    written = row.get("value")
    entry = json.loads(str(written)) if isinstance(written, str) else written
    if isinstance(entry, dict) and entry.get("source") is not None:
        stored.add((str(writer), int(str(entry["source"]))))


def _captures(arguments: Any) -> list[Mapping[str, Any]]:
    """Every `lambda` entry in one site's arguments that captured something.

    The argument grammar NESTS and recurs — an array's `elements`, a lambda handed inside a
    varargs array — so this is a walk over the whole structure rather than a scan of the top
    level, the way `scripts/probes/fact_additivity`'s own reader walks it.

    It reads the spelling where the capture list is a fact: an entry of kind `lambda`
    carrying `captures`. A compiler that lowers a closure to a CLASS instead emits an
    `instance` entry with no capture list at all, so there is nothing here to read — the
    register's `OI-150` carries that bound, which belongs to the extractor rather than to
    this fold.
    """
    found: list[Mapping[str, Any]] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if (
                value.get("kind") == "lambda"
                and isinstance(value.get("symbol"), str)
                and value.get("captures") is not None
            ):
                found.append(value)
            for inner in value.values():
                walk(inner)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)

    walk(arguments)
    return found


def bind_captures(
    sites: Mapping[tuple[str, int], Mapping[str, Any]],
    returned_values: Mapping[str, tuple[tuple[int, Mapping[str, Any]], ...]],
    producers: Mapping[tuple[str, int], Sequence[int]],
    parameters: Mapping[str, tuple[str | None, ...]],
    callers: dict[tuple[str, int], list[tuple[str, int, int]]],
    rules: CallRules,
) -> dict[tuple[str, int, int], tuple[str, int]]:
    """Binds each parameter of a lambda body that holds a captured value to the call that
    captured it (`callers`), and gives where each was captured (`ValueEdges.captured_as`)."""
    # **The seventh edge: a lambda's CAPTURE** (`OI-150`). A lambda body is a synthetic
    # method whose leading parameters are the values the enclosing method closed over, and
    # nothing in `value_edges` binds them — `callers` held no entry for any lambda body's
    # parameters, so the walk answered `external` for every captured value. Measured on a
    # module shaped like `ruoyi`'s own declaration: the prefix (an argument) resolved to both
    # its values and the pattern (captured) to nothing, so two controllers differing only by
    # prefix collapsed onto one published path.
    #
    # The facts carry the whole edge already, which is why this is a fold and not a schema
    # change: a `lambda` entry of the argument grammar names its body and how many values it
    # captured, and the value it came from was PRODUCED by the capture site, whose arguments
    # are those values in order. **The captures are the site's LAST `captures` arguments**
    # (`OI-266`): an instance body's capture site hands `this` first, and `this` becomes the
    # body's receiver rather than its parameter 0 — D00's `captures` is the site's argument
    # count minus one for exactly that body. So body parameter *i* is argument
    # *i + (arguments - captures)*: *i* for a static body, *i + 1* for an instance one. Taking
    # *i* for both bound every value an instance lambda closed over to its neighbour's
    # parameter; vertx-examples' `sqlclient` published `POST /products` as answered by
    # `handleGetProduct`, at `resolved`.
    #
    # Parameters at or past the capture count are NOT bound here and must not be: those are
    # the lambda's own arguments, handed in by whoever invokes it, and `external` is the true
    # answer for them. A bound method reference (`captures` 0) binds none: its one argument
    # is the receiver.
    # A function made and returned (`def w(...): ...; return w`) is captured where it is made,
    # as one handed to a call is.
    # A Python function only called where it is made (`def w(...): ...; w(x)`) is in neither:
    # the site that makes it names it (`implementation`, as a JVM lambda's does), and it
    # captured every argument of that site.
    made_in = [
        *((method, site["arguments"]) for (method, _), site in sites.items()),
        *((method, [entry for _, entry in entries]) for method, entries in returned_values.items()),
        *(
            (
                method,
                [
                    {
                        "kind": "lambda",
                        "symbol": site["implementation"],
                        "captures": len(site.get("arguments") or []),
                        "source": site["result"],
                    }
                ],
            )
            for (method, _), site in sites.items()
            if rules.captures_follow_parameters
            and site.get("invoke_kind") == DYNAMIC
            and site.get("implementation")
            and site.get("result") is not None
        ),
    ]
    captured_as: dict[tuple[str, int, int], tuple[str, int]] = {}
    for method, arguments in made_in:
        for captured in _captures(arguments):
            # The entry names its body BARE, and every index here is keyed on full symbols.
            # The body is declared in the same class as the method that captured it, so its
            # coordinates are that method's — exact, where a bare-to-full map would be
            # ambiguous the moment two modules declare the same descriptor.
            body = with_descriptor(method, str(captured["symbol"]))
            count = int(str(captured["captures"]))
            source = captured.get("source")
            if count <= 0 or source is None:
                continue
            for maker in producers.get((method, int(str(source))), ()):
                bound = (sites.get((method, maker)) or {}).get("arguments") or []
                receiver = max(len(bound) - count, 0)
                # A body called by its written signature (Python) holds what it captured
                # AFTER its written parameters, which keep their places (D00 §5 `captures`).
                first = len(parameters.get(body, ())) if rules.captures_follow_parameters else 0
                for position in range(min(count, len(bound))):
                    held = callers.setdefault((body, first + position), [])
                    # One function both handed to a call and returned is one capture.
                    if (method, maker, receiver + position) not in held:
                        held.append((method, maker, receiver + position))
                    captured_as[(method, maker, receiver + position)] = (body, first + position)
    return captured_as
