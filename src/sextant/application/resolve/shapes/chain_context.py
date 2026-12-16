"""Defines the records one chain walk carries."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.beans import BeanTable
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.shapes.call_facts import CallFacts, FieldFacts
from sextant.application.resolve.shapes.chain_entries import JoinFilter
from sextant.application.resolve.values import Counting, Flow, HandOffs, Path


@dataclass(frozen=True)
class ChainEnd:
    """One executable chain's end, as the walk leaves it: the chain a consumer turns into
    rows (`engines/fluent/fan_out.py`'s `derive`)."""

    caller: str  # the method symbol the chain is in
    root: Mapping[str, Any]  # the root call site
    terminal: Mapping[str, Any] | None  # the terminal site reached, if any
    captures: Mapping[str, Any]  # folded, as fluent's `fold_captures` leaves them
    # Every call that executes the terminal's built value (`_executing_calls`), in this method
    # or across returns and parameters — empty for a terminal no execute-join declares. Several
    # consumers are still ONE value: every end of the chain lists them all.
    consumers: tuple[Mapping[str, Any], ...]
    # The path the walk back from a rootless terminal took to its root (`_walk_back`,
    # ruling 5, spec 2026-10-30), for reading the captures on that path alone: each caller
    # of a shared helper reads its own arguments. None for a chain walked from its root.
    path: Path | None = None
    # The walk back reached the root on a path it cannot call exact (spec 2026-11-02 rule 9: a
    # side of a split no fact proves, or two or more splits on the path), or did not reach it at
    # all past the path cap: the row is kept, no surer than `partial` (rule 4: never dropped).
    inexact: bool = False
    # The call that sends the request this end was decided at (`_sends`): each executing call in
    # the chain's own method gives ends of its own (M9, ruled by the user 2026-11-05). None where
    # the end was decided at the method's exit.
    sent_at: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class ChainContext:
    """Everything one caller's walk shares across every root and every step
    reached from it — grouped so the recursive walker's own signature stays
    just the two things that change per row: the row itself and the captures
    folded so far."""

    caller: str
    sites: list[dict[str, Any]]
    by_receiver: dict[Any, list[dict[str, Any]]]
    steps: list[dict[str, Any]]
    terminal_names: set[str]
    via_argument_names: dict[str, JoinFilter | None]
    # Ruling 4 (spec 2026-10-30): the terminals written `{method, returns_receiver: true}`,
    # which return the object they were called on and so configure it (`configures`).
    receiver_terminals: list[dict[str, Any]]
    # The executing calls the value walk pairs with a terminal site, by that site's
    # `(caller, ordinal)` (`joined_through_values`) — the module's, not this caller's.
    joined: Mapping[tuple[str, int], tuple[dict[str, Any], ...]]
    # The executing calls the value walk pairs with a terminal site only by identity, its window
    # not read (`escapes`, `cycle`; `joined_through_values`): read only where nothing else
    # executes the terminal (`_executing_calls`), and then its rows are no surer than `partial`.
    identified: Mapping[tuple[str, int], tuple[dict[str, Any], ...]]
    # For a terminal site and an executing call in another method the value walk pairs with it,
    # by both `(caller, ordinal)`s: the ordinals of the calls in the terminal's method that hand
    # the value on toward that executing call, None for a way out by a return
    # (`joined_through_values`). Read by `_sends`.
    handed_toward: Mapping[tuple[tuple[str, int], tuple[str, int]], tuple[int | None, ...]]
    catalog: Catalog
    facts: CallFacts
    # The field ladder's facts, read by the bean hop (`_literal_of`) alone — None for a
    # catalog spelling no `bean_via`, whose walk never reads an address.
    field_sources: FieldFacts | None
    # Every caller's own call sites, so a chain can follow a `lambda`-kind argument into
    # the synthetic method that IS that lambda (`OI-73`). Chain reconstruction stays
    # within-method — the lambda body is walked as its own chain, not spliced into this
    # one — and only its captures come back.
    by_caller: dict[str, list[dict[str, Any]]]
    # Spec 2026-09-21 §3c: the module's method symbols by bare descriptor, what a
    # captured `handler` lambda's body name is joined to — empty for a catalog declaring
    # no `handler` capture, which never reads it.
    method_symbols: dict[str, str]
    # §5's rule for an unknown member of a flow definition: the owners
    # `undeclared_steps` names (SCIP form), and the fields a call on one of them that
    # matches no declared step poisons. Both empty for a catalog declaring none.
    undeclared_owners: tuple[str, ...]
    undeclared_poisons: tuple[str, ...]
    # Spec 2026-09-21 §3a/§4: the module's declared beans under the catalog's
    # model — None for a catalog spelling no `bean_via`, and None again in the
    # collecting context that walks a referenced bean's own chain, which is
    # how a `bean_via` met there is not followed (one hop).
    beans: BeanTable | None
    # §4's `beans:` — the roots a referenced bean's chain may start from.
    bean_roots: list[dict[str, Any]]
    # The catalog's roots, for the continuation's prefix (`prefix_captures`):
    # the flow's own source is a root the sink chain arrives at backward.
    roots: list[dict[str, Any]]
    # Every declared method's parameters (`declared_parameters_of`), so a
    # referenced bean's own method gets its `CallFacts` exactly as the caller
    # got its own; `facts.caller_parameters` is this caller's slice of it.
    all_parameters: dict[str, tuple[dict[str, Any], ...]]
    # §4's `method_annotation`: every annotation by target, or empty where no
    # root declares the word.
    annotations: dict[str, list[tuple[str, dict[str, Any]]]]
    # Where the deriving walk records each executable chain's end, for `chain_ends` to
    # yield.
    ends: list["ChainEnd"]
    # The root call site the chain being walked started from — set per root by
    # `chain_ends`, and empty on the per-caller context no chain is walked from.
    root: Mapping[str, Any] = MappingProxyType({})
    # Where a walk records each chain END's captures instead of deriving a row
    # — the collecting context `_bean_chain_capture` builds. None on the
    # deriving walk.
    collect: list[dict[str, Any]] | None = None
    # The workspace and the walk's index, for the hop ladders (Task 9). The index is built
    # ONCE PER RUN and only where this catalog declares a hop at all — not lazily per
    # caller, because this dataclass is frozen and a per-caller rebuild would pay
    # `value_index`'s fold for every method rather than for every module. A catalog
    # declaring no `channel_via`/`url_via` anywhere gets `None` and never builds it, which
    # is the same not-charging-the-innocent rule Task 7 measured at 0.16s on `mall-admin`.
    workspace: "Workspace | None" = None
    values: "ValueIndex | None" = None
    # The terminal sites a walk has reached, by `(caller, ordinal)`: what the walk back from
    # a rootless terminal skips (`_walk_back`). One set per `chain_ends` run, shared by
    # every caller's context.
    reached: set[tuple[str, int]] | None = None
    # The path a chain walked back across methods took (`ChainEnd.path`); None on a chain
    # walked from its root.
    path: Path | None = None
    # Rule 9's split and proof, the value walk's own (`splits.Flow`), one per run.
    flow: Flow | None = None
    # Which splits count for the caller's rows (`chain_ends`' `published`); None, every one.
    counting: Counting = None
    # `ChainEnd.inexact`: the walk back reached this chain on an inexact path.
    inexact: bool = False
    # Rules 1 and 2 in the forward walk (review 3 re-review 2, C-2): what the value walk reads a
    # hand-off of the chain's value to do (`values.HandOffs`), one per run; each method's own
    # context, for folding a call a hand-off's body makes (`chain_ends`' `context_of`); and
    # every part a step of the catalog can set, which a hand-off into code we do not have
    # leaves unknown.
    hand_offs: HandOffs | None = None
    context_of: Callable[[str], "ChainContext"] | None = None
    step_parts: frozenset[str] = frozenset()
    # `chain_ends`' `pairs_every_send`: one end per path of a chain, never one per send.
    pairs_every_send: bool = False
