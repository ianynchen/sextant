"""Lists every route by which a class comes to exist, with its conditions."""

from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.beans import declared_beans
from sextant.application.resolve.base.conditions import enclosing_type_of
from sextant.application.resolve.passes.route_facts import (
    assignable,
    created_from,
    delegates,
    effective_index,
    registered_interfaces,
)
from sextant.application.resolve.rules.condition_types import (
    CLASS,
    CONFIGURATION,
    CONSTRUCTED,
    FACTORY,
    OTHER,
    PRESENCE,
    PROXY,
    ConditionModel,
    Registration,
    Route,
)
from sextant.domain.symbols import (
    bare_descriptor,
    is_type_descriptor,
    short_class_name,
    type_descriptor,
)


def _models(model: dict[str, Any]) -> dict[str, ConditionModel]:
    """Every `conditions` entry of one bean model, keyed by the annotation's bare symbol.
    The loader has already refused a malformed block, naming the model's file and requiring
    a `by:` probe, because a rule nobody measured is a guess
    (`bean_model_check.check_bean_model`)."""
    models: dict[str, ConditionModel] = {}
    for kind, entry in model["conditions"].items():
        if kind == OTHER:
            # The conditions this analysis NAMES and does not evaluate (spec §4): each is
            # code, not configuration — a `Condition` class, a bean's presence, a SpEL
            # expression — and a verdict would be a guess. One model per annotation, so
            # a row is written verbatim with `holds = unresolved` in every environment,
            # rather than the bean reading as unconditional.
            names = entry["annotations"]
            for name in names:
                symbol = type_descriptor(str(name))
                models[symbol] = ConditionModel(kind=OTHER, annotation=symbol, members={})
            continue
        symbol = type_descriptor(entry["annotation"])
        models[symbol] = ConditionModel(kind=kind, annotation=symbol, members=dict(entry))
    # The bean-presence conditions (spec §2c), each judged from the module's own beans by
    # `presence_verdicts` — `mode` says which of the two (CP-44 row 2: `isAnyMatched` for
    # `missing`, `isAllMatched` for `present`).
    presence = model.get("presence") or {}
    for mode in ("missing", "present"):
        if presence.get(mode):
            symbol = type_descriptor(str(presence[mode]))
            models[symbol] = ConditionModel(
                kind=PRESENCE, annotation=symbol, members={**presence, "mode": mode}
            )
    return models


def class_routes_of(
    workspace: Workspace,
    model: dict[str, Any],
    index: dict[str, list[tuple[str, dict[str, Any]]]],
    constructed: dict[str, list[str]],
    created: dict[str, list[str]],
    ancestors: dict[str, list[str]],
) -> tuple[dict[str, list[Route]], list[Registration]]:
    """Every class with a route, mapped to all of its routes — conditional or not, since an
    unconditional second route decides where it exists (the caller keeps those with at least
    one CONDITIONAL route, and reads the rest for which classes are beans at all) — and every
    bean definition of the module, conditional or not, for the bean-presence search."""
    conditions = _models(model)
    naming = {
        type_descriptor(str(name)): str(attr)
        for name, attr in (model.get("stereotype_name_attrs") or {}).items()
    }
    stereotypes = {type_descriptor(str(name)) for name in model.get("stereotypes", ())}
    if model.get("configuration_annotation"):
        stereotypes.add(type_descriptor(str(model["configuration_annotation"])))
    annotation_types = {str(row["symbol"]) for row in workspace.query("interface_symbols")}
    # That set holds plain interfaces beside annotation types (`interface_symbols`). Only an
    # annotation type composes; an interface carrying a composed annotation is its USER — the
    # one an interface registration (CP-46) reads.
    interfaces = [str(row["symbol"]) for row in workspace.query("interface_declarations")]
    raw = index
    interface_registrations = list(model.get("interface_registrations") or ())
    # The annotations an interface registration reads, so a composed one counts as for classes.
    registration_marks = {
        type_descriptor(str(entry[key]))
        for entry in interface_registrations
        for key in ("annotation", "excluded_by")
        if entry.get(key)
    }
    index = effective_index(
        workspace,
        index,
        annotation_types - set(interfaces),
        {*stereotypes, *conditions, *registration_marks},
    )

    def conditions_on(target: str | None, bean_kind: str) -> list[tuple[str, ConditionModel, Any]]:
        return [
            (bean_kind, conditions[bare_descriptor(descriptor)], args)
            for descriptor, args in index.get(target or "", ())
            if bare_descriptor(descriptor) in conditions
        ]

    # The annotations each type carries, bare — what an `annotation` criterion asks of the
    # type a bean is matched by.
    annotated = {
        bare_descriptor(target): frozenset(bare_descriptor(descriptor) for descriptor, _ in uses)
        for target, uses in index.items()
        if is_type_descriptor(target)
    }
    routes: dict[str, list[Route]] = {}
    registrations: list[Registration] = []
    for target, uses in index.items():
        # An annotation or interface TYPE carrying a stereotype is a composed stereotype or a
        # type nothing instantiates — never a scanned bean itself.
        if target in annotation_types:
            continue
        if is_type_descriptor(target) and any(
            bare_descriptor(descriptor) in stereotypes for descriptor, _ in uses
        ):
            on_class = tuple(conditions_on(target, CLASS))
            routes.setdefault(target, []).append(Route(CLASS, None, on_class))
            registrations.append(
                Registration(
                    route=CLASS,
                    symbol=target,
                    owner=None,
                    registered=bare_descriptor(target),
                    name=_scanned_name(target, raw.get(target, ()), naming, conditions),
                    annotations=annotated.get(bare_descriptor(target), frozenset()),
                    conditions=tuple((target, found, args) for _, found, args in on_class),
                )
            )
    # An INTERFACE the framework registers and implements at run time (CP-46) is a route like
    # a scanned class's: the scanner evaluates the interface's own conditions (row 6).
    for interface in registered_interfaces(
        interfaces, interface_registrations, annotated, ancestors
    ):
        on_interface = tuple(conditions_on(interface, PROXY))
        routes.setdefault(interface, []).append(Route(PROXY, None, on_interface))
        registrations.append(
            Registration(
                route=PROXY,
                symbol=interface,
                owner=None,
                registered=bare_descriptor(interface),
                # The name the framework gives its implementation was not measured.
                name=None,
                annotations=annotated.get(bare_descriptor(interface), frozenset()),
                conditions=tuple((interface, found, args) for _, found, args in on_interface),
            )
        )
    factories = declared_beans(workspace, model).by_method
    for declared in sorted(factories):
        bean = factories[declared]
        owner = enclosing_type_of(declared)
        registrations.append(
            Registration(
                route=FACTORY,
                symbol=declared,
                owner=owner,
                registered=bean.erased_return,
                name=bean.name,
                annotations=annotated.get(bean.erased_return or "", frozenset()),
                conditions=(
                    *(
                        (declared, found, args)
                        for _, found, args in conditions_on(declared, FACTORY)
                    ),
                    *(
                        (owner or "", found, args)
                        for _, found, args in conditions_on(owner, CONFIGURATION)
                    ),
                ),
            )
        )
    # A lambda body a factory creates is that factory's code (ruled 2026-10-22), so a `new`
    # in it is the factory's construction too — the creating factory answers for it.
    creator: dict[str, str] = {}
    for creating in sorted(factories):
        for body in created_from(creating, created):
            creator.setdefault(body, creating)

    def route_conditions_of(method: str) -> tuple[tuple[str, ConditionModel, Any], ...]:
        return (
            *conditions_on(method, FACTORY),
            *conditions_on(enclosing_type_of(method), CONFIGURATION),
        )

    for caller, classes in constructed.items():
        method = caller if caller in factories else creator.get(caller)
        factory = None if method is None else factories[method]
        for built in classes:
            if (
                method is not None
                and factory is not None
                and factory.erased_return is not None
                and assignable(bare_descriptor(built), factory.erased_return, ancestors)
            ):
                routes.setdefault(built, []).append(
                    Route(FACTORY, method, route_conditions_of(method))
                )
            elif method is None and not delegates(caller, built, ancestors):
                # A `new` outside every factory body (the ruling's "plain `new`"). One inside
                # a factory body — or a lambda it creates — that does not return it is a
                # helper of that bean, no route.
                routes.setdefault(built, []).append(Route(CONSTRUCTED, caller, ()))
    for body, creating in creator.items():
        routes.setdefault(body, []).append(Route(FACTORY, creating, route_conditions_of(creating)))
    # Which classes each definition registers, read off the routes just built.
    registers: dict[str, set[str]] = {}
    for registered_class, found in routes.items():
        for route in found:
            if route.route in (CLASS, PROXY):
                registers.setdefault(registered_class, set()).add(registered_class)
            elif route.route == FACTORY and route.via is not None:
                registers.setdefault(route.via, set()).add(registered_class)
    registrations = [
        replace(registration, beans=frozenset(registers.get(registration.symbol, ())))
        for registration in registrations
    ]
    # A factory method's OWN body is that factory's code (ruled 2026-10-22), as the lambdas it
    # creates are: a row whose code symbol is the method itself — an inline adapter flow it
    # builds and returns — exists only where the factory registers. So each conditional
    # factory is written as a bean of its own, `via` itself, found by `symbol_beans`' own-symbol
    # rule. Added after `registers` so the method is no competitor of anything.
    for declared in sorted(factories):
        own = route_conditions_of(declared)
        if own:
            routes.setdefault(declared, []).append(Route(FACTORY, declared, own))
    return routes, registrations


def _scanned_name(
    target: str,
    uses: Iterable[tuple[str, dict[str, Any]]],
    naming: dict[str, str],
    conditions: dict[str, ConditionModel],
) -> str | None:
    """A scanned class's bean name (CP-44 row 6): the text its stereotype's naming attribute
    gives, else its short name (`short_class_name`) uncapitalised unless its first two
    characters are both upper case. A class that is a bean only through a COMPOSED stereotype
    and carries an argument on any annotation may be named by it (an `@AliasFor` this analysis
    does not read): None, the name not known."""
    direct = False
    composing = []
    for descriptor, args in uses:
        attribute = naming.get(bare_descriptor(descriptor))
        if attribute is None:
            if bare_descriptor(descriptor) not in conditions:
                composing.append(args)
            continue
        direct = True
        value = args.get(attribute)
        if isinstance(value, list):
            value = value[0] if value else None
        if isinstance(value, str) and value.strip():
            return value
    if not direct and any(composing):
        return None
    short = short_class_name(target)
    if len(short) > 1 and short[0].isupper() and short[1].isupper():
        return short
    return short[:1].lower() + short[1:]
