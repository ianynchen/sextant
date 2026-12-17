"""Dispatch registrations, read per group (spec 2026-11-05 §1-§3, from the actor design of
2026-11-04 §3b, §3d items 1-3).

In-process dispatch hands a value to a framework or a channel, and the framework calls the
handler(s) registered for it. A registration binds a key, the value's class (`class_arg`) or a
value equal to a constant (`value_arg`), to a handler, inside a group. The catalog's `dispatch`
setting says how many receive (`match`): `first`, the first registration in its group the value
matches (a behavior's cases, tried in order); `all`, every matching registration (listeners);
`one`, each value to one receiver decided at run time, so every matching registration is a
target. This pass reads the registrations into the `dispatch_registrations` table, one row per
registration with its place in its group; `dispatch_cases.reachable_handlers` is the match
rule over those rows, which the hop pass applies to a value's class and
`dispatch_cases.served_cases` to every subtype of an inbound key's class. Nothing here names a
framework type: every owner, method and argument position is the catalog's.

## A group is a chain

A catalog carrying `dispatch_registrations` is an ordinary `fluent` chain catalog (`roots`,
`steps`, `terminal`; D02 §2) whose chain ends are registrations rather than endpoint rows: the
endpoint loop leaves it out (`declared_catalogs._reads_by_a_later_pass`) and this pass reads it.
Under `dispatch_registrations` it says what each registration call's arguments mean
(`Catalog.dispatch_registrations`), per exact overload. The chain is the shared walk
(`shapes/chains.chain_ends`), receiver to result: a registration returning a NEW builder is
followed through its result, one declared `returns_receiver: true` configures the builder it
is called on, so a builder held in a local and given its registrations statement by statement
is one chain. Each registration step carries its own call in the ONE `case` capture, and
`repeats` keeps the calls in chain order, so a registration's position is its place in that
capture and its meaning is looked up per call from the block (parallel per-field captures
would misalign where an overload has no such field). Each executable chain's end is one
group, named `<root's caller>#<root's ordinal>`.

**A registration no step names** (`messageAdapter(Class, f)`, an ask's reply mapper; spec
2026-11-04 §3d item 4) is no part of a chain: each of its call sites is a group of its own,
`<caller>#<ordinal>`, holding that one registration at position 0.

**A root inherited by the module's own class** (`this.newReceiveBuilder()`, which javac writes
as a call on the subclass) is matched by the shared walk itself: `chain_ends` widens every
root's owners with `Dispatch.heirs` (JVMS 5.4.3.3), for every chain catalog alike.

## What a row says

- `key_type` — the class literal at `class_arg` (a `class` argument's symbol); NULL for a
  value registration, a predicate-only one, or a class argument that is not a literal.
- `key_value` — the constant at `value_arg`, by identity (rule 8): the symbol of the `enum`
  or `field` argument the call reads. NULL for anything else.
- `key_object` — the channel object a receive site takes from (spec 2026-11-05 §3), as the call
  that made it, `<caller>#<ordinal>` (`dispatch_object_keys.ObjectKeys`); NULL for a type key,
  and for a receive whose object was not read.
- `predicated` — the registration declares a `predicate_arg`.
- `handler` — the method the handler argument names (`shapes.arguments.handler_of`: a method
  reference names the method, a constructor reference the constructor, a lambda its synthetic
  body), module-prefixed; NULL if not read.
- `delivers` — `returns_value`: the handler's return is a value handed to its own receiver.
- `match` — the catalog's `dispatch.match`.
- `mechanism` — the catalog's `dispatch.mechanism` (`dispatch_mechanism`); the hop pass asks a
  send's value only of its own mechanism's rows.

A registration the walk could not read (the builder handed to code we do not have, spec
2026-11-02 rule 2) keeps its position with every key column NULL: its class is unknown, so it
matches nothing and shadows nothing.

## A receive site is keyed by its object (`dispatch_receives`, spec 2026-11-05 §1, §3)

Under `dispatch: {key: object}` the code that receives a value is the code that takes from the
same channel object it was handed to, whatever the value's class. Each call site of a declared
receive is a group of its own, `<caller>#<ordinal>`, at position 0, its handler the method
making the call (`handler: enclosing`) or the function it hands the value to (`handler:
lambda_arg`, a receive given a function: `_function_handler`). Its key is the object it is called on (`object:
receiver`), followed to the call that MADE it (`ObjectKeys`): two sites act on one object
exactly when their receivers reach the same such call. One row per distinct object the walk
reaches; one row with `key_object` NULL where it reaches none, which matches nothing.

## Cost (GUIDELINES §8.7)

One object walk per receive site (`ObjectKeys`, on the resolve's shared value index, each
site's answer kept); a `lambda_arg` receive adds a dictionary lookup on the resolve's one read
of `method_declarations`. One `chain_ends` walk per declaring catalog, only where the module calls one of its roots'
owners or a type inheriting one (a module calling none pays one index lookup per owner each).
The heirs come from the resolve's one `Dispatch` (`Workspace.once`). A registration no step
names costs one index lookup per declared owner and heir.
"""

from collections.abc import Iterator, Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.run import After, Pass, Resolve
from sextant.application.resolve.engines import annotation_driven
from sextant.application.resolve.engines.fluent.words import FluentWords
from sextant.application.resolve.passes.declared_catalogs import declared_catalogs
from sextant.application.resolve.passes.dispatch_object_keys import RECEIVER_OBJECT, ObjectKeys
from sextant.application.resolve.rules.effective_annotations import synthesis_target
from sextant.application.resolve.shapes.arguments import CAPTURED_AT, arg_at, handler_of
from sextant.application.resolve.shapes.call_facts import call_site_index, declared_call_sites
from sextant.application.resolve.shapes.chain_entries import ChainWords, Step, chain_words
from sextant.application.resolve.shapes.chains import chain_ends, method_symbols_of
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.application.resolve.values import RECEIVER
from sextant.domain.symbols import (
    bare_descriptor,
    method_descriptor,
    owner_of,
    parameter_types,
)

# The capture each registration step carries its own call in (the catalog's `case: argN`).
_CASE = "case"
# The argument kinds that name a constant by identity (D00 §5): a named constant of its own
# type, and any other static field.
_CONSTANT_KINDS = ("enum", "field")
# The style whose mapping a catalog declaring `dispatch` reads as registrations
# (`annotation_driven.registrations`): each annotated method one registration per key.
_ANNOTATION_STYLE = "annotation_driven"
# A receive site's handler word naming the method making the call (`dispatch_receives`).
_ENCLOSING = "enclosing"
# The argument kinds an object of a module class arrives as (D00 §5): a new instance, and a
# constant of its own type (the shared instance of a closure capturing nothing).
_INSTANCE = "instance"
_CONSTANT = "enum"
# The argument kind a compiled lambda arrives as, naming its body method (D00 §5a).
_LAMBDA = "lambda"


def record_dispatch_registrations(resolve: Resolve) -> None:
    """Replaces `dispatch_registrations` whole, from every catalog declaring
    `dispatch_registrations`."""
    workspace = resolve.workspace
    workspace.derive("dispatch_registrations_reset")
    declaring = [
        catalog
        for catalog in resolve.catalogs
        if catalog.dispatch_registrations
        or catalog.dispatch_implementations
        or catalog.dispatch_receives
        or _reads_annotations(catalog)
    ]
    if not declaring:
        return
    rows: list[dict[str, Any]] = []
    # Two ends of one chain that read the same registrations (two paths through one builder)
    # are one group's rows once.
    seen: set[tuple[Any, ...]] = set()
    for catalog in declaring:
        for row in (
            *_registered_rows(resolve, catalog),
            *_annotated_rows(resolve, catalog),
            *_implementation_rows(workspace, catalog),
            *_receive_rows(resolve, catalog),
        ):
            row = row | {"mechanism": dispatch_mechanism(catalog)}
            key = tuple(row.values())
            if key not in seen:
                seen.add(key)
                rows.append(row)
    if rows:
        workspace.derive("dispatch_registrations_insert", rows=rows)


def dispatch_mechanism(catalog: Catalog) -> str:
    """The dispatch mechanism `catalog` names (`dispatch.mechanism`, D02 §2m): a send, a
    delivering handler and an inbound key reach only the registrations of catalogs naming the
    same one, so one framework's value never lands on another's handler in a module running
    both. Declared, never derived: the loader requires it beside every dispatch block and on
    every key catalog, and refuses one no registering catalog names."""
    if catalog.dispatch is None:
        raise CatalogError(
            f"loading catalog {catalog.source}: it reads dispatch registrations and declares "
            f"no `dispatch.mechanism` saying whose (spec 2026-11-05 §2)"
        )
    return catalog.dispatch["mechanism"]


def _reads_annotations(catalog: Catalog) -> bool:
    """Whether `catalog`'s mapping is read as registrations: an annotation catalog declaring
    `dispatch` (spec 2026-11-05 §2), which the endpoint loop leaves out for the same reason
    (`declared_catalogs._reads_by_a_later_pass`)."""
    return (
        catalog.style == _ANNOTATION_STYLE
        and catalog.dispatch is not None
        and "key" in catalog.dispatch
    )


def _annotated_rows(resolve: Resolve, catalog: Catalog) -> list[dict[str, Any]]:
    """The registrations of an annotation catalog, by the words its engine read."""
    if not _reads_annotations(catalog):
        return []
    words = next(one.words for one in resolve.kept(declared_catalogs) if one.catalog is catalog)
    return annotation_driven.registrations(resolve.workspace, catalog, words)


def _registered_rows(resolve: Resolve, catalog: Catalog) -> Iterator[dict[str, Any]]:
    """The registrations of a catalog that declares `dispatch_registrations`: those of its
    chains, then those no chain holds."""
    if not catalog.dispatch_registrations:
        return
    words = _chain_of(resolve, catalog)
    yield from _rows_of(resolve, catalog, words)
    yield from _standalone_rows(resolve.workspace, catalog, words)


def _chain_of(resolve: Resolve, catalog: Catalog) -> ChainWords:
    """What `catalog` says of its chain, from what the run read. A catalog of another style may
    declare registrations too, and no engine read a chain in it."""
    for one in resolve.kept(declared_catalogs):
        if one.catalog is catalog and isinstance(one.words, FluentWords):
            return one.words.chain
    return chain_words(catalog)


def _rows_of(resolve: Resolve, catalog: Catalog, words: ChainWords) -> Iterator[dict[str, Any]]:
    """One catalog's registrations, group by group, in the walk's order."""
    workspace = resolve.workspace
    registrations = catalog.dispatch_registrations
    match = _match_of(catalog)
    _check_steps(catalog, words)
    index = workspace.once(call_site_index)
    dispatch = workspace.once(dispatch_of)
    if not any(
        called in index.positions_by_owner
        for root in words.roots
        for owner in root.owners
        for called in (owner, *dispatch.heirs(owner, root.method))
    ):
        return
    method_symbols = workspace.once(_handler_symbols)
    for end in chain_ends(resolve, catalog, words):
        group = f"{end.root['caller']}#{end.root['ordinal']}"
        # A builder built with no registration on it (an immutable builder whose
        # registrations' results were dropped) is a group with nothing to write.
        cases = end.captures.get(_CASE)
        if cases is None:
            continue
        for position, captured in enumerate(cases if isinstance(cases, tuple) else (cases,)):
            site = _site_of(captured, index.by_caller)
            registration = None if site is None else _registration_of(site, registrations)
            if site is None or registration is None:
                yield _unread_case(group, position, match)
                continue
            yield _case(group, position, site, registration, method_symbols, match)


def _standalone_rows(
    workspace: Workspace, catalog: Catalog, words: ChainWords
) -> Iterator[dict[str, Any]]:
    """The registrations made by a call no step of a chain names: each call site of such a
    registration is a group of its own, `<caller>#<ordinal>`, at position 0
    (`messageAdapter(C, f)`, an ask's reply mapper). A call made through a type inheriting
    the declared owner is matched by `Dispatch.heirs`, as a root is."""
    stepped = {
        (owner, step.method, parameter_types(str(step.descriptor)))
        for step in words.steps
        for owner in _owners_of(step, catalog)
    }
    standalone = [
        registration
        for registration in catalog.dispatch_registrations
        if (
            registration["owner"],
            registration["method"],
            parameter_types(registration["descriptor"]),
        )
        not in stepped
    ]
    if not standalone:
        return
    method_symbols = workspace.once(_handler_symbols)
    match = _match_of(catalog)
    for site, registration in declared_call_sites(workspace, standalone):
        group = f"{site['caller']}#{site['ordinal']}"
        yield _case(group, 0, site, dict(registration), method_symbols, match)


def _implementation_rows(workspace: Workspace, catalog: Catalog) -> Iterator[dict[str, Any]]:
    """The registrations made by implementing an interface (`dispatch_implementations`, spec
    2026-11-05 §4 item 5): each module type below the declared `owner` (`Dispatch.subtypes`,
    transitively, through types the workspace has headers for) that declares the method
    itself registers it, keyed by the type of its parameter at `value_arg`, in a group of
    its own (the handler), at position 0.

    The method is joined by name AND the declared descriptor — the interface's, erased — so
    for a generic implementation (`ApplicationListener<OrderPlaced>`) what the join finds is
    the compiler's synthetic bridge, which keys `ApplicationEvent` and names a method nobody
    wrote. It is carried to the method it forwards to by the rule the inheritance walk
    applies to a mapping found through a bridge (`effective_annotations.synthesis_target`,
    OI-47: the same class's one same-name, same-arity method not synthetic); where that is
    not exactly one method, or the method has no parameter at `value_arg`, the row is kept
    with no key (it matches nothing, never every value), as an unread annotated method is; so
    is a method whose parameter is generic (`annotation_driven.generic_parameter`: a base
    class's `onApplicationEvent(E)`, which the framework dispatches by each subclass's binding
    of `E`, never by its erasure). A type inheriting the method
    rather than declaring it writes nothing: the type declaring it is below `owner` too.

    Cost (GUIDELINES §8.7): one read of `method_declarations` per resolve (cached), then a
    dictionary lookup per subtype of each declared interface."""
    if not catalog.dispatch_implementations:
        return
    match = _match_of(catalog)
    dispatch = workspace.once(dispatch_of)
    declared = workspace.once(_declarations)
    for entry in catalog.dispatch_implementations:
        for implementer in dispatch.subtypes.get(entry["owner"], ()):
            joined = method_descriptor(implementer, entry["method"], entry["descriptor"])
            siblings = declared.by_type.get(implementer, [])
            if joined not in declared.symbols:
                continue
            target = synthesis_target(joined, siblings, declared.signatures, declared.modifiers)
            parameters = (
                [] if target is None else (declared.signatures.get(target) or {}).get("parameters")
            ) or []
            key = None
            if entry["value_arg"] < len(parameters):
                parameter = parameters[entry["value_arg"]]
                if not annotation_driven.generic_parameter(parameter):
                    key = parameter.get("erased_symbol") or (parameter.get("type") or {}).get(
                        "symbol"
                    )
            # A bridge forwarding to no ONE method, or a method with no parameter at
            # `value_arg`, is still a registration: kept with no key, so it matches nothing,
            # its handler the method the join found (the one the framework calls).
            handler = declared.symbols[joined if target is None else target]
            yield {
                "group": handler,
                "position": 0,
                "key_type": None if not key else bare_descriptor(str(key)),
                "key_value": None,
                "key_object": None,
                "predicated": False,
                "handler": handler,
                "delivers": False,
                "match": match,
            }


def _receive_rows(resolve: Resolve, catalog: Catalog) -> Iterator[dict[str, Any]]:
    """The registrations made by taking from a channel object (`dispatch_receives`, spec
    2026-11-05 §1, §3): each call site of a declared receive is a group of its own,
    `<caller>#<ordinal>`, at position 0, keyed by each object the position its `object` names
    reaches (the receiver, or `argN`; `ObjectKeys`), its handler the method making the call. One row with `key_object` NULL
    where no object was read: it matches nothing, never every send.

    A receive handing its value to a function argument (`handler: lambda_arg`) is handled by that function (`_function_handler`), never by its enclosing method,
    which is not the code that handles the value; one naming no method of it is refused."""
    if not catalog.dispatch_receives:
        return
    match = _match_of(catalog)
    objects = ObjectKeys(resolve, catalog)
    for site, receive in declared_call_sites(resolve.workspace, catalog.dispatch_receives):
        # The object the call takes from: its receiver, or the argument a static helper is
        # handed the channel at (`object: argN`).
        slot: int | str = (
            RECEIVER
            if receive["object"] == RECEIVER_OBJECT
            else int(str(receive["object"])[len("arg") :])
        )
        handler: str | None = str(site["caller"])
        if receive["handler"] != _ENCLOSING:
            if receive.get("handler_method") is None or receive.get("handler_arg") is None:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{receive['method']}` declares "
                    f"`handler: {receive['handler']}` and names no `handler_arg` and "
                    f"`handler_method` saying which method of which argument handles the "
                    f"value (spec 2026-11-05 §2)"
                )
            handler = _function_handler(resolve.workspace, site, receive)
        group = f"{site['caller']}#{site['ordinal']}"
        made: list[str | None] = [key for key in objects.of(site, slot) if key is not None]
        for key in made or [None]:
            yield {
                "group": group,
                "position": 0,
                "key_type": None,
                "key_value": None,
                "key_object": key,
                "predicated": False,
                "handler": handler,
                "delivers": False,
                "match": match,
            }


def _function_handler(
    workspace: Workspace, site: Mapping[str, Any], receive: Mapping[str, Any]
) -> str | None:
    """The method handling the value a `handler: lambda_arg` receive hands to its function
    argument. A compiled lambda (the `lambda` kind, a body method the facts name) is handled by
    that body, read as every handler argument is (`shapes.arguments.handler_of`). Otherwise the
    argument at `handler_arg` is an object of a module class (a new instance, or
    the one shared instance of a closure that captures nothing, which the compiler reads as a
    constant of its own type), and the library calls `handler_method` `handler_descriptor` on
    it. That method is joined on the class by name and the declared, erased descriptor, and
    where the join finds the compiler's synthetic bridge (a generic implementation's) it is
    carried to the method it forwards to (`effective_annotations.synthesis_target`, as
    `_implementation_rows` does). None where the argument is any other kind (a parameter, a
    library object) or its class does not itself declare the method: the handler is not
    read, never guessed."""
    position = int(receive["handler_arg"])
    argument = arg_at(site["arguments"], position)
    kind = None if argument is None else argument.get("kind")
    if kind == _LAMBDA:
        return handler_of(
            site["arguments"], frozenset({position}), workspace.once(_handler_symbols)
        )
    if kind == _INSTANCE:
        named: str | None = bare_descriptor(str(argument["symbol"]))  # type: ignore[index]
    elif kind == _CONSTANT:
        named = owner_of(bare_descriptor(str(argument["symbol"])))  # type: ignore[index]
    else:
        return None
    declared = workspace.once(_declarations)
    joined = method_descriptor(
        str(named), str(receive["handler_method"]), str(receive["handler_descriptor"])
    )
    if joined not in declared.symbols:
        return None
    target = synthesis_target(
        joined, declared.by_type.get(str(named), []), declared.signatures, declared.modifiers
    )
    return declared.symbols[joined if target is None else target]


class _Declarations:
    """The module's declared methods, read once per resolve: each bare symbol's own symbol
    as the fact wrote it, signature and modifiers, and each bare type's methods, bare."""

    def __init__(self, workspace: Workspace) -> None:
        self.symbols: dict[str, str] = {}
        self.signatures: dict[str, dict[str, Any] | None] = {}
        self.modifiers: dict[str, dict[str, Any] | None] = {}
        self.by_type: dict[str, list[str]] = {}
        for row in workspace.query("method_declarations"):
            bare = bare_descriptor(str(row["symbol"]))
            self.symbols[bare] = str(row["symbol"])
            self.signatures[bare] = row["signature"]  # type: ignore[assignment]
            self.modifiers[bare] = row["modifiers"]  # type: ignore[assignment]
            if row["enclosing"] is not None:
                self.by_type.setdefault(bare_descriptor(str(row["enclosing"])), []).append(bare)


def _declarations(workspace: Workspace) -> _Declarations:
    return _Declarations(workspace)


def _handler_symbols(workspace: Workspace) -> dict[str, str]:
    """The module's method symbols by bare descriptor (`chains.method_symbols_of`), and its
    constructors: a constructor reference (`messageAdapter(C, Wrapped::new)`, the samples'
    usual adapter) names the constructor as the handler, the body that makes the value."""
    symbols = dict(workspace.once(method_symbols_of))
    for row in workspace.query("constructor_declarations"):
        symbols.setdefault(bare_descriptor(str(row["symbol"])), str(row["symbol"]))
    return symbols


def _match_of(catalog: Catalog) -> str:
    """The catalog's `dispatch.match`, which every row it registers carries. The loader
    requires the setting beside a `dispatch_registrations` block; a catalog built by hand
    without it is refused here rather than read under a rule it never stated."""
    if catalog.dispatch is None:
        raise CatalogError(
            f"loading catalog {catalog.source}: it declares `dispatch_registrations` and no "
            f"`dispatch` setting saying how they are matched (spec 2026-11-05 §2)"
        )
    return catalog.dispatch["match"]


def _case(
    group: str,
    position: int,
    site: Mapping[str, Any],
    registration: Mapping[str, Any],
    method_symbols: dict[str, str],
    match: str,
) -> dict[str, Any]:
    arguments = site["arguments"]
    key_type = None
    if registration["class_arg"] is not None:
        literal = arg_at(arguments, registration["class_arg"])
        if literal is not None and literal.get("kind") == "class":
            key_type = literal.get("symbol")
    key_value = None
    if registration["value_arg"] is not None:
        constant = arg_at(arguments, registration["value_arg"])
        if constant is not None and constant.get("kind") in _CONSTANT_KINDS:
            key_value = constant.get("symbol")
    return {
        "group": group,
        "position": position,
        "key_type": key_type,
        "key_value": key_value,
        "key_object": None,
        "predicated": registration["predicate_arg"] is not None,
        "handler": handler_of(arguments, frozenset({registration["handler_arg"]}), method_symbols),
        "delivers": registration["returns_value"],
        "match": match,
    }


def _unread_case(group: str, position: int, match: str) -> dict[str, Any]:
    return {
        "group": group,
        "position": position,
        "key_type": None,
        "key_value": None,
        "key_object": None,
        "predicated": False,
        "handler": None,
        "delivers": False,
        "match": match,
    }


def _site_of(captured: Any, by_caller: Mapping[str, list[dict[str, Any]]]) -> dict[str, Any] | None:
    """The registration call a `case` capture was read at, or None for a part the walk did
    not read (it carries no place)."""
    if not isinstance(captured, Mapping) or CAPTURED_AT not in captured:
        return None
    caller, ordinal, _ = captured[CAPTURED_AT]
    return next(
        (site for site in by_caller.get(caller, ()) if int(site["ordinal"]) == int(ordinal)),
        None,
    )


def _registration_of(
    site: Mapping[str, Any], registrations: tuple[dict[str, Any], ...]
) -> dict[str, Any] | None:
    """The declared registration `site` calls: its owner, its name and its parameter types."""
    recorded = site.get("descriptor")
    if recorded is None:
        return None
    return next(
        (
            registration
            for registration in registrations
            if registration["owner"] == site["owner"]
            and registration["method"] == site["name"]
            and parameter_types(registration["descriptor"]) == parameter_types(str(recorded))
        ),
        None,
    )


def _owners_of(step: Step, catalog: Catalog) -> tuple[str, ...]:
    """The owners `step` names. A step that names none, which a chain may hold, is refused:
    a registration is one overload of one owner, so nothing says which its calls are."""
    if step.owners is None:
        return catalog_symbols(None, f"{catalog.source}: steps[].owner")
    return step.owners


def _check_steps(catalog: Catalog, words: ChainWords) -> None:
    """Refuses a step carrying a `case` that names no single declared registration: its calls
    would be cases nothing says how to read, and a step and its registration spelled two ways
    would read every call of the overload as an unread case."""
    for step in words.steps:
        if _CASE not in step.captures:
            continue
        owners = _owners_of(step, catalog)
        declared = step.descriptor
        matching = [
            registration
            for registration in catalog.dispatch_registrations
            if registration["owner"] in owners
            and registration["method"] == step.method
            and declared is not None
            and parameter_types(registration["descriptor"]) == parameter_types(declared)
        ]
        if len(owners) != len(matching):
            raise CatalogError(
                f"loading catalog {catalog.source}: step `{step.method}` "
                f"`{declared}` captures `{_CASE}` but {len(matching)} `dispatch_registrations` "
                f"entries say how to read it on its {len(owners)} owner(s); each owner needs "
                f"exactly one (spec 2026-11-04 §3b)"
            )


PASS = Pass(
    "record_dispatch_registrations",
    record_dispatch_registrations,
    after=(After("bind_receivers", "a registration is a call matched by its owner"),),
)
