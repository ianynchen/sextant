"""Holds what the single_call engine's steps share within one run."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.call_facts import CallFacts, CarrierRules, FieldFacts
from sextant.application.resolve.values import cached_value_index


@dataclass(frozen=True)
class IdentityFacts:
    """What form 1's join reads, both loaded once per run rather than once per
    call site (the `field_facts` precedent).

    - `signatures` — every declared method's own signature, keyed by the FULL
      symbol, which is what a call site's `caller` holds. The declared type of
      the argument handed over lives here and nowhere else: the call's own
      `target.descriptor` is the ERASED one every such API declares
      (`(Ljava/lang/Object;)…`), so it names no payload at all.
    - `annotations` — every annotation's arguments, keyed by its target's BARE
      descriptor and its own fqn, because a signature's type reference carries
      no module coordinates while an annotation target does (D00 §5a).
    """

    signatures: dict[str, dict[str, Any]]
    annotations: dict[tuple[str, str], dict[str, Any]]


@dataclass
class SingleCallRun:
    """The state one run of the engine keeps across the call sites it reads: the tables read
    once from the catalog and the workspace, the walk's index once it is built, and the
    rows the run derives. Built by `tables.start_run`, read by every step of the loop."""

    workspace: Workspace
    catalog: Catalog
    owners: tuple[str, ...]
    methods: list[dict[str, Any]]
    client_base: Mapping[str, Any] | None
    address_separator: str | None
    default_address: dict[str, Any] | None
    record_wrapper_args: dict[str, list[tuple[str | None, int, int | str]]]
    carrier_rules: CarrierRules
    supertypes: dict[str, dict[str, Any]]
    field_sources: FieldFacts | None
    caller_parameters: dict[str, tuple[dict[str, Any], ...]]
    call_sites: list[dict[str, Any]]
    by_caller: dict[str, list[dict[str, Any]]]
    bare_callers: dict[str, set[str]]
    identity_facts: IdentityFacts | None
    referenced: list[str]
    configured_addresses: dict[str, dict[str, Any] | None]
    rows: list[dict[str, Any]]
    metadata: list[dict[str, Any]]
    seen: dict[tuple[str, str, str, str, str | None, str | None], dict[str, Any]]
    inherited: set[tuple[str, str]]
    bound_owner: dict[int, str]
    unowned_paths: frozenset[int]
    branched_paths: frozenset[int]
    positions: list[int]
    # The walk's index, built on the FIRST `channel_via` row that reaches it and not
    # before (Task 7's own measurement): building it eagerly charges every module that
    # declares none of the framework — 0.16s on `mall-admin` — and most catalogs on most
    # modules never take that branch. Named `values` because `index` in `start_run` is already
    # the call-site index this engine has always had.
    values: ValueIndex | None = None

    def value_index(self) -> ValueIndex:
        """The walk's index, built by the first step that asks for it in this run."""
        if self.values is None:
            # Shared across the whole resolve (`cached_value_index`), not built
            # per catalog. See the note in `interface_implementation`.
            self.values = cached_value_index(
                self.workspace,
                self.catalog.not_hand_offs,
                self.catalog.hand_off_effects,
                self.catalog.bean_models,
                self.catalog.value_annotations,
                returns_arguments=self.catalog.returns_arguments,
            )
        return self.values


@dataclass(frozen=True)
class Matched:
    """One call site matched to the catalog row it calls, with what the call's arguments
    write: what every later step of the loop reads of it."""

    position: int
    site: dict[str, Any]
    arguments: list[dict[str, Any]]
    method: dict[str, Any]
    verbless: bool
    verb: str | None
    caller: str
    facts: CallFacts
    url_argument: dict[str, Any] | None
    body_argument: dict[str, Any] | None
    body_declared: bool
    configured: bool
    address_declared: bool


class Destinations(NamedTuple):
    """Where one matched call sends its payload: one tuple per destination, as the form of
    address its catalog row declares reads them, and the declared payload type the identity
    rule read, where it read one."""

    destinations: Sequence[tuple[str | None, str | None, str]]
    # **The verb per destination, where the walk answered it** (spec 2026-10-21 merged
    # values, measured on `apollo-portal`): the wrapper's `exchange(parseHost + path,
    # method, …)` takes its VERB as a parameter too, and `verb_declared_at` reads the argument
    # verbatim, so 51 of its 61 walked rows carried a path and no verb. The walk resolves
    # every slot of a site per binding, so the verb's answer is already in the same
    # binding as the path's — read from there, it is the enum literal the wrapper's own
    # `post()`/`put()`/`delete()` handed in, on the same calling path as the path. None
    # here means `engine._mint` mints `(verb, destination)` pairs as it always has.
    walked_pairs: list[tuple[str | None, tuple[str | None, str | None, str]]] | None = None
    # Whether each walked pair's path was read inexactly (rule 9), in `walked_pairs`' order.
    walked_inexact: Sequence[bool] = ()
    identity_type: str | None = None
