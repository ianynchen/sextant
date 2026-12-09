"""Builds the value index of one resolve."""

import json
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any
from weakref import WeakKeyDictionary

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.beans import injected_parameters, recipe_calls
from sextant.application.resolve.dispatch import DYNAMIC, dispatch_of
from sextant.application.resolve.effective_calls import effective_call_sites, settled_owners
from sextant.application.resolve.settings_fields import CONFIG_MODEL_FORM, settings_keys
from sextant.application.resolve.value_index import (
    _GUARDS,
    _INIT,
    EXPRESSION,
    Answer,
    ParameterValues,
    ValueIndex,
)
from sextant.application.resolve.value_walk.guards import _covers, _guards
from sextant.application.resolve.value_walk.index_tables import (
    _captures,
    _changed_lists,
    _class_receivers,
    _descriptor_tables,
    _hands_on,
    _named_functions,
    _record_hand_offs,
    _record_store,
    _Shapes,
    _stated_hands,
    bind_by_name,
)
from sextant.application.resolve.value_walk.paths import _unresolved
from sextant.application.resolve.value_walk.rows import defining_body
from sextant.application.resolve.value_walk.terms import (
    _ENVIRONMENT_READ,
    _INHERITED_FORMS,
    _RETURNS_NEW,
    CLASS_BODY,
    KEY_READ,
    NOT_READABLE,
)
from sextant.application.resolve.written_types import (
    _class_parameters,
    _generic_bases,
    implementations,
    written_parameter_types,
)
from sextant.domain.symbols import bare_descriptor, method_name, owner_of, with_descriptor

# The index, built once per RESOLVE instead of once per catalog that asks for it.
#
# **This is a correctness enabler as much as a saving.** `fluent.run` built its own index
# only where the catalog declared a `channel_via`/`url_via`, because building it per
# catalog was measured as real: removing that gate cost **+1.3s on `mall-admin`** (6.22s
# -> 7.50s end to end, resolve 4.65s -> 6.05s). But the gate also kept the walk away from
# catalogs that need it for an ASSEMBLED address, which is not a hop and declares no key.
# Sharing one index makes the gate unnecessary rather than merely cheaper: `mall-admin`
# built the same index FIVE times before this.
#
# **A WeakKeyDictionary, not `id(workspace)`** — and the difference is a defect this
# cache shipped with for one gate run. Keyed on `id()`, the argument for safety was "the
# pipeline clears it before anything can ask", which is true of a pipeline run and FALSE
# of every test that calls an engine directly: a workspace was freed, a new one landed at
# the same address, and the previous test's index answered for it. Two tests in other
# files failed while passing in isolation, which is how it was found.
#
# A weak key cannot do that. The entry disappears with the workspace it belongs to, so a
# new object at the same address is simply a different key, and no clearing discipline has
# to be remembered by anybody.
_INDEX_BY_WORKSPACE: "WeakKeyDictionary[Workspace, ValueIndex]" = WeakKeyDictionary()


def reset_value_index() -> None:
    """Drops every cached index, so a resolve never answers from facts a previous one
    loaded.

    The weak keys above make this unnecessary for CORRECTNESS across objects — an entry
    dies with its workspace — but a single workspace REUSED for two resolves, with facts
    reloaded in between, is the same object and would keep the first resolve's index.
    `pipeline.resolve` calls this before `load_facts` for that case.
    """
    _INDEX_BY_WORKSPACE.clear()


def cached_value_index(
    workspace: Workspace,
    not_hand_offs: Sequence[str] = (),
    hand_off_effects: Sequence[Mapping[str, Any]] = (),
    bean_models: Mapping[str, Mapping[str, Any]] | None = None,
    value_annotations: Sequence[str] = (),
    returns_arguments: Sequence[Mapping[str, Any]] = (),
) -> "ValueIndex":
    """`value_index`, built at most once per workspace per resolve.

    Every engine that resolves values should ask for this rather than `value_index`
    directly: the fold is the same, and three engines times N catalogs each paid for it
    separately before.
    """
    index = _INDEX_BY_WORKSPACE.get(workspace)
    if index is None:
        index = value_index(
            workspace,
            not_hand_offs,
            hand_off_effects,
            bean_models,
            value_annotations,
            returns_arguments=returns_arguments,
        )
        _INDEX_BY_WORKSPACE[workspace] = index
    return index


def value_index(
    workspace: Workspace,
    not_hand_offs: Sequence[str] = (),
    hand_off_effects: Sequence[Mapping[str, Any]] = (),
    bean_models: Mapping[str, Mapping[str, Any]] | None = None,
    value_annotations: Sequence[str] = (),
    returns_arguments: Sequence[Mapping[str, Any]] = (),
) -> ValueIndex:
    """The index for one resolve. Built by `resolve_site` when it is not handed one.

    `not_hand_offs` is the catalogs' `not_hand_offs` (every catalog carries the same tuple):
    the owners whose calls take a value without handing it off. Empty, every call that takes
    a value is a hand-off. `hand_off_effects` is the catalogs' `hand_off_effects` (spec
    2026-11-02 rule 7): the hand-offs whose effect a catalog states (`ValueIndex.stated`).
    `bean_models` and `value_annotations` are the catalogs' (`Catalog.bean_models`,
    `Catalog.value_annotations`, the same on every catalog): what each container-filled
    parameter receives (`ValueIndex.injected`). None, no parameter is container-filled.
    `returns_arguments` is the catalogs' (`Catalog.returns_arguments`): the library calls
    that hand back one of their arguments (`ValueIndex.stated_returns`)."""
    sites: dict[tuple[str, int], Mapping[str, Any]] = {}
    receivers: dict[tuple[str, int], list[int]] = {}
    # The PROJECTION, not the raw fact stream — the rows every engine reads (spec
    # 2026-09-19 §3), and the same rows `call_edges` derived every `bound_to_parameter`
    # edge's callee from. Reading the raw list beside a projected callee answered the
    # bridge's receiver for the sibling's parameter 0; the module docstring has the
    # measurement and the invariant.
    shapes = _Shapes(not_hand_offs=frozenset(not_hand_offs))
    parameter_receivers: dict[tuple[str, int], list[int]] = {}
    calls = effective_call_sites(workspace)
    for row in calls:
        method, ordinal = str(row["caller"]), int(str(row["ordinal"]))
        sites[(method, ordinal)] = row
        if row["receiver"] is not None:
            receivers.setdefault((method, int(str(row["receiver"]))), []).append(ordinal)
        if row.get("receiver_parameter") is not None:
            parameter_receivers.setdefault(
                (method, int(str(row["receiver_parameter"]))), []
            ).append(ordinal)
        _record_hand_offs(row, method, ordinal, shapes)

    producers: dict[tuple[str, int], list[int]] = {}
    returns: dict[tuple[str, int], list[tuple[int, str]]] = {}
    callers: dict[tuple[str, int], list[tuple[str, int, int]]] = {}
    writers: dict[str, list[tuple[str, int]]] = {}
    dispatch = workspace.once(dispatch_of)
    # A module whose calls may name their arguments binds them by name (R2), from the edges
    # and the callees' parameter names below, never slot for slot.
    by_name = dispatch.lookup == "c3"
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
        elif kind == "bound_to_parameter" and not by_name:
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
    if by_name:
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
        if by_name:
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
        if row.get(_GUARDS) is not None:
            entry = {**entry, _GUARDS: str(row[_GUARDS])}
        method = str(row["method"])
        returned_values[method] = returned_values.get(method, ()) + (
            (int(str(row["ordinal"])), entry),
        )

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
            if by_name
            and site.get("invoke_kind") == DYNAMIC
            and site.get("implementation")
            and site.get("result") is not None
        ),
    ]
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
                first = len(parameters.get(body, ())) if by_name else 0
                for position in range(min(count, len(bound))):
                    held = callers.setdefault((body, first + position), [])
                    # One function both handed to a call and returned is one capture.
                    if (method, maker, receiver + position) not in held:
                        held.append((method, maker, receiver + position))
                    shapes.captured_as[(method, maker, receiver + position)] = (
                        body,
                        first + position,
                    )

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
        _record_store(row, stored, stored_parameters)
        if (
            row.get("from_parameter") is not None
            and row.get("written_by") is not None
            and row["field"] is not None
        ):
            under = row.get(_GUARDS)
            parameter_tests.setdefault(
                (str(row["field"]), str(row["written_by"]), int(str(row["from_parameter"]))), set()
            ).add(None if under is None else str(under))
        writer = row.get("written_by")
        if (
            writer is not None
            and row["field"] is not None
            and method_name(bare_descriptor(str(writer))) == _INIT
        ):
            key = (bare_descriptor(str(row["field"])), owner_of(bare_descriptor(str(writer))))
            if row.get(_GUARDS) is None:
                init_writes.add(key)
            else:
                init_tests.setdefault(key, []).append(
                    tuple((str(g["test"]), bool(g["holds"])) for g in _guards(str(row[_GUARDS])))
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
            by_name
            and CLASS_BODY in str(row.get("written_by"))
            and bare_descriptor(str(row["field"])) in instance_fields
        ):
            continue
        entry = json.loads(str(written)) if isinstance(written, str) else written
        if not isinstance(entry, dict):
            continue
        if row.get(_GUARDS) is not None:
            entry = {**entry, _GUARDS: str(row[_GUARDS])}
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

    yielded_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]] = {}
    for row in workspace.query("method_yields"):
        text = row["value"]
        entry = None if text is None else json.loads(str(text))
        if isinstance(entry, dict):
            method = str(row["method"])
            yielded_values[method] = yielded_values.get(method, ()) + (
                (int(str(row["ordinal"])), entry),
            )

    edges = [row for row in workspace.query("call_edges") if row["callee"] is not None]
    class_receivers = (
        _class_receivers(sites, dispatch, writers, constants, produced) if by_name else frozenset()
    )
    if by_name:
        bind_by_name(callers, edges, sites, call_parameters, instance_methods, class_receivers)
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
    static_fields = frozenset(
        bare_descriptor(str(row["symbol"])) for row in field_rows if row["static"]
    )
    declared_fields: dict[str, Mapping[str, Any] | None] = {}
    method_rows = workspace.query("method_fields") if by_name else []
    for row in [*field_rows, *method_rows] if by_name else ():
        written = row.get("returns")
        written = json.loads(str(written)) if isinstance(written, str) else written
        written = written if isinstance(written, dict) else None
        bare = bare_descriptor(str(row["symbol"]))
        if bare in declared_fields and declared_fields[bare] != written:
            written = None
        declared_fields[bare] = written
    unscanned = frozenset(
        (str(row.get("owner")), str(row["name"]))
        for key, row in sites.items()
        if key not in reached and row.get("owner") is not None
    )
    # The module's config model, as `config.with_config_model` hands it over (plan 3 Task 5).
    model = next((entry for entry in returns_arguments if entry["form"] == CONFIG_MODEL_FORM), None)
    # A constructor that writes a name in both arms of one test writes it on every object.
    init_writes.update(key for key, tests in init_tests.items() if _covers(tests))
    return ValueIndex(
        sites=sites,
        receivers={key: tuple(value) for key, value in receivers.items()},
        producers={key: tuple(value) for key, value in producers.items()},
        returns={key: tuple(value) for key, value in returns.items()},
        callers={key: tuple(value) for key, value in callers.items()},
        parameters=parameters,
        constants={key: tuple(value) for key, value in constants.items()},
        produced={key: tuple(value) for key, value in produced.items()},
        writers={key: tuple(value) for key, value in writers.items()},
        writers_under={
            key: str(next(iter(tests)))
            for key, tests in parameter_tests.items()
            if len(tests) == 1 and None not in tests
        },
        returned_values=returned_values,
        reached=reached,
        static_fields=static_fields,
        unscanned=unscanned,
        called_at={key: tuple(value) for key, value in called_at.items()},
        superclasses={
            bare_descriptor(str(row["symbol"])): bare_descriptor(str(row["superclass"]))
            for row in workspace.query("superclasses")
        },
        handed={key: tuple(value) for key, value in shapes.handed.items()},
        handed_parameters={key: tuple(value) for key, value in shapes.handed_parameters.items()},
        parameter_receivers={key: tuple(value) for key, value in parameter_receivers.items()},
        callees={key: tuple(value) for key, value in callees.items()},
        never_return=frozenset(bare_descriptor(method) for method, _ in sites) - returning,
        stored=frozenset(stored),
        stored_parameters=frozenset(stored_parameters),
        init_writes=frozenset(init_writes),
        nested={key: tuple(value) for key, value in shapes.nested.items()},
        nested_parameters={key: tuple(value) for key, value in shapes.nested_parameters.items()},
        value_types=shapes.value_types,
        parameter_types=parameter_types,
        unread_receivers={key: tuple(value) for key, value in shapes.unread_receivers.items()},
        captured_as=shapes.captured_as,
        hands_on=_hands_on(sites, returned_values),
        changed_lists=(
            _changed_lists(
                sites, constants, callees, call_parameters, class_receivers, instance_methods
            )
            if by_name
            else frozenset()
        ),
        replaceable=frozenset(replaceable),
        lambda_types=frozenset(shapes.lambda_types),
        not_hand_offs=shapes.not_hand_offs,
        stated=frozenset(
            (str(e["owner"]), str(e["method"]), str(e["descriptor"]), int(e["arg"]))
            for e in hand_off_effects
        ),
        stated_hands=_stated_hands(workspace, hand_off_effects, shapes.lambda_types),
        injected=(
            {}
            if bean_models is None
            else injected_parameters(workspace, bean_models, value_annotations)
        ),
        dispatch=dispatch,
        bound_owners={
            (str(calls[position]["caller"]), int(str(calls[position]["ordinal"]))): owner
            for position, owner in settled_owners(workspace).items()
        },
        heirs=lru_cache(maxsize=None)(dispatch.heirs),
        by_name=by_name,
        call_parameters=call_parameters,
        instance_methods=frozenset(instance_methods),
        coroutines=frozenset(coroutines),
        class_receivers=class_receivers,
        stated_returns={
            (str(entry["owner"]), str(entry["method"])): (str(entry["form"]), int(entry["arg"]))
            for entry in returns_arguments
            if entry["form"] not in (_ENVIRONMENT_READ, KEY_READ, CONFIG_MODEL_FORM)
        },
        stated_names=frozenset(
            str(entry["method"]) for entry in returns_arguments if entry["form"] in _INHERITED_FORMS
        ),
        stated_new={
            (str(entry["owner"]), str(entry["method"])): str(entry["new"])
            for entry in returns_arguments
            if entry["form"] == _RETURNS_NEW
        },
        stated_unwritten={
            (str(entry["owner"]), str(entry["method"])): str(entry["unwritten"])
            for entry in returns_arguments
            if entry.get("unwritten") is not None
        },
        stated_elements={
            (str(entry["owner"]), str(entry["method"])): int(entry["element"])
            for entry in returns_arguments
            if entry.get("element") is not None
        },
        environment_reads={
            (str(entry["owner"]), str(entry["method"])): (entry["arg"], entry.get("default"))
            for entry in returns_arguments
            if entry["form"] == _ENVIRONMENT_READ
        },
        key_reads=frozenset(
            str(entry["owner"]) for entry in returns_arguments if entry["form"] == KEY_READ
        ),
        placeholders=None if model is None else dict(model["placeholders"]),
        settings_fields=(
            {}
            if model is None or not by_name
            else {
                field: (
                    _unresolved(NOT_READABLE)
                    if expression is None
                    else Answer(kind=EXPRESSION, value=expression)
                )
                for field, found in settings_keys(workspace, model, dispatch).items()
                for expression in (found.expression(model["placeholders"]),)
            }
        ),
        declared_returns={key: value for key, value in declared_returns.items() if value},
        declared_fields={key: value for key, value in declared_fields.items() if value},
        class_parameters=_class_parameters(workspace) if by_name else {},
        declared_parameters=declared_parameters,
        generic_bases=_generic_bases(workspace) if by_name else {},
        parameter_values={
            key: ParameterValues(defining_body(key[0], call_parameters.keys()), *values)
            for key, values in evaluated.items()
        },
        yielded_values=yielded_values,
        named_functions=_named_functions(dispatch) if by_name else {},
        recipes=recipe_calls(bean_models),
        **(_descriptor_tables(workspace) if by_name else {}),
    )
