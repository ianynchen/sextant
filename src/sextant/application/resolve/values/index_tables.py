"""Folds projected fact rows into the derived tables of the value index."""

import json
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from typing import Any

from sextant.application.resolve.base.argument_slots import UNFILLED, UNPACKED_SEQUENCE, call_slots
from sextant.application.resolve.base.call_rules import CallRules
from sextant.application.resolve.base.dispatch import DYNAMIC, Dispatch
from sextant.application.resolve.base.value_index import Code
from sextant.application.resolve.values.rows import named_type, nested_entries
from sextant.application.resolve.values.terms import CALL
from sextant.domain.symbols import with_descriptor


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
            for inner in (entry, *nested_entries(entry)):
                if inner.get("source") is not None:
                    results.setdefault(method, set()).add(int(str(inner["source"])))
    # What goes into a returned value: the arguments of each call whose result does.
    made: dict[tuple[str, int], list[int]] = {}
    for (method, _), site in sites.items():
        if method in results and site.get("result") is not None:
            taken = [
                int(str(inner["source"]))
                for argument in site.get("arguments") or []
                for inner in (argument, *nested_entries(argument))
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
