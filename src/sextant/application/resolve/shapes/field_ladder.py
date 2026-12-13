"""Climbs a field read to the configuration expression behind it."""

from typing import Any

from sextant.application.resolve.shapes.call_facts import (
    _ANNOTATION_VALUE_ARG,
    _PARAMETER_KIND,
    CallFacts,
    FieldFacts,
    parameter_index,
    sites_of,
)
from sextant.domain.config_keys import _PLACEHOLDER, normalize_key
from sextant.domain.symbols import bare_descriptor, member_name, method_name, owner_of


def address_argument(
    argument: dict[str, Any] | None,
    facts: FieldFacts | None,
    workspace_types: CallFacts,
    caller: str | None = None,
) -> dict[str, Any] | None:
    """The argument a `base`/`url`/`channel` capture should be READ as: the
    argument itself, unless the field ladder could name the configuration
    expression behind it, in which case the synthetic string literal that
    expression spells (2F design §4). Everything downstream — CP-2's split,
    the verbless rules, dedup, `_capture_resolved` — then behaves for a
    resolved field exactly as it does for a url written as a literal, which
    is the whole point of returning an expression from every rung.

    `caller` is the symbol of the declaration making this call, needed only by
    the parameter rung below; omitting it leaves that rung silent and every
    other one exactly as it was."""
    expression = field_expression(argument, facts, workspace_types, caller)
    if expression is None:
        return argument
    return {"kind": "string", "value": expression}


def field_expression(
    argument: dict[str, Any] | None,
    facts: FieldFacts | None,
    workspace_types: CallFacts,
    caller: str | None = None,
) -> str | None:
    """2F design §4's four-rung ladder, in order, for an address argument the
    scanner read as a field (or as the result of a property getter):

    1. the field's own `value_annotation` expression, verbatim;
    2. the constructor parameter the field was assigned from (D00 §5's
       `field_write`) and ITS own `value_annotation` expression;
    2a. the enclosing declaration's OWN parameter, where the address argument
       is that parameter passed straight through (D00 §5's `parameter` kind),
       and ITS own `value_annotation` expression. Rung 2's terminal read,
       reached without the field: an injected value assigned to a field and an
       injected value handed straight to a configuring call are the same
       declaration, and only the second carries no `field_write` to follow.
       Bare parameter references only — `parameter_index`'s own soundness
       rule;
    3. a `properties_annotation` prefix plus the relaxed-bound property name —
       either the field's own name, where the address argument reads a
       properties field directly, or the name a zero-argument getter binds to,
       where the argument is that getter's own result (Task 6 checkpoint F-1:
       the realistic idiom is an injected properties bean read through its
       accessor, so the rung follows the D02 §2h one-hop precedent from the
       argument's `source` to the call site that produced it, within this same
       caller's own sites);
    4. nothing matches — None, and the argument stays exactly what it was.

    None too whenever the catalog declared no `field_sources` at all, which is
    what keeps every pre-2F catalog's rows byte-identical."""
    if facts is None or argument is None:
        return None
    kind = argument.get("kind")
    if kind == "field":
        symbol = argument.get("symbol")
        if symbol is None:
            return None
        field = bare_descriptor(str(symbol))
        return (
            facts.value_expressions.get(field)
            or _constructor_expression(field, facts)
            or _properties_field_expression(field, facts)
        )
    if kind == "unresolved":
        return _properties_getter_expression(argument, facts, workspace_types)
    if kind == _PARAMETER_KIND:
        return _parameter_expression(argument, facts, caller)
    return None


def _parameter_expression(
    argument: dict[str, Any], facts: FieldFacts, caller: str | None
) -> str | None:
    """Rung 2a: the address argument IS the enclosing declaration's parameter
    N, and that parameter carries the expression on its own annotation — the
    very read rung 2 ends with, minus the `field_write` hop that gets there.

    None without a `caller`, and none where the declaration is not one this
    module scanned: a parameter's annotations live inside its declaration's
    signature and nowhere else (Task 6 checkpoint (3)), so a call whose caller
    left the fact stream names an expression nothing here can see."""
    index = parameter_index(argument)
    if index is None or caller is None:
        return None
    parameters = facts.declared_parameters.get(caller, [])
    if index >= len(parameters):
        return None
    for use in parameters[index].get("annotations") or []:
        if use.get("annotation") != facts.sources.value_annotation:
            continue
        expression = (use.get("args") or {}).get(_ANNOTATION_VALUE_ARG)
        if isinstance(expression, str):
            return expression
    return None


def _constructor_expression(field: str, facts: FieldFacts) -> str | None:
    """Rung 2: the field was assigned straight from constructor parameter N
    (D00 §5's `field_write`), and that parameter carries the expression.

    **Only a write a CONSTRUCTOR made lends its parameter's annotation** (`OI-214`).
    Since 2026-10-18 a field's writer may be any method, and since 2026-10-26 a static
    one: `static void setHost(String h) { Client.host = h; }` writes `host` from the
    SETTER's parameter 0, and lending the annotation on a constructor's parameter 0
    beside it published that constructor's `${…}` as the address at `resolved`. The
    fact names its writer (`written_by`), so the writing constructor's own parameter
    list is read, and a write by anything else lends nothing. A fact older than
    `written_by` was a constructor's by construction — the extractor reported nothing
    else then — and still names no constructor, so every one the owning type declares
    is tried in symbol order, as before. The first answer wins — deterministic
    (NFR-1), and silent rather than a guess where none does."""
    owner = owner_of(field)
    if owner is None:
        return None
    for writer, index in facts.written_from_parameter.get(field, []):
        if writer is None:
            candidates = facts.constructor_parameters.get(owner, [])
        elif method_name(bare_descriptor(writer)) == "<init>":
            candidates = [facts.declared_parameters.get(writer, [])]
        else:
            continue
        for parameters in candidates:
            if index >= len(parameters):
                continue
            for use in parameters[index].get("annotations") or []:
                if use.get("annotation") != facts.sources.value_annotation:
                    continue
                expression = (use.get("args") or {}).get(_ANNOTATION_VALUE_ARG)
                if isinstance(expression, str):
                    return expression
    return None


def _properties_field_expression(field: str, facts: FieldFacts) -> str | None:
    """Rung 3, the direct form: the address argument reads a field of a type
    the `properties_annotation` binds to a prefix, so the key is that prefix
    and the field's own declared name."""
    owner = owner_of(field)
    prefix = facts.prefixes.get(owner) if owner is not None else None
    if prefix is None:
        return None
    return _placeholder(prefix, member_name(field))


def _properties_getter_expression(
    argument: dict[str, Any], facts: FieldFacts, workspace_types: CallFacts
) -> str | None:
    """Rung 3, the getter form (Task 6 checkpoint F-1): the address argument
    is the RESULT of a zero-argument call — `baseUrl(properties.getUrl())` —
    so the one hop D02 §2h already sanctions follows `source` to the call site
    that produced it, within this same caller's own sites (value ids are
    meaningless across methods, D00 §5). Where that call's own owner is a type
    bound to a prefix, the key is that prefix plus the property the accessor
    names.

    Zero-argument only: an accessor takes none, and a call that does is not
    reading a property, whatever it is named."""
    source = argument.get("source")
    if source is None:
        return None
    site = next(
        (
            candidate
            for candidate in sites_of(argument, workspace_types)
            if candidate.get("result") == source and not (candidate.get("arguments") or [])
        ),
        None,
    )
    if site is None:
        return None
    owner = str(site["owner"])
    prefix = facts.prefixes.get(owner)
    if prefix is None:
        return None
    return _placeholder(prefix, _bound_property(str(site["name"]), owner, facts))


def _bound_property(accessor: str, owner: str, facts: FieldFacts) -> str:
    """The property name an accessor binds to: its own name with a declared
    getter prefix removed, matched against the owning type's DECLARED field
    names through the catalog's own relaxed-binding rule (`resolve/config.py`'s
    `normalize_key`, the very function §2i's `${...}` lookups use — reused,
    never a second copy of the same grammar), so the expression carries the
    spelling the configuration key itself is written in. The de-prefixed name
    stands on its own where the type declares no matching field: an accessor
    is evidence of a property either way, and a key spelled from it is a
    better answer than none.

    Relaxed UNCONDITIONALLY, never gated on the model's own `key_matching`
    (fix round 1, recorded rather than left implicit): that setting lives on
    the framework family's `config_model`, declared on the FAMILY's base
    catalog, and this ladder is only ever handed a CLIENT catalog, which
    cannot see it — the same constraint that makes `_PLACEHOLDER` above a
    written constant. The cost is bounded and one-directional: relaxing only
    ever finds a declared field an exact comparison would have missed, and
    where nothing matches the answer is the de-prefixed name either way, so
    an `exact` family gets a key it could equally have spelled itself."""
    name = _without_getter_prefix(accessor, facts.sources.getter_prefixes)
    normalized = normalize_key(name)
    for declared in facts.declared_fields.get(owner, []):
        if normalize_key(declared) == normalized:
            return declared
    return name


def _without_getter_prefix(accessor: str, prefixes: tuple[str, ...]) -> str:
    """An accessor name with the first declared prefix it carries removed, its
    now-leading character lowercased (`getUrl` → `url`) — the accessor-naming
    convention completed, with the prefixes themselves arriving as catalog
    data so no language's own spelling of them enters this module. Returned
    unchanged where it carries none: not every ecosystem prefixes accessors."""
    for prefix in prefixes:
        if accessor.startswith(prefix) and len(accessor) > len(prefix):
            rest = accessor[len(prefix) :]
            return rest[0].lower() + rest[1:]
    return accessor


def _placeholder(prefix: str, name: str) -> str:
    """The D01 placeholder expression one configuration key reads as — rung
    3's synthesised answer, so that EVERY rung yields an expression and
    everything downstream stays uniform (plan Task 8 Step 1's ruling)."""
    open_, close = _PLACEHOLDER
    return f"{open_}{prefix}.{name}{close}"
