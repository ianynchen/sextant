"""Folds projected fact rows into the derived tables of the value index."""

import json
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import UNFILLED, UNPACKED_SEQUENCE, call_slots
from sextant.application.resolve.base.call_rules import CallRules
from sextant.application.resolve.base.dispatch import DYNAMIC, Dispatch, dispatch_of
from sextant.application.resolve.base.value_index import INIT
from sextant.application.resolve.base.written_types import GET, implementations
from sextant.application.resolve.values.rows import named_type, owner_and_name
from sextant.application.resolve.values.terms import (
    CALL,
    CALLABLES,
    PARAMETER,
    UNCHANGEABLE,
)
from sextant.domain.symbols import (
    bare_descriptor,
    descriptor_slots,
    method_descriptor,
    method_name,
    owner_of,
    returned_slot,
    returned_type,
    slot_of_type,
    with_descriptor,
)


def descriptor_tables(workspace: Workspace) -> dict[str, Any]:
    """`ValueIndex.descriptors`, `module_types`, `function_returns` (task 9c re-review N1) and
    `header_methods`,
    from the module's method facts and the library classes whose header read their body."""
    gets: dict[str, Mapping[str, Any] | None] = {}
    conflicting: set[str] = set()
    callables: set[str] = set()
    returns: dict[tuple[str, str], Mapping[str, Any] | None] = {}

    def method(owner: str, name: str, written: Any, parameters: list[Any]) -> None:
        written = json.loads(written) if isinstance(written, str) else written
        # Written more than once with different returns (overloads): which one runs is not
        # read here, so none is taken.
        stated = written if isinstance(written, dict) else None
        returns[(owner, name)] = (
            None if (owner, name) in returns and returns[(owner, name)] != stated else stated
        )
        if name == GET:
            # Declared more than once with different returns (overloads that differ by
            # access, review R2-1): which one a read runs is not read here, so none is taken.
            # An implementation written with no return beside its overloads says nothing.
            given = written if isinstance(written, dict) else None
            if owner not in gets:
                gets[owner] = given
            elif given is not None and gets[owner] is not None and gets[owner] != given:
                conflicting.add(owner)
            elif gets[owner] is None:
                gets[owner] = given
        if name == INIT and any(
            isinstance(one, dict) and one.get("symbol") in CALLABLES for one in parameters
        ):
            callables.add(owner)

    for row in workspace.query("method_declarations"):
        bare = bare_descriptor(str(row["symbol"]))
        owner = owner_of(bare)
        signature = row["signature"]
        signature = json.loads(signature) if isinstance(signature, str) else signature or {}
        if owner is None or not isinstance(signature, dict):
            continue
        method(
            owner,
            method_name(bare),
            signature.get("returns"),
            [one.get("type") for one in signature.get("parameters") or []],
        )
    for row in implementations(workspace.query("constructor_declarations")):
        bare = bare_descriptor(str(row["symbol"]))
        owner = owner_of(bare)
        signature = row["signature"]
        signature = json.loads(signature) if isinstance(signature, str) else signature or {}
        if owner is not None and isinstance(signature, dict):
            method(
                owner,
                INIT,
                None,
                [one.get("type") for one in signature.get("parameters") or []],
            )
    header_methods: set[tuple[str, str]] = set()
    header_bodies: set[str] = set()
    overloads: dict[tuple[str, str], list[tuple[tuple[Any, ...], Mapping[str, Any] | None]]] = {}
    for row in workspace.query("type_header_bodies"):
        owner = bare_descriptor(str(row["symbol"]))
        raw = row["methods"]
        listed = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(listed, list):
            continue
        header_bodies.add(owner)
        for entry in listed:
            header_methods.add((owner, str(entry["name"])))
            given = entry.get("returns")
            overloads.setdefault((owner, str(entry["name"])), []).append(
                (
                    tuple(entry.get("parameters") or []),
                    given if isinstance(given, Mapping) else None,
                )
            )
            method(
                owner,
                str(entry["name"]),
                entry.get("returns"),
                [one.get("type") for one in entry.get("parameters") or []],
            )
    return {
        "descriptors": {
            owner: (None if owner in conflicting else written, owner in callables)
            for owner, written in gets.items()
        },
        "module_types": frozenset(
            bare_descriptor(str(row["symbol"])) for row in workspace.query("module_types")
        ),
        "function_returns": {key: written for key, written in returns.items() if written},
        "header_methods": frozenset(header_methods),
        "header_overloads": {key: tuple(found) for key, found in overloads.items()},
        "header_bodies": frozenset(header_bodies),
    }


def named_functions(dispatch: Dispatch) -> dict[tuple[str, str], tuple[str, ...]]:
    """`ValueIndex.named_functions`: every method the module declares a body for, by the name
    its `def` binds, sorted (NFR-1)."""
    found: dict[tuple[str, str], list[str]] = {}
    for method in sorted(dispatch.bodies):
        found.setdefault(owner_and_name(method), []).append(method)
    return {key: tuple(value) for key, value in found.items()}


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
    sites: Mapping[tuple[str, int], Mapping[str, Any]],
    parameters: Mapping[str, tuple[tuple[str | None, str | None], ...]],
    instance_methods: AbstractSet[str],
    class_receivers: AbstractSet[tuple[str, int]],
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
        declared = parameters.get(callee)
        site = sites.get((caller, ordinal))
        if declared is None or site is None:
            continue
        slots = call_slots(
            site.get("arguments") or [],
            declared,
            (caller, ordinal) in class_receivers and callee in instance_methods,
        )
        for position, slot in enumerate(slots):
            callers.setdefault((callee, position), []).append((caller, ordinal, slot))


def stated_hands(
    workspace: Workspace,
    hand_off_effects: Sequence[Mapping[str, Any]],
    lambda_types: AbstractSet[str],
) -> dict[tuple[str, str, str, int], tuple[tuple[str, int], ...] | None]:
    """`ValueIndex.stated_hands`: for each stated hand-off whose entry says the call hands the
    value on (`hands_to`), every body this module has of each named interface method, with
    the parameter the value lands on — found as the JVM would dispatch it, per in-module
    subtype of the interface (`Dispatch.resolve`). None where one cannot be listed: a subtype
    whose method resolves to no body read here, or a type a lambda in the module implements
    (whose body `dispatch` does not list, fix round 1 M5). Built only where an entry names a
    `hands_to`, so a source stating none reads no dispatch here (§8.7)."""
    found: dict[tuple[str, str, str, int], tuple[tuple[str, int], ...] | None] = {}
    named = [e for e in hand_off_effects if e.get("hands_to")]
    if not named:
        return found
    dispatch = workspace.once(dispatch_of)
    for effect in named:
        bodies: list[tuple[str, int]] = []
        listed = True
        for handed in effect["hands_to"]:
            owner, name, descriptor = (
                str(handed["owner"]),
                str(handed["method"]),
                str(handed["descriptor"]),
            )
            if owner in lambda_types:
                listed = False
            for subtype in dispatch.subtypes.get(bare_descriptor(owner), ()):
                declaring, _ = dispatch.resolve(subtype, name, descriptor)
                read = (
                    ()
                    if declaring is None
                    else dispatch.bodies.get(method_descriptor(declaring, name, descriptor), ())
                )
                if not read:
                    listed = False
                bodies.extend((body, int(handed["arg"])) for body in read)
        key = (str(effect["owner"]), str(effect["method"]), str(effect["descriptor"]))
        found[(*key, int(effect["arg"]))] = tuple(dict.fromkeys(bodies)) if listed else None
    return found


@dataclass
class Shapes:
    """What `record_hand_offs` gathers from the projected rows, one pass, for `ValueIndex`."""

    handed: dict[tuple[str, int], list[tuple[int, int]]] = dataclass_field(default_factory=dict)
    handed_parameters: dict[tuple[str, int], list[tuple[int, int]]] = dataclass_field(
        default_factory=dict
    )
    nested: dict[tuple[str, int], list[int]] = dataclass_field(default_factory=dict)
    nested_parameters: dict[tuple[str, int], list[int]] = dataclass_field(default_factory=dict)
    value_types: dict[tuple[str, int], str] = dataclass_field(default_factory=dict)
    unread_receivers: dict[tuple[str, str], list[int]] = dataclass_field(default_factory=dict)
    captured_as: dict[tuple[str, int, int], tuple[str, int]] = dataclass_field(default_factory=dict)
    lambda_types: set[str] = dataclass_field(default_factory=set)
    not_hand_offs: frozenset[str] = frozenset()


def record_hand_offs(row: Mapping[str, Any], method: str, ordinal: int, shapes: Shapes) -> None:
    """One projected site's contribution to the hand-off maps `ValueIndex` describes.

    A top-level argument naming a value (`source`) or a parameter is a hand-off to the
    callee's parameter at that slot. The parameter's type is read off THIS row's descriptor,
    which the projection keeps in step with its argument list (a bridge row carries the
    sibling's descriptor beside the sibling's slots), so slot *i* is descriptor parameter *i*.
    A slot the descriptor does not reach is kept as a hand-off: nothing says it cannot be
    changed. A `lambda` argument's `source` is the lambda object, not a value a reader asks
    about, and is left out.

    A value or parameter BELOW the top level — an element of an `array`, a candidate of a
    `merge` — is a `nested` hand-off: whatever the callee does with it cannot be followed per
    element."""
    descriptor = row.get("descriptor")
    if row.get("result") is not None and descriptor:
        shapes.value_types[(method, int(str(row["result"])))] = returned_slot(str(descriptor))
    owner = str(row.get("owner"))
    if row["name"] == "<init>" and row.get("receiver") is not None:
        shapes.value_types.setdefault((method, int(str(row["receiver"]))), slot_of_type(owner))
    if row.get("invoke_kind") == "dynamic" and row.get("implementation") and descriptor:
        implemented = returned_type(str(descriptor))
        if implemented is not None:
            shapes.lambda_types.add(implemented)
    if (
        row.get("invoke_kind") not in ("static", "dynamic")
        and row["name"] != "<init>"
        and row.get("receiver") is None
        and row.get("receiver_parameter") is None
        and row.get("receiver_field") is None
    ):
        shapes.unread_receivers.setdefault((method, slot_of_type(owner)), []).append(ordinal)
    # The user's ruling of 2026-11-02: a call to an owner the catalogs declare in
    # `not_hand_offs` (a compiler's null checks) takes the value without handing it off.
    if owner in shapes.not_hand_offs or owner + str(row["name"]) in shapes.not_hand_offs:
        return
    arguments = row["arguments"] or []
    slots: tuple[str, ...] | None = None
    for slot, argument in enumerate(arguments):
        for inner in _nested_entries(argument):
            if inner.get("source") is not None and inner.get("kind") != "lambda":
                shapes.nested.setdefault((method, int(str(inner["source"]))), []).append(ordinal)
            elif inner.get("kind") == PARAMETER and inner.get("value") is not None:
                shapes.nested_parameters.setdefault((method, int(str(inner["value"]))), []).append(
                    ordinal
                )
        if argument.get("kind") == "lambda":
            continue
        source = argument.get("source")
        parameter = argument.get("value") if argument.get("kind") == PARAMETER else None
        if source is None and parameter is None:
            continue
        if slots is None:
            slots = descriptor_slots(str(descriptor))[0] if descriptor else ()
        if slot < len(slots) and slots[slot] in UNCHANGEABLE:
            continue
        if source is not None:
            shapes.handed.setdefault((method, int(str(source))), []).append((ordinal, slot))
        else:
            shapes.handed_parameters.setdefault((method, int(str(parameter))), []).append(
                (ordinal, slot)
            )


def _nested_entries(argument: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every argument-grammar entry BELOW `argument` itself — array elements, merge
    candidates, at any depth."""
    found: list[Mapping[str, Any]] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            found.append(value)
            for inner in value.values():
                walk(inner)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)

    for inner in argument.values():
        walk(inner)
    return found


def changed_lists(
    sites: Mapping[tuple[str, int], Mapping[str, Any]],
    constants: Mapping[str, Sequence[tuple[str | None, Mapping[str, Any]]]],
    callees: Mapping[tuple[str, int], Sequence[str]],
    call_parameters: Mapping[str, tuple[tuple[str | None, str | None], ...]],
    class_receivers: frozenset[tuple[str, int]],
    instance_methods: AbstractSet[str],
) -> frozenset[str]:
    """`ValueIndex.changed_lists`: the fields whose list is not exactly known from its writes,
    because a call is made ON the field that the facts do not state as a write: a written
    method, or a store or a delete of an element. A read the language makes is none. A list
    handed to a call is still read (ruled 2026-11-23): the walk reads a field's writes and
    tracks no hand-over of a field. Where the body the call enters is read and makes such a
    call on the parameter the field fills, there or in a body it hands that parameter on to,
    the field is changed too (`keep(VERBS)`, `def keep(v): v.append(x)`, OI-510). A field
    written as another name's list (`VERBS = BASE`) is that list, so a call that changes it
    through the second name changes the first too (`VERBS.remove(v)`: `BASE` is changed,
    OI-516)."""

    def changes(site: Mapping[str, Any]) -> bool:
        name = str(site["name"])
        return not name.startswith("__") or name in ("__setitem__", "__delitem__")

    changed = {
        str(site["receiver_field"])
        for site in sites.values()
        if site.get("receiver_field") is not None and changes(site)
    }
    parameters = {
        (method, int(str(site["receiver_parameter"])))
        for (method, _), site in sites.items()
        if site.get("receiver_parameter") is not None and changes(site)
    }
    # The calls that hand a field or a parameter whole to a body, with the parameter it fills.
    handed: list[tuple[str, int, Mapping[str, Any], str]] = []
    if parameters:
        for key, site in sites.items():
            arguments = site.get("arguments") or []
            if not any(
                a.get("kind") in ("field", "parameter") and a.get("keyword") != UNPACKED_SEQUENCE
                for a in arguments
            ):
                continue
            for callee in callees.get(key, ()):
                declared = call_parameters.get(callee)
                if declared is None:
                    continue
                through = key in class_receivers and callee in instance_methods
                for position, slot in enumerate(call_slots(arguments, declared, through)):
                    if slot != UNFILLED and arguments[slot].get("keyword") != UNPACKED_SEQUENCE:
                        handed.append((callee, position, arguments[slot], key[0]))
    grown = True
    while grown:
        grown = False
        for callee, position, entry, caller in handed:
            if (callee, position) not in parameters:
                continue
            if entry.get("kind") == "field" and entry.get("symbol") is not None:
                changed.add(str(entry["symbol"]))
            elif entry.get("kind") == "parameter" and entry.get("value") is not None:
                giver = (caller, int(str(entry["value"])))
                if giver not in parameters:
                    parameters.add(giver)
                    grown = True
    pending = list(changed)
    while pending:
        for _, entry in constants.get(pending.pop(), ()):
            other = entry.get("symbol")
            if entry.get("kind") == "field" and other is not None and str(other) not in changed:
                changed.add(str(other))
                pending.append(str(other))
    return frozenset(changed)


def record_store(
    row: Mapping[str, Any], stored: set[tuple[str, int]], stored_parameters: set[tuple[str, int]]
) -> None:
    """One `field_writes` row into `ValueIndex.stored` / `.stored_parameters`: the writer and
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


def hands_on(
    sites: Mapping[tuple[str, int], Mapping[str, Any]],
    returned: Mapping[str, Sequence[tuple[int, Mapping[str, Any]]]],
) -> dict[str, tuple[tuple[int, int, bool, tuple[int, int] | None], ...]]:
    """`ValueIndex.hands_on`: per method, `(called, handed, returned, through)` for each of its
    parameters it calls with another of its parameters as the first argument, written or
    unpacked first (`f(request, *a)`, `f(*args)`); `returned` where what that call gives goes
    into a value the method returns, as it is (`return f(request)`) or inside what it returns
    (`return JsonResponse(f(request))`: the result of a call that took it), against one whose
    result it only tests (`if allowed(request):`) or does not use (`log(request)`). `through`
    is `(value, ordinal)` where the value called is what a call on the parameter gives
    (`log(f)(request)`), read at that call: None where the parameter itself is called."""
    found: dict[str, list[tuple[int, int, bool, tuple[int, int] | None]]] = {}
    results: dict[str, set[Any]] = {}
    for method, entries in returned.items():
        for _, entry in entries:
            for inner in (entry, *_nested_entries(entry)):
                if inner.get("source") is not None:
                    results.setdefault(method, set()).add(int(str(inner["source"])))
    # What goes into a returned value: the arguments of each call whose result does.
    made: dict[tuple[str, int], list[int]] = {}
    for (method, _), site in sites.items():
        if method in results and site.get("result") is not None:
            taken = [
                int(str(inner["source"]))
                for argument in site.get("arguments") or []
                for inner in (argument, *_nested_entries(argument))
                if inner.get("source") is not None
            ]
            made.setdefault((method, int(str(site["result"]))), []).extend(taken)
    for method, reached in results.items():
        pending = list(reached)
        while pending:
            for taken_in in made.get((method, pending.pop()), ()):
                if taken_in not in reached:
                    reached.add(taken_in)
                    pending.append(taken_in)
    # The parameters each call takes, by the value it gives: `log(view)(request)` calls what
    # a call on `view` gives.
    taking: dict[tuple[str, int], list[int]] = {}
    for (method, _), site in sites.items():
        if site.get("result") is not None:
            taking[(method, int(str(site["result"])))] = [
                int(str(argument["value"]))
                for argument in site.get("arguments") or []
                if argument.get("kind") == "parameter" and argument.get("value") is not None
            ]
    for (method, ordinal), site in sites.items():
        held = site.get("receiver_parameter")
        arguments = site.get("arguments") or []
        if site["name"] != CALL or not arguments:
            continue
        through = None
        if held is None and site.get("receiver") is not None:
            through = (int(str(site["receiver"])), ordinal)
        if through is not None:
            called = tuple(taking.get((method, through[0]), ()))
        else:
            called = () if held is None else (int(str(held)),)
        if not called:
            continue
        given = site.get("result") is not None and int(str(site["result"])) in results.get(
            method, ()
        )
        first = arguments[0]
        if (
            first.get("kind") == "parameter"
            and first.get("value") is not None
            and first.get("keyword") in (None, UNPACKED_SEQUENCE)
        ):
            found.setdefault(method, []).extend(
                (position, int(str(first["value"])), given, through) for position in called
            )
    return {method: tuple(dict.fromkeys(held)) for method, held in found.items()}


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
    returned_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]],
    producers: dict[tuple[str, int], list[int]],
    parameters: dict[str, tuple[str | None, ...]],
    callers: dict[tuple[str, int], list[tuple[str, int, int]]],
    shapes: Shapes,
    rules: CallRules,
) -> None:
    """Binds each parameter of a lambda body that holds a captured value to the call that
    captured it (`callers`), and records where each was captured (`shapes.captured_as`)."""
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
                    shapes.captured_as[(method, maker, receiver + position)] = (
                        body,
                        first + position,
                    )
