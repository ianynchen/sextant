"""What the declarations and the type headers of a module write of types, read off the facts:
the rows that give a symbol's parameters (`implementations`), each parameter's written type,
and the tables `written_types.TypeReads` holds. The receiver binding and the argument reader
read the first two too."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.class_names import checker_only
from sextant.application.resolve.base.value_index import INIT
from sextant.domain.json_texts import decoded
from sextant.domain.symbols import (
    ANY_TYPE,
    UNION_TYPE,
    bare_descriptor,
    is_type_descriptor,
    method_name,
    owner_of,
)

# A descriptor's method (`written_types.TypeReads.plain_attribute`).
GET = "__get__"
_NONE = "builtins/None#"
# The written types that name a callable (D00 §5a), which a descriptor's constructor takes
# where it wraps a function (task 9c re-review N1).
_CALLABLES = frozenset({"typing/Callable#", "collections/abc/Callable#"})
# What a parameter that gathers arguments holds them in, by its kind (D00 §5a).
_GATHERING = {"var_positional": "builtins/tuple#", "var_keyword": "builtins/dict#"}
_UNPACK = "typing/Unpack#"


def holds_no_none(written: object) -> bool:
    """Whether `written` is a type that holds no `None` (not `X | None`, which the scanner
    writes as `X` marked `nullable`)."""
    if not isinstance(written, Mapping) or written.get("nullable"):
        return False
    held = written.get("arguments") or [] if written.get("symbol") == UNION_TYPE else [written]
    return all(one.get("symbol") != _NONE for one in held if isinstance(one, Mapping))


def implementations[R: Mapping[str, Any]](rows: Sequence[R]) -> list[R]:
    """The declaration rows that give a symbol's parameters and defaults (ruling R29): where a
    symbol has an implementation, its `@overload` stubs (`abstract`) give none, because Python
    runs the implementation and the stubs are for type checkers. Where only stubs exist (a
    library header, a `Protocol`), every row stays. A reader of returns reads every row."""
    implemented = {row["symbol"] for row in rows if not _abstract(row)}
    return [row for row in rows if not (_abstract(row) and row["symbol"] in implemented)]


def _abstract(row: Mapping[str, Any]) -> bool:
    """`modifiers.abstract`, from `method_declarations` (decoded) or `constructor_declarations`
    (JSON text)."""
    modifiers = row.get("modifiers")
    modifiers = json.loads(modifiers) if isinstance(modifiers, str) else modifiers
    return isinstance(modifiers, dict) and bool(modifiers.get("abstract"))


def own_overloads(
    workspace: Workspace,
) -> dict[tuple[str, str], tuple[tuple[tuple[Any, ...], Mapping[str, Any] | None], ...]]:
    """Each function's `@overload` stubs the module writes, `(owner, name)`, in order, each
    `(parameters, returns)` as `header_overloads` holds a library's."""
    found: dict[tuple[str, str], list[tuple[tuple[Any, ...], Mapping[str, Any] | None]]] = {}
    for row in workspace.query("method_declarations"):
        bare = bare_descriptor(str(row["symbol"]))
        owner = owner_of(bare)
        if owner is None or not _abstract(row):
            continue
        signature = row["signature"]
        signature = json.loads(signature) if isinstance(signature, str) else signature
        found.setdefault((owner, method_name(bare)), []).append(
            (
                tuple(_parameter_entries(row)),
                signature.get("returns") if isinstance(signature, dict) else None,
            )
        )
    return {key: tuple(stubs) for key, stubs in found.items() if len(stubs) > 1}


def written_parameter_types[R: Mapping[str, Any]](
    rows: Sequence[R],
) -> dict[tuple[str, int], Mapping[str, Any]]:
    """Each parameter's written type, by (symbol, position), from the rows `implementations`
    keeps. Where an implementation writes no type for a parameter (`Any`, or a type variable
    nothing fills), it is the union of what its `@overload` stubs write for the parameter of
    the same name (ruling R30): a keyword-only parameter at a stub's position 0 is not the
    implementation's position 0. A stub that writes no class (`Any`, a type variable) adds
    nothing. A parameter that gathers arguments is what holds them (`_gathered`)."""
    stubs: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        if _abstract(row):
            stubs.setdefault(str(row["symbol"]), []).extend(_parameter_entries(row))
    found: dict[tuple[str, int], Mapping[str, Any]] = {}
    for row in implementations(rows):
        symbol = str(row["symbol"])
        for position, entry in enumerate(_parameter_entries(row)):
            held = entry.get("type")
            if not _abstract(row) and symbol in stubs and _writes_no_class(held):
                union = _stubs_union(stubs[symbol], entry.get("name"))
                held = held if union is None else union
            held = _gathered(entry.get("kind"), held)
            if isinstance(held, dict):
                found[(symbol, position)] = held
    return found


def _gathered(kind: Any, held: Any) -> Any:
    """The type of the value a parameter of `kind` holds, `held` its written type: the fact of
    `*many: One` writes what each argument is, and `many` is a tuple of `One`; `**named: One` is
    a dict of `One` by name, and `**named: Unpack[Options]` an `Options`."""
    container = _GATHERING.get(str(kind))
    if container is None:
        return held
    each = [held] if isinstance(held, dict) else []
    if kind == "var_keyword":
        if each and held.get("symbol") == _UNPACK and held.get("arguments"):
            return held["arguments"][0]
        each = [{"symbol": "builtins/str#"}, *each] if each else []
    # Never `None`: a call that gives none leaves it empty.
    return {"symbol": container, "arguments": each, "nullable": False}


def _parameter_entries(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A declaration row's parameter entries, its signature decoded or JSON text."""
    signature = row.get("signature")
    parsed = json.loads(signature) if isinstance(signature, str) else signature
    listed = parsed.get("parameters") if isinstance(parsed, dict) else None
    return [entry for entry in listed or [] if isinstance(entry, dict)]


def _writes_no_class(held: Any) -> bool:
    """A written type that names no class: none, `Any`, or a type variable."""
    named = held.get("symbol") if isinstance(held, dict) else None
    return not isinstance(named, str) or named == ANY_TYPE or not is_type_descriptor(named)


def _stubs_union(stubs: Sequence[Mapping[str, Any]], name: Any) -> Mapping[str, Any] | None:
    """The union of the types the stubs' parameters named `name` write (R30), None where none
    names a class."""
    members: dict[str, Mapping[str, Any]] = {}
    nullable = False
    for entry in stubs:
        held = entry.get("type")
        if entry.get("name") != name or not isinstance(held, dict) or _writes_no_class(held):
            continue
        nullable = nullable or bool(held.get("nullable"))
        listed = held.get("arguments") if held.get("symbol") == UNION_TYPE else [held]
        for one in listed or []:
            if isinstance(one, dict):
                members.setdefault(json.dumps(one, sort_keys=True), one)
    if not members:
        return None
    if len(members) == 1:
        (only,) = members.values()
        return {**only, "nullable": nullable or bool(only.get("nullable"))}
    return {"symbol": UNION_TYPE, "arguments": list(members.values()), "nullable": nullable}


def class_parameters(workspace: Workspace) -> dict[str, dict[str, Mapping[str, Any] | None]]:
    """Each class's type parameters by name, in order, each with the limit written for it (`T:
    Base`) or None, by bare class symbol: a module class's, and a library class's its type header
    writes (U1)."""
    found: dict[str, dict[str, Mapping[str, Any] | None]] = {}
    for row in [*workspace.query("header_generics"), *workspace.query("type_parameters")]:
        bare = bare_descriptor(str(row["symbol"]))
        written = row["type_parameters"]
        listed = json.loads(str(written)) if isinstance(written, str) else written
        if is_type_descriptor(bare) and isinstance(listed, list):
            found[bare] = {
                str(one.get("name")): next(iter(one.get("bounds") or ()), None)
                for one in listed
                if isinstance(one, Mapping)
            }
    return found


def generic_bases(workspace: Workspace) -> dict[str, tuple[Mapping[str, Any], ...]]:
    """Each class's written parents that carry type arguments, by bare class symbol: a module
    class's, and a library class's its type header writes (U1)."""
    found: dict[str, tuple[Mapping[str, Any], ...]] = {}
    for row in [*workspace.query("header_generics"), *workspace.query("generic_bases")]:
        bases: list[Mapping[str, Any]] = []
        for column in ("supertype", "generic_interfaces"):
            written = row[column]
            parsed = json.loads(str(written)) if isinstance(written, str) else written
            for one in parsed if isinstance(parsed, list) else [parsed]:
                if isinstance(one, Mapping) and one.get("symbol"):
                    bases.append(one)
        if bases:
            found[bare_descriptor(str(row["symbol"]))] = tuple(bases)
    return found


def _given_an_object(
    stubs: Sequence[tuple[tuple[Any, ...], Mapping[str, Any] | None]],
) -> Mapping[str, Any] | None:
    """What the overloads `stubs` of a `__get__` are written to return for an object, where all
    of them that take one agree."""
    held: list[Mapping[str, Any] | None] = []
    for parameters, returns in stubs:
        instance = (parameters[0].get("type") or {}) if parameters else {}
        if instance.get("symbol") != _NONE and returns not in held:
            held.append(returns)
    return held[0] if len(held) == 1 else None


def descriptor_tables(workspace: Workspace) -> dict[str, Any]:
    """`TypeReads.descriptors`, `module_types`, `function_returns` (task 9c re-review N1) and
    `header_methods`,
    from the module's method facts and the library classes whose header read their body."""
    gets: dict[str, Mapping[str, Any] | None] = {}
    conflicting: set[str] = set()
    headers = workspace.query("type_header_bodies")
    bodies = decoded(raw for row in headers if isinstance(raw := row["methods"], str))
    stated_only = checker_only(workspace) if headers else frozenset()
    # The classes of nothing a type file states: a type checker's name for "no value".
    empty = {
        bare
        for row in headers
        if (bare := bare_descriptor(str(row["symbol"]))) in stated_only
        and not (bodies[raw] if isinstance(raw := row["methods"], str) else raw)
    }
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
            # An implementation written with no return beside its overloads says nothing, nor
            # does an overload that gives no value (`empty`: a manager read on an object).
            given = written if isinstance(written, dict) else None
            given = None if given is not None and given.get("symbol") in empty else given
            if owner not in gets:
                gets[owner] = given
            elif given is not None and gets[owner] is not None and gets[owner] != given:
                conflicting.add(owner)
            elif gets[owner] is None:
                gets[owner] = given
        if name == INIT and any(
            isinstance(one, dict) and one.get("symbol") in _CALLABLES for one in parameters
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
    for row in headers:
        owner = bare_descriptor(str(row["symbol"]))
        raw = row["methods"]
        listed = bodies[raw] if isinstance(raw, str) else raw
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
    listed_gets = {**overloads, **own_overloads(workspace)} if conflicting & callables else {}
    for owner in conflicting:
        # A decorator's object is read on an object of the class it decorates a function of,
        # as a `property` is: the overload for no object (`Hub.one`) is not the one that runs.
        gets[owner] = (
            _given_an_object(listed_gets.get((owner, GET), ())) if owner in callables else None
        )
    return {
        "descriptors": {owner: (written, owner in callables) for owner, written in gets.items()},
        "module_types": frozenset(
            bare_descriptor(str(row["symbol"])) for row in workspace.query("module_types")
        ),
        "function_returns": {key: written for key, written in returns.items() if written},
        "header_methods": frozenset(header_methods),
        "header_overloads": {key: tuple(found) for key, found in overloads.items()},
        "header_bodies": frozenset(header_bodies),
    }
