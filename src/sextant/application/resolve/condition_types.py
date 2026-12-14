"""Names the vocabulary every condition job shares."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

PROFILE = "profile"
PROPERTY = "property"
OTHER = "other"
PRESENCE = "presence"
HOLDS = "true"
FAILS = "false"
UNRESOLVED = "unresolved"
# `bean_kind`: where a condition on the bean was written (spec §2) — or, on a condition-less
# row, the route itself.
CLASS = "class"
FACTORY = "factory"
CONFIGURATION = "configuration"
# The route of a class constructed outside any factory method's body.
CONSTRUCTED = "constructed"
# The route of an INTERFACE the framework registers and implements at run time (CP-46): the
# bean is the interface, its implementation a proxy the framework generates.
PROXY = "proxy"


@dataclass(frozen=True)
class ConditionModel:
    """One `conditions` entry as a bean model declares it: the annotation (as the fact
    stream spells it, `org/springframework/context/annotation/Profile#`) and which members
    fill the structured expression."""

    kind: str
    annotation: str
    members: dict[str, Any]


@dataclass(frozen=True)
class ActiveProfiles:
    """The profiles active in one environment, as the container computes them (CP-45):
    `known` are active there; `unknown` are profiles whose activation there is the
    deployment's, each with why; `otherwise`, where a placeholder nothing fills supplies the
    list, is why every other profile is unknown there too."""

    known: frozenset[str]
    unknown: Mapping[str, str] = field(default_factory=dict)
    otherwise: str | None = None


@dataclass(frozen=True)
class _Route:
    """One way a class comes to exist at run time: scanned (`class`), returned by a factory
    method (`factory`, `via` the method), or constructed outside any factory body (`via` the
    method whose body runs the `new`). `conditions` are the (bean_kind, model, args) the
    container evaluates on that route — empty for an unconditional one."""

    route: str
    via: str | None
    conditions: tuple[tuple[str, ConditionModel, dict[str, Any]], ...]


@dataclass(frozen=True)
class _Registration:
    """One bean DEFINITION the container registers — a scanned class (`class`) or a factory
    method (`factory`), never a class merely constructed — as a bean-presence search sees it
    (CP-44 rows 2, 3, 6): the type it is matched by (the class, or the method's declared
    return type), its bean name (None where it is not known), the annotations of that type,
    and every condition the container evaluates on it as (holder, model, args), the holder
    being the class or method the annotation is on. `owner` is a factory's own class: a
    condition on that class is judged before the class's factory methods are read. `beans`
    are the module classes it registers — the class itself, or the classes a factory
    constructs and returns: two definitions sharing one never compete (ruled at review)."""

    route: str
    symbol: str
    owner: str | None
    registered: str | None
    name: str | None
    annotations: frozenset[str]
    conditions: tuple[tuple[str, ConditionModel, dict[str, Any]], ...]
    beans: frozenset[str] = frozenset()


@dataclass(frozen=True)
class _Presence:
    """One bean-presence condition, judged once per environment for every route it is on:
    the structured expression its rows carry and its verdict per environment."""

    expression: dict[str, Any]
    verdicts: dict[str, tuple[str, str, str]]
