"""The chain walk (D02 §2's `fluent` style), apart from what any chain becomes.

No single call carries the declaration here — the request is assembled
across several calls on a builder, so the derivation is a walk over one
caller's own `call_sites`, following each `result → receiver` link (D00 §5).
`matches` names `roots` (an owner+method pair that starts a chain, seeding
literal captures such as the verb), `steps` (a method name, owner-free by
default, whose captures fold into the running chain wherever it is reached,
last wins — an optional `owner` narrows a step to one type, needed only
where a library reuses a method name for two different roles on two
different types), and `terminal` (the method names — or, for the OkHttp
join, a `{method, terminal_via_argument}` entry, `true` or an `{owner,
method}` mapping that narrows the join, each half one name or a list —
that make a chain executable). A root or step capturing `url` may also
declare `url_via`, `channel_via`'s linked-call ladder applied to the
address (`_url_argument`): the JDK client's `uri(URI.create("…"))` hands
the step no string, and the address lives on `URI.create`'s own argument.

`terminal` marks *executability*, not the walk's end: captures keep folding
past it, exactly as a real WebClient chain's `bodyToMono` follows `retrieve`.
The walk only stops, and derives one endpoint per path that ever reached a
terminal, once no further row's `receiver` matches the current row's own
chain key — a constructor row's key is its `receiver` (its `result` is void,
checkpoint ruling CP-3), every other row's key is its own `result`. A chain
that never reaches a terminal derives nothing (D02 §4's "the true answer").

The same link is followed BACKWARD once, from each root, to fold whatever
the chain already captured before it (2F design §4): a builder states its
base address before the call that carries the verb, so a forward-only walk
could never see it.

**This module walks; it does not derive** (Quartz spec 2026-10-28 §3d). It yields each
executable chain's end — its caller, its root site, the terminal it reached and the
captures folded along the way — and what an end becomes is its consumer's business:
`engines/fluent.py` turns one into endpoint rows. Moved out of that engine whole, with no
change in behaviour, so a second consumer can read the same walk.
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.beans import (
    UNREAD,
    BeanRef,
    BeanTable,
    Unresolved,
    bean_table,
    injected_bean,
    known_channels,
)
from sextant.application.resolve.conditions import annotation_index
from sextant.application.resolve.dispatch import Dispatch, dispatch_of
from sextant.application.resolve.shapes.arguments import (
    _CAPTURED_AT,
    CallFacts,
    FieldFacts,
    _address_read,
    _arg_at,
    _string_value,
    _walked_channels,
    bound_call_site_index,
    channels_of,
    declared_parameters_of,
    field_facts,
    supertypes_of,
    valid_via_arity,
)
from sextant.application.resolve.shapes.class_paths import class_label_rules
from sextant.application.resolve.shapes.rooting import (
    _catalog_symbol,
    catalog_symbols,
    router_object_of,
)
from sextant.application.resolve.value_index import (
    UNPACKED_SLOT,
    ValueIndex,
    argument_slot,
    object_of,
)
from sextant.application.resolve.value_walk.index_build import cached_value_index
from sextant.application.resolve.value_walk.paths import Path, read_through_hand_off
from sextant.application.resolve.value_walk.rows import argument_reference
from sextant.application.resolve.value_walk.splits import Flow, counts_split, inexact, split_sites
from sextant.application.resolve.value_walk.terms import (
    CYCLE,
    ESCAPES,
    EXTERNAL,
    NON_ENUMERABLE,
    NOT_READABLE,
    RECEIVER,
    Counting,
    Producer,
)
from sextant.application.resolve.values import HandOffs, producer_paths, producers_of
from sextant.domain.symbols import (
    bare_descriptor,
    method_descriptor,
    parameter_types,
    returned_type,
)

# The capture fields whose declared value is an `argN` reference into
# the matched call site's own arguments, rather than a literal already known
# from the catalog (`http_method`, `response_is`). `channel` (Task 12,
# 2E-prep) is `url`'s destination-shaped counterpart, exactly as
# `single_call`'s own `channel_arg` is `url_arg`'s — never split into a peer
# (D02 §2's `fluent` style), and resolved through the SAME literal-first,
# `channel_via`-fallback ladder `single_call`/`interface_implementation`
# already use, rather than `url_of`'s CP-2 split. `base` (2F design §4) is
# the other half of ONE address: a builder's own base address, composed with
# the `url` capture at derive time rather than read as an address of its own.
# `host` and `port` (Vert.x spec 2026-10-30 §3d) are the authority's two parts where a call
# names them apart from its path (`client.get(8080, "inventory", "/stock")`), composed with
# `url` at derive time into one peer, `host` or `host:port`. `dependencies` (plan 2026-11-08 N6)
# is the recipes a route's framework runs before its handler, read for their parameters.
_ARGUMENT_FIELDS = (
    "url",
    "base",
    "body",
    "response",
    "channel",
    "host",
    "port",
    "options",
    "dependencies",
)

# Every other capture field a catalog may spell EITHER as its own literal or
# as an `argN` reference, and the value itself says which (`_reads_an_argument`).
# `http_method` was the first (`A-C2`, principles sweep §3.2), because the
# framework itself offers both spellings: OkHttp names the verb in the method
# (`.post(body)`) AND takes it as an argument (`.method(verb, body)`), so a
# grammar that could read only the first left the second as an unmatched step,
# passing through uncaptured while the root's own `http_method: GET` default
# stood at `resolved`/`compiler` — a verb no evidence supports. The
# registration words (spec 2026-09-21 §4) made it the rule rather than the
# exception: `handler` is `argN` or the literal `none`, and the halves a
# `compose:` joins are fields the catalog itself names (`exchange: arg0`), so
# no fixed list could hold them. Kept apart from `_ARGUMENT_FIELDS` rather than
# folded into it because those five are argument positions ALWAYS, which is
# what `_validate_captures` refuses a non-`argN` value for; a verb literal is
# the ordinary case elsewhere and must keep loading.
#
# The two consumer-side captures of a registration chain (spec 2026-09-21 §2,
# §4), each with the one literal spelling it admits beside `argN`: `handler`
# takes `none` — a `discard` step's TRUE answer, a registration that hands its
# messages to nobody (§5) — and `channel_link` takes `{bean_via: argN}`, the
# channel named through a bean reference rather than a string, which the bean
# fold (§3a) reads. Neither is an address field: `_validate_captures` checks
# each against exactly these two shapes.
_HANDLER_NONE = "none"
_BEAN_VIA = "bean_via"
# The two consumer-side channel captures that name a channel rather than an
# address: `channel_link` — the channel this registration FEEDS (§3b) — and
# `channel_source` — the channel a flow CONSUMES (`from("ch")`, §5; fix round
# 1, finding 4). Each reads `argN` or `{bean_via: argN}` (the bean's name).
_CHANNEL_NAME_FIELDS = ("channel_link", "channel_source")
# Spec 2026-09-21 §4's `poisons:` — the value a poisoned capture holds from
# the poisoning step to the chain's end. The SAME shape as `_UNRESOLVED_ARGUMENT`
# below, so every reader answers it the same way (path NULL, `unresolved`,
# no handler), but a DISTINCT object, because the two are overwritten
# differently: a guard's poison is a step's own read failure, and a later
# step that reads the field lifts it (`_step_captures`' own docstring walks
# that case); a catalog poison is a statement about the CHAIN — a `divert`
# step means the message may leave the linear flow, so a `handle` after it is
# not certainly what receives it (§5, §0b A5) — and stays for the rest of the
# walk, which `_fold` enforces by identity.
_POISONED = MappingProxyType({"kind": "unresolved", "reason": "poisoned"})

# Two more reserved keys inside `captures`, the `_COLLECTED` precedent: a root's
# own `direction:` override and its `compose:` declaration ride with the chain
# they start, because `_derive` reads them where it reads the captures and the
# walk already copies `captures` per branch.
_DIRECTION = "\x00direction"
_COMPOSE = "\x00compose"
# Two more (spec 2026-09-21 §5): the consumer a root's `via_argument_of …
# continue: true` names, riding with the chain so its end — wherever the
# value is handed on — can find that consumer (`_continuations`); and the
# `channel_link` value the chain's `handler` was captured AFTER — present
# exactly when a link step of ANY readability preceded the handler, holding
# that link's value as it stood then — which is what makes that handler a
# READER of the linked channel rather than the wire's (or the source's) own
# consumer (`_derive`'s `read_by` edge). The VALUE, not a flag, and never
# reset by a later link (residual fix, 2026-09-21): a link after the handler
# overwrites `channel_link` but not what the handler read, so
# `.channel("b").handle(h).channel("c")` keeps `b` here while `channel_link`
# holds `c`. An unreadable value here (a poisoned spec form, a read failure)
# says the handler reads a channel nobody can name — no edge, and never the
# source or the wire in its place.
_CONTINUE = "\x00continue"
# The methods a decorator on a root's handler states (`matches.annotations`, `{fqn, method}` or
# `{fqn, method_from}`, the `spring-mvc.yml` words; D02 §2's `fluent` style): the entries ride
# with the chain under this key, each owner a symbol tuple.
NARROWED_BY = "\x00narrowed_by"
# The framework class a root's handler answers by the names of its methods below
# (`matches.supertype`, the `jakarta-servlet.yml` word; D02 §2's `fluent` style): the rule
# (`HandlerClass`) rides with the chain under this key.
HANDLER_THROUGH = "\x00handler_through"
# A root whose `url` capture names a class, not a text (`class_path`, approved 2026-11-30):
# `(template, case)`, the path the class stands for, read by the engine (`fluent._class_path`).
CLASS_PATH = "\x00class_path"
_READS_LINK = "\x00reads_link"
# The handler a `channel_link` was captured AFTER (fix round 1, finding 3) —
# present exactly when the link sits after a handler step, holding that
# handler's argument: the link is then that handler's output channel
# (`sends_to`), and the row's handler is that handler, whatever a later
# `handle` after the link captured (a reader of the channel, `_READS_LINK`).
_LINK_SENDER = "\x00link_sender"
# F5 §6.2 (W29). Where a chain's collected metadata entries ride while it is walked.
# A reserved key inside `captures` rather than a second parameter threaded through
# `_walk`: the walk already copies `captures` per branch, which is exactly the per-branch
# independence these need, and a parallel structure would have to reimplement it.
_COLLECTED = "\x00collected"
# The call that executes the chain's built value (spec 2026-10-26 §3c): the one consumer of a
# `terminal_via_argument` terminal's result, held by `_hold_executing_call` on a chain that
# reached its terminal through an argument join with exactly one executing call. Read by the
# chain's consumer, which knows what that call's arguments mean.
_EXECUTED_BY = "\x00executed_by"
# Rule 9 in the forward walk (spec 2026-11-02 rule 9, review 3 re-review: the walk was blind to
# branches). The calls folded into the chain in place since its last fork — and the hand-offs of
# its value, with the paths the value walk reads each to take (review 3 re-review 2, C-2) — each
# with the call whose result it was made on (or None) and the captures as they stood before it,
# so a fork can rebuild the captures on each path (`_forked`); the choices this path made
# (`values.Path`'s trail, read by the value walk's own rules); whether a part on it was not read
# (a hand-off into code we do not have, the cap); and how many paths the chain has split into so
# far, which the cap bounds. None of the four reaches a row.
_FOLDS = "\x00folds"
_TRAIL = "\x00trail"
_UNPROVEN = "\x00unproven"
_WIDTH = "\x00width"
_RULE_9 = (_FOLDS, _TRAIL, _UNPROVEN, _WIDTH)
# The part a `collects` step sets (headers, query parameters), as a reader names it among the
# parts its rows show (`chain_ends`' `published`).
_COLLECTED_PART = "collected"
_ARG_REFERENCE = re.compile(r"^arg(\d+)$")

# A `when` guard's own two keys (D02 §2's `fluent` style): `{arg: int,
# equals: str}` exactly.
_WHEN_KEYS = {"arg", "equals"}

# The D00 §5 compiler's own "unresolved" argument kind — what a `when` guard
# poisons a step's declared captures to when the guard's own argument cannot
# be read as a string literal. Every downstream reader already treats this
# kind as an honest read failure, never an omission: `url_of` falls through
# to its own unresolved answer, and `_capture_resolved` (Task 4's unified
# helper) reads a `kind != "unresolved"` argument as failed to resolve.
# Immutable (GUIDELINES §8): every downstream reader only ever reads it —
# never a template a caller mutates in place — so a plain `dict` invites a
# shared-mutable-state bug this constant should not have to defend against.
_UNRESOLVED_ARGUMENT = MappingProxyType({"kind": "unresolved"})

# A verb read from a LIST the call writes (D02 §2's `fluent` style; plan
# 2026-11-08-python-fastapi-inbound N8): `http_method: {keyword: methods, absent: GET, case:
# upper}` reads the argument at the reference as a list of verbs, one row each. `absent` is the
# verb where nothing is written there or the code writes `None` (the framework's default); `case`
# respells each written verb as the framework does before it serves it. The two keys beside the
# reference are what makes the mapping a list read rather than a plain argument reference.
_VERB_LIST_KEYS = frozenset({"absent", "case"})
_REFERENCE_KEYS = frozenset({"arg", "keyword"})
# The respellings `case` names.
_VERB_CASES = {"upper": str.upper}
# A reserved key a list-form capture's argument carries where the call does not write its
# verbs as literals (a module constant, a parameter element): the engine reads it through the
# value walk, with the `case` and `absent` it was declared with, `(case, absent)`.
VERBS_TO_READ = "\x00verbs_to_read"


@dataclass(frozen=True)
class ChainEnd:
    """One executable chain's end, as the walk leaves it: the chain a consumer turns into
    rows (`engines/fluent.py`'s `_derive`)."""

    caller: str  # the method symbol the chain is in
    root: Mapping[str, Any]  # the root call site
    terminal: Mapping[str, Any] | None  # the terminal site reached, if any
    captures: Mapping[str, Any]  # folded, as fluent's `_fold` leaves them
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


def chain_ends(
    workspace: Workspace,
    catalog: Catalog,
    published: frozenset[str] | None = None,
    pairs_every_send: bool = False,
) -> Iterator[ChainEnd]:
    """Every executable chain's end in the module, in the walk's order (ordinal order
    per caller, NFR-1): the walk over one caller's own `call_sites` from each declared
    root, through bean hops, lambda bodies and continuations, recording each chain that
    reached a terminal.

    Validates and reads `roots`, `steps`, `terminal`, `beans`, `undeclared_steps` and the
    join keys (`via_argument_of`/`continue`, `terminal_via_argument`), refusing a broken
    one before any chain is walked. Every other key of `matches` is its consumer's.

    `published` is the capture names the caller's rows show (the user's ruling of 2026-11-03,
    option A): a call on a branch that sets none of them is no split for the several-splits
    rule. None, a reader that states none: every split counts.

    `pairs_every_send` is for a reader that reads every executing call of an end itself, each
    on its own path (`ChainEnd.consumers`; Quartz's `scheduleJob` pairings): it takes ONE end
    per path of a chain, never one per send (`_sends`)."""
    matches = catalog.matches
    roots, bean_roots, steps = _declared_entries(catalog, workspace.once(dispatch_of))
    _validate_steps(steps, catalog)
    _validate_captures(roots, catalog, allow_when=False)
    _validate_captures(bean_roots, catalog, allow_when=False)
    _validate_captures(steps, catalog, allow_when=True)
    undeclared_owners, undeclared_poisons = _undeclared_steps(matches, catalog)
    _validate_poisons([*roots, *bean_roots], steps, undeclared_poisons, catalog)
    terminal_names, via_argument_names, receiver_terminals = _terminal_index(
        matches.get("terminal", []), catalog
    )
    # `arguments` arrives decoded from the workspace (`_DECODED_COLUMNS`), as
    # single_call reads it: both the root scan below and the shared
    # `argument_descriptor`'s `call_wrappers` one-hop read the list, never text.
    # Indexed once per load, not once per catalog (`Workspace.once`, `CallSiteIndex`);
    # the shared lists are read, never written into.
    site_index = bound_call_site_index(workspace)
    by_caller = site_index.by_caller
    # The same index keyed by BARE descriptor, for following a `lambda` argument into its
    # own body (`OI-73`): a call argument names the synthetic method without the module
    # coordinates the `caller` column carries, so the two spellings never match directly.
    by_bare_caller: dict[str, list[dict[str, Any]]] = {}
    for caller_symbol, caller_sites in by_caller.items():
        by_bare_caller[bare_descriptor(caller_symbol)] = caller_sites
    # The method symbols a `handler` capture joins a lambda's bare body name to
    # (spec 2026-09-21 §3c) — `combinator`'s own `_handler_of` join, keyed the
    # same way for the same reason (a call argument never repeats the module
    # coordinates a symbol fact carries). Read only where a catalog declares
    # the capture: every shipped request catalog declares none, and a read
    # nothing consumes is a read per catalog for nothing (GUIDELINES §8.7).
    #
    # The bean fold's direct-call rung joins through the same map (spec §3a:
    # `setOutputChannel(ordersChannel())` names the declaring method by the
    # call's own owner+name+descriptor, which `method_descriptor` spells bare),
    # so a catalog spelling any `bean_via` reads it too.
    method_symbols: dict[str, str] = {}
    resolves_beans = _resolves_beans(roots, bean_roots, steps)
    if resolves_beans or any("handler" in entry["captures"] for entry in (*roots, *steps)):
        method_symbols = workspace.once(_method_symbols)
    # Spec 2026-09-21 §3a: the declared beans of the module, read only where a
    # catalog spells a `bean_via` — `bean_table` refuses a catalog naming no
    # model, by file, at load rather than at the first chain that reaches the
    # capture. `known_channels` is the channel index's `read_by` end.
    beans: BeanTable | None = None
    # The field ladder's facts, for the one address the WALK reads: a referenced bean's
    # own chain end (`_literal_of`), reachable only through the bean table. Every other
    # read of an address is the chain's consumer's, which reads its own.
    field_sources: FieldFacts | None = None
    if resolves_beans:
        beans = bean_table(workspace, catalog, known_channels(workspace))
        field_sources = field_facts(workspace, catalog)
    # §4's `method_annotation`: the constructing method's own annotations, read
    # through the shared index only where a root declares the word.
    annotations = (
        annotation_index(workspace)
        if any(root["method_annotation"] is not None for root in roots)
        else {}
    )
    supertypes = workspace.once(supertypes_of)
    # A list, not a set — NFR-1, the same reason single_call's own
    # `referenced` accumulator is one.
    referenced: list[str] = []
    # The walk's index, SHARED across every catalog in this resolve
    # (`values.cached_value_index`). `_ChainContext` is frozen and rebuilt per caller, so
    # a lazily-built index would either mutate a frozen dataclass or pay the fold once per
    # METHOD rather than once per module — hence built here, once, at the top.
    #
    # **The `_declares_a_hop` gate is gone, and the measurement is why it could go.** It
    # existed because each catalog built its own index: removing it with that still true
    # cost +1.3s on `mall-admin` (6.22s -> 7.50s end to end). It also kept the walk away
    # from an ASSEMBLED address, which is not a hop and declares no key, so a catalog whose
    # url is `base + "/path"` could never reach it (`OI-138`, ruling 1). Sharing the index
    # makes the gate unnecessary instead of merely cheaper — `mall-admin` built the same
    # index five times before.
    walk_index = cached_value_index(
        workspace,
        catalog.not_hand_offs,
        catalog.hand_off_effects,
        catalog.bean_models,
        catalog.value_annotations,
        returns_arguments=catalog.returns_arguments,
    )
    flow = Flow(walk_index)
    # Which splits count for the caller's rows: those whose call sets a part they show,
    # read off the same steps and capture names the walk folds (`_parts_set`).
    counting = (
        None
        if published is None
        else lambda method, ordinal: _counts(
            walk_index.sites.get((method, ordinal)),
            published,
            steps,
            undeclared_owners,
            undeclared_poisons,
        )
    )
    # Rules 1 and 2 in the forward walk (review 3 re-review 2, C-2), read by the value walk's
    # own code. Inside a body the chain's value is handed to, a call configures it as it does in
    # the chain's own method: it is void, or it returns the object it was called on (`_walk`).
    # Built only where a hand-off is met (`values.HandOffs`).
    hand_offs = HandOffs(
        walk_index,
        lambda: configuring_calls(catalog, walk_index.sites.values()) | _void_calls(walk_index),
        counting,
    )
    step_parts = frozenset(
        field for step in steps for field in step["captures"] if field not in _VIA_KEYS
    )
    # The execute-join's cross-method half, indexed once per catalog run (GUIDELINES §8.7):
    # one producer walk per argument of each declared executing call, never one per terminal
    # the chain walk reaches. Empty for a catalog declaring no `{owner, method}` join.
    joined, identified, handed_toward = _joined_through_values(
        workspace, walk_index, via_argument_names, steps
    )
    # The steps that join through an argument (`receiver_arg`), by name — empty for every
    # catalog declaring none, which then indexes each site by its own `receiver` exactly as
    # before and pays nothing for the rule (GUIDELINES §8.7).
    extension_steps: dict[str, list[dict[str, Any]]] = {}
    for step in steps:
        if step["receiver_arg"] is not None:
            extension_steps.setdefault(step["method"], []).append(step)
    caller_parameters = workspace.once(declared_parameters_of)
    # Where every walk records each chain end, for this loop to yield caller by caller.
    ends: list[ChainEnd] = []
    reached: set[tuple[str, int]] = set()
    contexts: dict[str, _ChainContext] = {}

    def context_of(caller: str) -> _ChainContext:
        """One caller's context, built once, for a chain walked back across methods: it folds
        each of its calls in the context of the method it is in. Kept only for the callers a
        walk back reaches: keeping every caller's held tens of thousands alive on a large
        module, a measured part of what the walk back first cost (spec 2026-10-30, "As
        built")."""
        if caller not in contexts:
            contexts[caller] = built_context(caller)
        return contexts[caller]

    def built_context(caller: str) -> _ChainContext:
        """One caller's context, as its own walk reads it."""
        sites = by_caller[caller]
        # Chain reconstruction is within-method only (D00 §5): `by_receiver`
        # is built fresh per caller, over that caller's own sites alone, so a
        # value id from one method can never be mistaken for a link in
        # another.
        by_receiver: dict[Any, list[dict[str, Any]]] = {}
        for site in sites:
            by_receiver.setdefault(_receiver_of(site, extension_steps), []).append(site)
        facts = CallFacts(
            supertypes=supertypes,
            caller_call_sites=sites,
            referenced=referenced,
            # `OI-77`, the same fix `single_call` takes: a body handed straight through
            # from the caller's own signature names its type there and nowhere else.
            caller_parameters=caller_parameters.get(caller, ()),
            sites_by_caller=by_caller,
            parameters_by_caller=caller_parameters,
        )
        return _ChainContext(
            workspace=workspace,
            values=walk_index,
            flow=flow,
            counting=counting,
            hand_offs=hand_offs,
            context_of=context_of,
            step_parts=step_parts,
            caller=caller,
            sites=sites,
            by_receiver=by_receiver,
            steps=steps,
            terminal_names=terminal_names,
            via_argument_names=via_argument_names,
            receiver_terminals=receiver_terminals,
            joined=joined,
            identified=identified,
            handed_toward=handed_toward,
            catalog=catalog,
            facts=facts,
            field_sources=field_sources,
            by_caller=by_bare_caller,
            method_symbols=method_symbols,
            undeclared_owners=undeclared_owners,
            undeclared_poisons=undeclared_poisons,
            beans=beans,
            bean_roots=bean_roots,
            roots=roots,
            all_parameters=caller_parameters,
            annotations=annotations,
            ends=ends,
            reached=reached,
            pairs_every_send=pairs_every_send,
        )

    # What the walk back from a rootless terminal stops at and folds, built the first time a
    # caller has one (`_rootless_walk`): most modules have none, and pay nothing for it.
    rootless: _RootlessWalk | None = None
    # Whether a terminal no root walk reached is looked at at all. A chain the walk back
    # finds starts at a declared root, and a root matches only a call on one of its owners:
    # a module calling no such owner has no rootless chain, so its terminals are not tested
    # one by one. Measured on the estate (spec 2026-10-30, "As built"): testing every call
    # of every caller was most of what the walk back first cost, on modules that call no
    # root at all, while the walks themselves cost under a millisecond per module.
    walks_back = any(
        owner in site_index.positions_by_owner for root in roots for owner in root["owners"]
    )
    ends_a_chain = terminal_names | set(via_argument_names)
    # A call on the catalog's `router_object` whose facts name no owner is a call on the type
    # the catalog states for that name.
    held = router_object_of(matches, catalog.source)
    for caller, sites in by_caller.items():
        if held is not None:
            sites = [
                {**site, "owner": held[2]}
                if site.get("owner") is None and site.get("receiver_field") == held[0]
                else site
                for site in sites
            ]
        # Built at the first root or rootless terminal the caller has: most callers have
        # neither, and building one per caller per catalog was the walk's largest fixed cost
        # (spec 2026-10-30, "As built").
        context: _ChainContext | None = None
        # Sites are already ordinal-ordered (the `call_sites` query), so a
        # fork — several rows sharing one receiver — is walked in ordinal
        # order too (NFR-1), via `by_receiver`'s own insertion order below.
        for site in sites:
            root = _matching_root(site, roots)
            if root is None:
                continue
            if context is None:
                context = contexts.get(caller) or built_context(caller)
            rooted = replace(context, root=site)
            # A root's own captures fold ON TOP of whatever the chain already
            # carried before reaching it — the root is later in the chain, so
            # last-wins holds exactly as it does forward of here.
            captures = {**_prefix_captures(site, rooted), **_root_captures(root, site, rooted)}
            if root["continue_via"] is not None:
                captures[_CONTINUE] = root["continue_via"]
            _fold_bean_captures(captures, rooted)
            _walk(site, captures, terminal=None, context=rooted)
            yield from ends
            ends.clear()
        # Ruling 5 (spec 2026-10-30): a terminal no root walk reached has its root in another
        # method — a builder started in a helper and finished here. After the root walks, so
        # a terminal they reached is never walked twice.
        for site in sites if walks_back else ():
            if str(site["name"]) not in ends_a_chain or _site_key(site) in reached:
                continue
            if context is None:
                context = contexts.get(caller) or built_context(caller)
            if not _reaches_terminal(site, context):
                continue
            if rootless is None:
                rootless = _rootless_walk(catalog, walk_index, roots, steps)
                # No call of the module matched a root: nothing is walked back from here on.
                walks_back = bool(rootless.declared)
                if not walks_back:
                    break
            _walk_back(site, context, context_of, rootless)
            yield from ends
            ends.clear()


def _declared_entries(
    catalog: Catalog, dispatch: Dispatch | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """`matches.roots`, `matches.beans` and `matches.steps` as the walk reads them, each
    entry's shape checked as it is built. Read by `chain_ends`, and by a consumer that
    checks its own words against the same entries.

    With `dispatch`, each root's owners also hold every type a call through which runs the
    root's own method (`Dispatch.heirs`, JVMS 5.4.3.3): javac writes the class a call is made
    through, so a builder method inherited by the module's class and called on `this` names
    that class. Without it, as `configuring_calls` reads the steps alone, the owners are the
    catalog's."""
    matches = catalog.matches
    # Validated on the RAW (pre-`_catalog_symbol`) entries, before
    # `_channel_via_forms` ever dereferences an `owner` — the same two-phase
    # discipline `single_call._validate_methods` keeps for its own
    # `channel_via` (shape first, symbol conversion only once shape is
    # known-good).
    _validate_channel_via_entries(matches.get("roots", []), catalog)
    _validate_channel_via_entries(matches.get("steps", []), catalog)
    _validate_channel_via_entries(matches.get("beans", []), catalog)
    roots = [_root_entry(root, catalog, "roots") for root in matches.get("roots", [])]
    if dispatch is not None:
        roots = [_with_heirs(root, dispatch) for root in roots]
    # Spec 2026-09-21 §4's `beans:` — root-shaped entries reachable only through a
    # `bean_via` capture: the chain a referenced bean's own factory method
    # builds, walked for its captures and never for a row of its own
    # (`_bean_chain_capture`). The same shape as `roots`, validated the same
    # way, kept apart so a container's constructor never starts a chain of
    # this catalog's on its own.
    bean_roots = [_root_entry(root, catalog, "beans") for root in matches.get("beans", [])]
    steps = [
        {
            "method": step["method"],
            # Steps stay owner-free by default (D02 §4) — `owner` is an
            # optional filter, needed only where a library reuses one method
            # name for two different roles on two different types (a
            # RestClient's `body(Object)` request-setter and its
            # `body(Class)` response-extractor).
            "owners": (
                catalog_symbols(step["owner"], f"{catalog.source}: steps[].owner")
                if "owner" in step
                else None
            ),
            # Spec 2026-09-21 §5 (Task 6): an optional `descriptor` narrows a step
            # to ONE overload of its name — `handle(Class, GenericHandler)` carries
            # the handler at slot 1, `handle(GenericHandler)` at slot 0, and a name
            # alone would read one slot for both. None for the ordinary step.
            "descriptor": _validated_descriptor(step, catalog, "steps"),
            # Spec 2026-10-26 §3c: the argument a step's receiver arrives as, for an
            # extension function compiled to a static method (its argument 0 is the
            # receiver, its own `receiver` null). None for the ordinary step, which joins
            # the chain through its own `receiver`.
            "receiver_arg": _validated_receiver_arg(step, catalog),
            "captures": _with_handler_through(_merged_captures(step), catalog, "steps"),
            # Vert.x spec §3g item 1: the captured fields this step ACCUMULATES instead of
            # overwriting (`_fold`). Carried explicitly for the reason `collects` is below.
            "repeats": _validated_repeats(step, catalog),
            # F5 §6.2 (W29): the repeatable half. A step declaring `collects` accumulates
            # an entry per visit instead of overwriting, because a request may carry any
            # number of headers and last-wins would keep the final one and claim it was
            # the only one. Carried through explicitly — this dict is REBUILT from named
            # keys, so a key not listed here is silently dropped at load, which is exactly
            # what happened to `collects` the first time and produced a catalog
            # declaration that read as valid and derived nothing.
            "collects": _validated_collects(step, catalog),
            # D02 §2's `fluent` style: a step may declare a value guard on
            # another argument — None for the (default) unguarded step, read
            # by `_walk` (`_step_captures`) where `_matching_step` finds this
            # row.
            "when": step.get("when"),
            # Spec 2026-09-21 §4: the fields this step makes unreadable from
            # here to the chain's end (`_step_captures`) — None for the
            # ordinary step, checked by `_validate_poisons`.
            "poisons": step.get("poisons"),
            # §5: a step whose result is handed to a consumer that continues
            # the walk — the same word a root may carry; None otherwise.
            "continue_via": _validated_continuation(step, catalog),
            # Ruling 4 (spec 2026-10-30): the step returns the object it was called on, so
            # it configures that object as a void setter does (`_configures`) — False for
            # the ordinary step, whose result is a value of its own and forks.
            "returns_receiver": _validated_returns_receiver(step, catalog, "step"),
        }
        for step in matches.get("steps", [])
    ]
    return roots, bean_roots, steps


def _with_heirs(root: dict[str, Any], dispatch: Dispatch) -> dict[str, Any]:
    """`root` with its owners widened by `Dispatch.heirs` of each, declared owners first."""
    heirs = [heir for owner in root["owners"] for heir in dispatch.heirs(owner, root["method"])]
    if not heirs:
        return root
    return {**root, "owners": tuple(dict.fromkeys((*root["owners"], *heirs)))}


def _resolves_beans(
    roots: list[dict[str, Any]], bean_roots: list[dict[str, Any]], steps: list[dict[str, Any]]
) -> bool:
    """Whether any entry spells a `bean_via` capture (spec 2026-09-21 §3a)."""
    return any(
        _valid_bean_via(value)
        for entry in (*roots, *bean_roots, *steps)
        for value in entry["captures"].values()
    )


def _method_symbols(workspace: Workspace) -> dict[str, str]:
    """The module's method symbols by bare descriptor, first wins — the
    `Workspace.once` builder, so the walk and its consumer share one fold."""
    method_symbols: dict[str, str] = {}
    for row in workspace.query("method_symbols"):
        method_symbols.setdefault(bare_descriptor(str(row["symbol"])), str(row["symbol"]))
    return method_symbols


# The root words a `beans:` entry may not carry (fix round 1, Minor 2): a bean's
# chain is walked for its captures alone (`_bean_chain_capture` takes one field
# and nothing else), so a direction, a composition, an annotation capture or a
# continuation on it would be read by nothing — silently, which is the one
# thing a catalog key must never be.
_ROOT_ONLY_WORDS = ("direction", "compose", "method_annotation", "via_argument_of", "continue")


def _root_entry(root: dict[str, Any], catalog: Catalog, where: str) -> dict[str, Any]:
    """One `roots` (or `beans` — `where`) entry as the walk reads it."""
    if where == "beans":
        carried = sorted(word for word in _ROOT_ONLY_WORDS if word in root)
        if carried:
            raise CatalogError(
                f"loading catalog {catalog.source}: a `beans` entry (`{root.get('method')}`) "
                f"declares `{'`, `'.join(carried)}` — a bean's chain is walked for its "
                f"captures alone, and nothing reads those there (spec 2026-09-21 §4)"
            )
    # `poisons:` is a step's word: a root starts the chain with nothing yet
    # captured to poison, and this dict is rebuilt from named keys, so the
    # word would load, read as valid, and do nothing (the `collects` lesson
    # one function over).
    if "poisons" in root:
        raise CatalogError(
            f"loading catalog {catalog.source}: a `{where}` entry (`{root.get('method')}`) "
            f"declares `poisons` — a poison is a step's own effect on the chain it sits "
            f"in, and a root has no chain before it (spec 2026-09-21 §4)"
        )
    # `repeats:` adds to what earlier steps captured, and a root starts the chain with
    # nothing before it: the same reason again.
    if "repeats" in root:
        raise CatalogError(
            f"loading catalog {catalog.source}: a `{where}` entry (`{root.get('method')}`) "
            f"declares `repeats` — it makes a step add to what the chain already captured, "
            f"and a root starts the chain (spec 2026-10-30 §3g item 1)"
        )
    # `receiver_arg` is how a step JOINS a chain, and a root starts one: the word would
    # load and do nothing, the `poisons` reason above.
    if "receiver_arg" in root:
        raise CatalogError(
            f"loading catalog {catalog.source}: a `{where}` entry (`{root.get('method')}`) "
            f"declares `receiver_arg` — it says which argument a STEP joins the chain "
            f"through, and a root starts the chain (spec 2026-10-26 §3c)"
        )
    return {
        # A LIST or a scalar (§3.1): one library reachable under its class name
        # and under the interface a codebase more often declares its field as.
        # `owners`, not `owner` — the plural name is what makes every consumer
        # of the old singular key fail loudly rather than compare a call site's
        # owner against a tuple and silently match nothing.
        "owners": catalog_symbols(root.get("owner"), f"{catalog.source}: {where}[].owner"),
        "method": _root_method(root, catalog, where),
        # §5: an optional `descriptor` narrows the root to one overload — the ten
        # `messageDrivenChannelAdapter` overloads carry their topics at different
        # slots (CP-27 row 6), and one name matching all ten would read one slot
        # for each; None for the root that matches by owner and name alone.
        "descriptor": _validated_descriptor(root, catalog, where),
        "captures": _with_handler_through(
            _with_narrowing(
                _with_class_path(_merged_captures(root), catalog, where), catalog, where
            ),
            catalog,
            where,
        ),
        # Carried forward (never a root's own field, D02 §2's `fluent`
        # style) purely so `_validate_captures` can see and refuse it,
        # exactly as an unchecked value must not silently survive the file.
        "when": root.get("when"),
        # Spec 2026-09-21 §4: a root's own direction, overriding the
        # catalog's for the chains it starts (the outbound handler bean
        # declared in an inbound catalog); None keeps the catalog's. Carried
        # unread: the walk only rides it with the chain (`_DIRECTION`), and the
        # chain's consumer validates and reads it.
        "direction": root.get("direction"),
        # §4's `compose:` — one field joined from two captured halves at
        # derive time; None for the root that declares none.
        "compose": _validated_compose(root, catalog),
        # §4's `method_annotation:` — a capture read off the constructing
        # method's own annotation; None for the root that declares none.
        "method_annotation": _validated_method_annotation(root, catalog),
        # §5's `via_argument_of: {owner, method}, continue: true` — the
        # consumer whose own chain continues this one; None for the root
        # that ends where its chain ends.
        "continue_via": _validated_continuation(root, catalog),
    }


def _root_method(root: dict[str, Any], catalog: Catalog, where: str) -> str:
    """The method a root entry names, refused when missing: an entry without
    one would match no site and derive nothing with nothing saying why — the
    `beans:` list is where that first mattered, being reachable through no
    chain a test could observe start."""
    method = root.get("method")
    if not isinstance(method, str) or not method:
        raise CatalogError(
            f"loading catalog {catalog.source}: a `{where}` entry names no `method` — "
            f"got {root!r} (D02 §2's `fluent` style)"
        )
    return method


@dataclass(frozen=True)
class _JoinFilter:
    """The execute-join a `terminal_via_argument` mapping narrows to: the built value must
    be consumed by a call to one of `methods` on one of `owners`. Several owners because one
    library routinely reaches a wire through more than one client — `SendMessageRequest`
    goes to `SqsClient` or `SqsAsyncClient` — and a scalar stays valid (§3.1). Several
    methods for the same reason one step over (A2 Task 8): the JDK client issues a built
    request through `send` OR `sendAsync`, one builder chain, one address, two executing
    calls — and two `build` entries in `terminal` would silently overwrite each other in
    `_terminal_index`'s dict, which is the defect the owners widening already closed."""

    owners: tuple[str, ...]
    methods: tuple[str, ...]
    # Spec 2026-09-21 §5's `continue: true`: the join does not END the chain, it
    # hands the built value to the consumer, whose own result chain the walk
    # then continues with the same captures (`_continue`). False is the
    # execute-join as it always was — the consumer executes, the chain derives.
    continues: bool = False


@dataclass(frozen=True)
class _ChainContext:
    """Everything one caller's walk shares across every root and every step
    reached from it — grouped so the recursive walker's own signature stays
    just the two things that change per row: the row itself and the captures
    folded so far."""

    caller: str
    sites: list[dict[str, Any]]
    by_receiver: dict[Any, list[dict[str, Any]]]
    steps: list[dict[str, Any]]
    terminal_names: set[str]
    via_argument_names: dict[str, _JoinFilter | None]
    # Ruling 4 (spec 2026-10-30): the terminals written `{method, returns_receiver: true}`,
    # which return the object they were called on and so configure it (`_configures`).
    receiver_terminals: list[dict[str, Any]]
    # The executing calls the value walk pairs with a terminal site, by that site's
    # `(caller, ordinal)` (`_joined_through_values`) — the module's, not this caller's.
    joined: Mapping[tuple[str, int], tuple[dict[str, Any], ...]]
    # The executing calls the value walk pairs with a terminal site only by identity, its window
    # not read (`escapes`, `cycle`; `_joined_through_values`): read only where nothing else
    # executes the terminal (`_executing_calls`), and then its rows are no surer than `partial`.
    identified: Mapping[tuple[str, int], tuple[dict[str, Any], ...]]
    # For a terminal site and an executing call in another method the value walk pairs with it,
    # by both `(caller, ordinal)`s: the ordinals of the calls in the terminal's method that hand
    # the value on toward that executing call, None for a way out by a return
    # (`_joined_through_values`). Read by `_sends`.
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
    # The catalog's roots, for the continuation's prefix (`_prefix_captures`):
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
    # Rule 9's split and proof, the value walk's own (`values.Flow`), one per run.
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
    context_of: Callable[[str], "_ChainContext"] | None = None
    step_parts: frozenset[str] = frozenset()
    # `chain_ends`' `pairs_every_send`: one end per path of a chain, never one per send.
    pairs_every_send: bool = False


def _prefix_captures(
    root_site: dict[str, Any], context: _ChainContext, roots: Sequence[dict[str, Any]] = ()
) -> dict[str, Any]:
    """The captures the chain already carried BEFORE its root — the same
    `result → receiver` link `_walk` follows forward, followed backward from
    the root instead (Task 6 checkpoint: "a pre-root backward walk is
    well-defined", and 2F design §4's `base` capture is why one is needed at
    all: `WebClient.builder().baseUrl(…).build().get()` puts the base address
    two calls BEFORE the row that roots the chain, where a forward-only walk
    can never see it).

    Unambiguous by construction: a row's `receiver` is one value id, and the
    row that produced it is the one whose own chain key (CP-3) IS that id —
    never a search by proximity. Ties are broken by the caller's own ordinal
    order (the `call_sites` query, NFR-1), and a value id already visited ends
    the walk rather than looping. Captures fold in real chain order —
    outermost producer first — so last-wins reads the same backward as
    forward.

    **Only steps that declare an `owner` fold backward** (fix round 1, two
    fabrications proven by probe: an unrelated registry's own
    `uri("registry-key")` reached backward from a WebClient root became that
    row's address, and one chain's `uri` leaked into a DIFFERENT chain's root
    through a shared prefix). This is `combinator`'s own owner-gated rooting
    rule reapplied: an owner-free entry "matches any owner, which is useful
    for reaching a step and reckless for deciding a chain belongs to this
    catalog at all". Forward of a root the walk is already chain-rooted, so an
    owner-free step there can only fold within a chain this catalog matched;
    BACKWARD, the prefix is exactly the part of the chain no root has vouched
    for yet, so the owner is what vouches for it instead.

    `roots` (spec 2026-09-21 §5, the continuation) lets a producer that IS one
    of the catalog's roots fold its own captures backward too — `from("ch")`
    before `handle(sinkSpec)`, where the flow's source is a root and the walk
    arrives at `handle` from the sink chain, never from that root. A root is
    owner-gated by construction, so the rule above holds for it. Empty on the
    root walk itself, whose prefix is what it always was.

    **A flagged call on a value the chain passes through configures it** (ruling 4, spec
    2026-10-30). `b = WebClient.builder(); b.baseUrl(x); b.build().get()` reads `b` at
    `build()`, and `baseUrl` is a statement of its own on `b`, never a producer. A step
    declared `returns_receiver: true` returns `b` itself, so each such call on a value
    before the call that reads it folds after that value's producer, in ordinal order,
    with what is called on its own result (`_configured_before`). Owner-gated like every
    other backward fold, and bounded by the reading call's ordinal, so a call made after
    the chain read the value never reaches it."""
    # Each link is a value the chain reads, the call that reads it, and the call that
    # produced it — None where nothing in this method did (a parameter, a field).
    links: list[tuple[Any, dict[str, Any], dict[str, Any] | None]] = []
    visited: set[Any] = set()
    current = root_site
    while True:
        receiver = current.get("receiver")
        if receiver is None or receiver in visited:
            break
        visited.add(receiver)
        producer = next(
            (
                site
                for site in context.sites
                if site is not current and _chain_key(site) == receiver
            ),
            None,
        )
        links.append((receiver, current, producer))
        if producer is None:
            break
        current = producer
    owned = [step for step in context.steps if step["owners"] is not None]
    configuring = [step for step in owned if step["returns_receiver"]]
    captures: dict[str, Any] = {}
    # `reversed`: `links` was collected from the root outward, so this
    # folds the outermost producer first — real chain order, which is what
    # makes last-wins mean the same thing on both sides of the root.
    for receiver, reader, producer in reversed(links):
        if producer is not None:
            root = _matching_root(producer, roots)
            if root is not None:
                captures.update(_root_captures(root, producer, context))
            else:
                step = _matching_step(producer, owned)
                if step is not None:
                    _accumulate(captures, _step_captures(step, producer), step["repeats"])
        if configuring:
            for step, site in _configured_before(receiver, reader, configuring, context):
                _accumulate(captures, _step_captures(step, site), step["repeats"])
    return captures


def _configured_before(
    value: Any,
    reader: dict[str, Any],
    configuring: list[dict[str, Any]],
    context: _ChainContext,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """The calls on `value` before `reader` reads it that match a `returns_receiver` step
    in `configuring`, in ordinal order, each followed by the flagged calls made on its own
    result (which is `value` again) before `reader` — the backward half of `_fold_or_fork`'s
    in-place fold, for `_prefix_captures`."""
    found: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for site in context.by_receiver.get(value, []):
        if site is reader or int(site["ordinal"]) >= int(reader["ordinal"]):
            continue
        step = _matching_step(site, configuring)
        if step is None:
            continue
        found.append((step, site))
        same_object = _chain_key(site)
        if same_object is not None:
            found.extend(_configured_before(same_object, reader, configuring, context))
    return found


def _root_captures(
    root: dict[str, Any], site: dict[str, Any], context: _ChainContext
) -> dict[str, Any]:
    """What one root contributes at its site: its captures (spec 2026-09-21
    §4's `method_annotation` among them) and its direction and composition
    under their reserved keys. Seeded by the root walk, and folded backward
    where the continuation's prefix reaches a root (`_prefix_captures`) —
    less `_CONTINUE`, which the root walk adds itself: it is the walk's own
    instruction, not a capture, and a root reached backward is not handing
    its value on."""
    captures = {
        **_resolve_captures(root["captures"], site),
        **_method_annotation_capture(root, context),
    }
    if root["direction"] is not None:
        captures[_DIRECTION] = root["direction"]
    if root["compose"] is not None:
        captures[_COMPOSE] = root["compose"]
    return captures


@dataclass(frozen=True)
class _RootlessWalk:
    """What the walk back from a rootless terminal reads (`_walk_back`, ruling 5): the calls
    it chains through, and the calls that configure the object they are called on."""

    declared: frozenset[tuple[str, str]]
    configuring: frozenset[tuple[str, str, str]]
    # The types a chain of the catalog is built on, as the module's own calls show them: what
    # each call matching a root hands back (a constructor root, its owner), and the owner of
    # each call matching a step that names its owners (item 2 review, M1; re-review, N1). A terminal called on another type is not this
    # catalog's chain, whatever its name.
    types: frozenset[str] = frozenset()


def _rootless_walk(
    catalog: Catalog,
    index: ValueIndex,
    roots: Sequence[dict[str, Any]],
    steps: Sequence[dict[str, Any]],
) -> _RootlessWalk:
    """The calls `_walk_back` chains through: every `(owner, name)` the module calls whose
    name is a root's or a step's, on an owner the entry names where it names one. Read off
    the module's own calls because the value walk matches a call on its exact owner and name,
    and most steps name no owner. A call whose body is in the module is never one: the walk
    crosses its return to the library call inside, as the execute-join's walk does
    (`_joined_through_values`). `configuring` is `configuring_calls`' set, so the two walks
    agree on which calls configure a chain (ruling 4).

    Empty where the module calls no root of the catalog: a chain the walk back finds must
    start at one, so no terminal is walked there (GUIDELINES §8.7)."""
    owners_by_name: dict[str, list[tuple[str, ...] | None]] = {}
    for root in roots:
        owners_by_name.setdefault(str(root["method"]), []).append(tuple(root["owners"]))
    for step in steps:
        owners_by_name.setdefault(str(step["method"]), []).append(step["owners"])
    step_owners: dict[str, list[tuple[str, ...] | None]] = {}
    for step in steps:
        step_owners.setdefault(str(step["method"]), []).append(step["owners"])
    declared: set[tuple[str, str]] = set()
    in_module: set[tuple[str, str]] = set()
    root_names = {str(root["method"]) for root in roots}
    rooted = False
    types: set[str] = set()
    for site in index.sites.values():
        name = str(site["name"])
        if name in root_names and _matching_root(dict(site), roots) is not None:
            rooted = True
            # A constructor root builds its owner (its descriptor hands back nothing); any
            # other root builds what it hands back (item 2 re-review, N1).
            built = (
                str(site["owner"])
                if name == "<init>"
                else returned_type(str(site.get("descriptor") or "()V"))
            )
            if built is not None:
                types.add(built)
        owner = str(site["owner"])
        named = owners_by_name.get(name)
        if named is None or not any(owners is None or owner in owners for owners in named):
            continue
        if any(owner in owners for owners in step_owners.get(name, ()) if owners is not None):
            types.add(owner)
        declared.add((owner, name))
        if _site_key(site) in index.reached:
            in_module.add((owner, name))
    if not rooted:
        return _RootlessWalk(frozenset(), frozenset())
    return _RootlessWalk(
        frozenset(declared - in_module),
        configuring_calls(catalog, index.sites.values()),
        frozenset(types),
    )


def _walk_back(
    terminal: dict[str, Any],
    context: _ChainContext,
    context_of: Callable[[str], _ChainContext],
    rootless: _RootlessWalk,
) -> None:
    """A terminal no root walk reached, followed BACK to its root across methods (ruling 5,
    spec 2026-10-30): `base(){ return SendMessageRequest.builder().queueUrl(q); }` and
    `sqs.sendMessage(base().messageBody(m).build())` put the root in one method and the
    terminal in another, which no forward walk joins.

    The value walk reads the terminal's receiver ALONG RECEIVERS (`producer_paths`), across
    returns and parameters, each path in its own calling contexts. A path whose chain starts
    at a declared root is this catalog's chain. Its captures fold in chain order: the root's
    own, as the root walk folds them, then each call of the chain in the context of the
    method it is in (its captures stamped with that method, ruling 2), then the terminal's;
    and the walk goes on forward from the terminal in this method, as from any terminal it
    reaches. The end carries the path, so each caller of a shared helper reads its own
    arguments (`ChainEnd.path`).

    **A path the walk cannot call exact (`inexact`) keeps its row, no surer than `partial`**
    (review 3 re-review, M-B; rule 4, "never drop a row"). Rule 9 marks such a path where no
    fact proves a run takes one side of a split to the terminal, or where two or more calls on
    branches give combinations no run makes, and a merge marks one where the receiver's chain
    is shared by several branches. The chain read on it is the calls that path ran; the row is
    the terminal's, which the code does make, so it is kept and its resolution capped.

    **A walk that passed the path cap (`non_enumerable`), or that ended where the receiver was
    handed to code we do not have, re-entered, or came from code we do not have (`escapes`,
    `cycle`, `external`; spec 2026-11-02 rule 2), on a terminal called on the catalog's own
    builder type (`_RootlessWalk.types`),
    read no chain**: the terminal is still a call to this catalog's terminal, so it is one row of
    its own, its parts the walk did not read, `partial` at best — never dropped (rule 4, item 2's
    B list: `send(b) { Objects.requireNonNull(b); http.execute(b.build()); }` derived nothing)."""
    if not rootless.declared:
        return
    assert context.values is not None
    for producer, path in producer_paths(
        context.values,
        terminal,
        RECEIVER,
        rootless.declared,
        along_receivers=True,
        configuring=rootless.configuring,
        counting=context.counting,
    ):
        if not producer.chain and producer.reason in _UNREAD_WALKS:
            # Where the walk ended at `escapes`, `cycle` or `external` (code we do not have,
            # rule 2), the terminal is this catalog's chain only where it is called on a type a
            # chain of the catalog is built on (`_RootlessWalk.types`; item 2 review, M1): a
            # catalog naming its terminal by name alone (`build`) does not reach another
            # builder's `build()`.
            # Past the path cap (`non_enumerable`) the terminal is the catalog's also where it
            # is called on the owner of a root or a step the module calls: a call of a function
            # parameter (`logger(...)`, a `Callable`) is no decorator root's `__call__`
            # (weblate, 3 false rows). The terminal's own call does not count: a step that
            # names no owner (`__call__`) matches it on any class, so a typed callback
            # (Home Assistant's `AddEntitiesCallback`, 3 false rows on 2026-12-02) would prove
            # itself; another call of the catalog on that owner does (`b.header(...)` before
            # `b.retrieve()`).
            if str(terminal["owner"]) not in rootless.types and (
                producer.reason != NON_ENUMERABLE
                or all(
                    str(terminal["owner"]) != owner or name == terminal["name"]
                    for owner, name in rootless.declared
                )
            ):
                continue
            # A terminal called on a value of no type the facts name (a function value's
            # `__call__`) is not known to be this catalog's terminal at all: every call of
            # every callable is one, so past the path cap it reads no chain either.
            if terminal["owner"] is None:
                continue
            captures: dict[str, Any] = {}
            _fold_site(terminal, captures, context)
            _walk(
                terminal,
                captures,
                terminal=None,
                context=replace(context, root=terminal, path=path, inexact=True),
            )
            continue
        if not producer.chain:
            continue
        chain = [_site_at(caller, ordinal, context_of) for caller, ordinal in producer.chain]
        root = _matching_root(chain[0], context.roots)
        if root is None:
            continue
        rooted = replace(context_of(str(chain[0]["caller"])), root=chain[0])
        captures = {
            **_prefix_captures(chain[0], rooted),
            **_root_captures(root, chain[0], rooted),
        }
        if root["continue_via"] is not None:
            captures[_CONTINUE] = root["continue_via"]
        _fold_bean_captures(captures, rooted)
        for site in chain[1:]:
            _fold_site(site, captures, context_of(str(site["caller"])))
        _fold_site(terminal, captures, context)
        _walk(
            terminal,
            captures,
            terminal=None,
            context=replace(context, root=chain[0], path=path, inexact=producer.inexact),
        )


# Where a walk back reads no chain although the terminal is called (`_walk_back`): past the path
# cap, a hand-off into code we do not have, a body re-entered while it is read, a value from code
# we do not have.
_UNREAD_WALKS = (NON_ENUMERABLE, ESCAPES, CYCLE, EXTERNAL)


def _site_at(
    caller: str, ordinal: int, context_of: Callable[[str], _ChainContext]
) -> dict[str, Any]:
    """The call site `(caller, ordinal)`, as its caller's own walk reads it."""
    return next(site for site in context_of(caller).sites if int(site["ordinal"]) == ordinal)


def _mark_reached(site: dict[str, Any], context: _ChainContext) -> None:
    """Records a terminal a deriving walk reached, so the walk back from a rootless terminal
    never starts there (`_walk_back`). A collecting walk derives nothing, so it records
    nothing."""
    if context.reached is not None and context.collect is None:
        context.reached.add(_site_key(site))


def _walk(
    site: dict[str, Any],
    captures: dict[str, Any],
    terminal: dict[str, Any] | None,
    context: _ChainContext,
) -> None:
    """Follows one row forward through its own chain key (CP-3), folding
    every branch's captures independently — "two rows may share a receiver"
    is exactly a fork, and each continuation derives on its own. Derivation
    happens only at a walk's true end (no row's `receiver` matches this row's
    own chain key), never merely on reaching a terminal, because captures
    still fold past it.

    **A void call on the value is a configuration of it, not a fork** (spec
    2026-09-21 §4, the bean-wired registration). `new Adapter(ops, "q");
    adapter.setOutputChannelName("c"); adapter.setTopic("t")` is three rows
    sharing one receiver, and the two setters return nothing (D00 §5:
    `result` null) — there is no value for a chain of their own to continue
    from, and reading them as two forks derived two rows each seeing one
    setter, so no chain could ever hold both halves of an address (§4's
    `compose:`) or a link beside a destination. So a row whose own chain key
    is None folds its captures into THIS chain, in ordinal order, and the walk
    goes on to the next sibling; only a row whose result is a value forks. A
    void row that is itself a terminal marks the chain executable as it did
    when it was walked as a branch of its own, and a chain whose siblings
    were all void derives once, at the end, with everything they folded —
    which for a chain that had one void sibling is exactly the row it always
    derived. `captures` is this branch's own dict (copied per fork by the
    caller), so folding into it in place is folding into the branch.

    `terminal` is the last site on this path that made the chain executable, None until
    one has; "derives" here means the end is recorded for `chain_ends` to yield."""
    if _reaches_terminal(site, context):
        terminal = site
        _mark_reached(site, context)
        _hold_executing_call(site, captures, context)
    # Spec 2026-09-21 §5: a value this row produced that a declared consumer
    # takes as an argument hands the chain on — the walk continues from the
    # consumer with these captures, and derivation belongs to the continued
    # chain's end, never to this one's. Tested at every row the walk reaches,
    # because the value handed on is whichever the consumer's argument names:
    # the root's own (`from(Kafka.messageDrivenChannelAdapter(cf, "t"))`), a
    # configuring call's result on it, or a `build()`.
    consumers = _continuations(site, captures, context)
    for consumer in consumers:
        for handed in _configured_for(site, consumer, captures, context):
            _continue(consumer, handed, context)
    chain_key = _chain_key(site)
    # A void ordinary call (`result` null, D00 §5) has nothing a following
    # row's `receiver` could ever really match — `None` is not a value id,
    # and treating it as one would pull in every static call in this caller
    # (their own `receiver` is `None` too) as spurious continuations. The
    # chain honestly ends here instead, exactly as it does when nothing
    # matches a real id.
    if chain_key is None:
        nexts: list[dict[str, Any]] = []
    else:
        # A constructor's own chain key IS its own `receiver` (CP-3), so
        # `by_receiver` — grouped by that same field — trivially contains the
        # constructor row itself wherever its key is looked up; excluded
        # here so a `<init>` root never chains into itself.
        nexts = [s for s in context.by_receiver.get(chain_key, []) if s is not site]
    forked, terminal = _fold_or_fork(nexts, captures, terminal, context, None, site)
    if forked or consumers:
        return
    # A collecting walk (spec 2026-09-21 §4's container hop) records every
    # chain end, terminal or not: a referenced bean's chain is that bean's
    # configuration, not a registration, and nothing marks it executable.
    if context.collect is not None:
        for variant in _forked(None, captures, (), context):
            context.collect.append(_without_rule_9(variant))
        return
    if terminal is None:
        return
    executing = _end_consumers(terminal, context)
    for send in _sends(terminal, executing, context):
        for variant in _forked(send, captures, (), context):
            context.ends.append(
                ChainEnd(
                    context.caller,
                    context.root,
                    terminal,
                    _without_rule_9(variant),
                    executing,
                    context.path,
                    context.inexact
                    or _unsure(variant, context)
                    or _executed_unread(terminal, context),
                    send,
                )
            )


def _sends(
    terminal: dict[str, Any], executing: Sequence[dict[str, Any]], context: _ChainContext
) -> list[dict[str, Any] | None]:
    """Where the chain's request is sent, of the calls that execute its built value
    (`executing`): the reference points the chain's end decides its folded calls against
    (`_forked`'s use), one end each.

    **A step always happens when it runs on every path to the call that SENDS the request**
    (ruled by the user 2026-11-05), not on every path to the method's exit. The request leaves
    at its executing call (Ktor's `HttpStatement(builder, client)`, Apache's `execute(p)`), so
    a call after it cannot change it, and an exit that does not reach the send (a coroutine's
    resume branch, an early `return`) holds no request. **One send, one window**
    (M9, ruled by the user 2026-11-05, option A): where one built value is sent from more than
    one place in this method, each send is measured on its own and is an end of its own, never
    merged at a common earlier point.

    **A send in another method is reached through this method's hand-off** (controller ruling
    I-1 of the fix review, applying the same ruling): `send(p)`, the call here that hands the
    value on toward the executing call (`_ChainContext.handed_toward`), is this method's
    reference, one end per such call.

    The method's exit stays the reference (`None`) only where there is no send and no hand-off
    in this method: a terminal reached by name (it executes itself, and steps fold past it, D02
    §4), a value that leaves this method by a return toward its send (the return is the use),
    and a send paired only by identity whose path names no call out of this method. It is also the
    reference for a reader that reads every executing call of one end itself
    (`pairs_every_send`, Quartz's `scheduleJob` pairings) where the value is sent from more than
    one place: that reader takes one end, as before."""
    found: list[dict[str, Any] | None] = []
    by_ordinal: dict[int, dict[str, Any]] | None = None
    for call in executing:
        if call["caller"] == context.caller:
            references: list[dict[str, Any] | None] = [call]
        else:
            if by_ordinal is None:
                by_ordinal = {int(site["ordinal"]): site for site in context.sites}
            toward = context.handed_toward.get((_site_key(terminal), _site_key(call)), (None,))
            references = [
                None if at is None or terminal["caller"] != context.caller else by_ordinal.get(at)
                for at in toward
            ]
        for reference in references:
            if not any(seen is reference for seen in found):
                found.append(reference)
    if len(found) > 1 and context.pairs_every_send:
        return [None]
    return found or [None]


def _fold_or_fork(
    nexts: list[dict[str, Any]],
    captures: dict[str, Any],
    terminal: dict[str, Any] | None,
    context: _ChainContext,
    parent: tuple[str, int] | None = None,
    producer: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    """`_walk`'s step over the rows called on one value, in ordinal order: each row that
    configures the value folds into `captures` in place, and each other row forks a walk of
    its own with a copy of `captures` as they stand when it is reached. Returns whether any
    row forked, and the chain's terminal after the in-place folds.

    A row configures the value when it is void (it has no result to continue from) or when
    it returns the object it was called on (`_configures`, ruling 4, spec 2026-10-30). The
    second kind has a result, and that result IS the value, so what is called on it folds
    here too, in place, before the next row on the value: `b.url(u).post(x);` configures
    `b` with both. A fork copies the captures where it is reached, so `b.url(a); r1 =
    b.build(); b.url(c); r2 = b.build()` gives r1 the address `a` and r2 the address `c`:
    configuration after a build never reaches the request already built.

    **A call folded in place is one the chain may not have run** (spec 2026-11-02 rule 9, the
    value walk's rule, `values.Flow`): `if (x) b.setUri(u)` is folded here in ordinal order and
    LOGGED (`_FOLDS`); the next fork, or the chain's end, decides it (`_forked`), forking the
    chain where it is not on every path to that point.

    **A hand-off of the value** (`producer`'s, before the chain reaches its terminal) is read as
    the value walk reads it (rules 1 and 2, review 3 re-review 2, C-2; `_handed`): into a body
    we have, the calls it makes on its parameter fold here, at the hand-off's place, each path
    through the body its own; into code we do not have, every part a step sets is unknown on
    that path. Logged like a fold, so the next fork decides it by the same rule."""
    forked = False
    handed = _handed(producer, nexts, captures, context)
    for next_site, outcomes in _in_order(nexts, handed):
        if outcomes is not None:
            if terminal is not None:
                continue
            captures[_FOLDS] = (
                *captures.get(_FOLDS, ()),
                (next_site, parent, dict(captures), outcomes),
            )
            _apply(outcomes[0][1], captures, context, outcomes[0][0])
            continue
        if _chain_key(next_site) is None or _configures(next_site, context):
            captures[_FOLDS] = (
                *captures.get(_FOLDS, ()),
                (next_site, parent, dict(captures), None),
            )
            _fold_site(next_site, captures, context)
            if _reaches_terminal(next_site, context):
                terminal = next_site
                _mark_reached(next_site, context)
                _hold_executing_call(next_site, captures, context)
            same_object = _chain_key(next_site)
            if same_object is not None:
                # The value a configuring call returns may be handed on as it is (spec
                # 2026-09-21 §5): `handle(spec.topic("t"))`. Folded in place, the call is no
                # site `_walk` visits, so it is asked here, and a chain handed on ends here
                # as `_walk`'s does.
                handed_on = _continuations(next_site, captures, context)
                for consumer in handed_on:
                    for handed_captures in _configured_for(next_site, consumer, captures, context):
                        _continue(consumer, handed_captures, context)
                on_it = [s for s in context.by_receiver.get(same_object, []) if s is not next_site]
                forked_on_it, terminal = _fold_or_fork(
                    on_it, captures, terminal, context, _site_key(next_site), next_site
                )
                forked = forked or forked_on_it or bool(handed_on)
            continue
        forked = True
        for next_captures in _forked(next_site, captures, nexts, context, handed):
            _fold_site(next_site, next_captures, context)
            _walk(next_site, next_captures, terminal, context)
    return forked, terminal


# The paths a hand-off of the chain's value takes, as the value walk reads them
# (`values.HandOffs.of`): each one path's choices and the calls it gathered, or its reason.
_Outcomes = tuple[tuple[tuple[Any, ...], tuple[tuple[str, int], ...] | str], ...]


def _handed(
    producer: dict[str, Any] | None,
    nexts: Sequence[dict[str, Any]],
    captures: dict[str, Any],
    context: _ChainContext,
) -> list[tuple[dict[str, Any], _Outcomes]]:
    """The hand-offs of `producer`'s value after it, in ordinal order, each with the paths the
    value walk reads it to take (rules 1 and 2, review 3 re-review 2, C-2): `values.HandOffs`,
    the value walk's own code. A call the catalog itself reads (`_declared_use`) is not one: the
    walk reads it by its own words. An outcome whose gathered calls fold nothing (`_acts`) is
    the hand-off doing nothing, as a fold that changes nothing is no split."""
    if producer is None or context.hand_offs is None:
        return []
    value = _chain_key(producer)
    if value is None:
        return []
    method = str(producer["caller"])
    on_it = {_site_key(site) for site in nexts}
    by_ordinal: dict[int, dict[str, Any]] | None = None
    found: list[tuple[dict[str, Any], _Outcomes]] = []
    for ordinal, outcomes in context.hand_offs.of(
        method, int(str(value)), int(producer["ordinal"])
    ):
        if by_ordinal is None:
            by_ordinal = {int(site["ordinal"]): site for site in context.sites}
        site = by_ordinal.get(ordinal)
        if site is None or (method, ordinal) in on_it or _declared_use(site, captures, context):
            continue
        if all(
            not isinstance(gathered, str)
            and not any(_acts(*_gathered_site(*call, context)) for call in gathered)
            for _, gathered in outcomes
        ):
            outcomes = (((), ()),)
        found.append((site, outcomes))
    return found


def _in_order(
    calls: Sequence[dict[str, Any]], handed: Sequence[tuple[dict[str, Any], _Outcomes]]
) -> list[tuple[dict[str, Any], _Outcomes | None]]:
    """The calls made on a value (None) and its hand-offs (their paths), in ordinal order."""
    merged: list[tuple[dict[str, Any], _Outcomes | None]] = [(call, None) for call in calls]
    if not handed:
        return merged
    merged.extend(handed)
    return sorted(merged, key=lambda entry: int(entry[0]["ordinal"]))


def _declared_use(site: dict[str, Any], captures: dict[str, Any], context: _ChainContext) -> bool:
    """Whether a call the chain's value is handed to is one the catalog itself reads — a root, a
    step, a terminal, or a consumer one of its joins declares — so the walk reads it by the
    catalog's words, never as a hand-off."""
    if _matching_step(site, context.steps) is not None:
        return True
    if _matching_root(site, context.roots) is not None:
        return True
    name = str(site["name"])
    if name in context.terminal_names or name in context.via_argument_names:
        return True
    filters = [join for join in context.via_argument_names.values() if join is not None]
    declared = captures.get(_CONTINUE)
    if isinstance(declared, _JoinFilter):
        filters.append(declared)
    return any(_joins(site, join) for join in filters)


def _gathered_site(
    method: str, ordinal: int, context: _ChainContext
) -> tuple[dict[str, Any], _ChainContext]:
    """The call `(method, ordinal)` a path gathered, with the context of the method it is in:
    a hand-off's body is read in its own frame, as the walk back reads a chain across methods."""
    at = context
    if method != context.caller and context.context_of is not None:
        at = context.context_of(method)
    return next(site for site in at.sites if int(site["ordinal"]) == ordinal), at


def _acts(site: dict[str, Any], context: _ChainContext) -> bool:
    """Whether folding `site` can change the chain (`_fold_site`): it matches a step, it is a
    member of an undeclared owner the catalog poisons, or it is a terminal."""
    return (
        _matching_step(site, context.steps) is not None
        or site["owner"] in context.undeclared_owners
        or _reaches_terminal(site, context)
    )


def _apply(
    gathered: tuple[tuple[str, int], ...] | str,
    captures: dict[str, Any],
    context: _ChainContext,
    trail: Sequence[Any] = (),
) -> None:
    """One path's calls folded into `captures`, in place, each in its own frame — or, where the
    path ended at a reason (a hand-off into code we do not have, a `cycle`), every part a step
    of the catalog sets made unknown (rule 2: never "nothing happened").

    **A call gathered inside a body a hand-off entered reads its arguments through that
    hand-off** (item 2 review, C2; concern 6): `trail` is the path's, and where it names the
    call that entered the body (`values.Path.entered_into`), a parameter argument of the call is
    read at the entering call's own argument, in its frame (`values.entered_position`) — the one
    rule the options reader and the Quartz binder read. So `setU(b, "/one")` and `setU(b,
    "/two")` from two callers each set their own uri, never both each. A body entered twice on
    one path whose entries hand the call different arguments, so that which one this call ran
    with is not known, leaves what the call sets unread."""
    if isinstance(gathered, str):
        _fold(captures, dict.fromkeys(context.step_parts, _unread(gathered)))
        return
    path = Path(tuple(trail)) if trail else None
    for call in gathered:
        site, at = _gathered_site(*call, context)
        if path is not None:
            bound = _read_through(site, path, context)
            if bound is None:
                scratch: dict[str, Any] = {}
                _fold_site(site, scratch, at)
                _fold(
                    captures,
                    {
                        field: _unread(NON_ENUMERABLE)
                        for field in scratch
                        if not field.startswith("\x00")
                    },
                )
                continue
            site = bound
        _fold_site(site, captures, at)
        if _reaches_terminal(site, at):
            _hold_executing_call(site, captures, at)


def _read_through(
    site: dict[str, Any], path: Path, context: _ChainContext
) -> dict[str, Any] | None:
    """`site` with each argument that is a parameter of the body it is in read where
    `values.read_through_hand_off` says — at the argument the call that entered the body handed
    in, stamped with that call's method and position, so it is read in the frame that handed it
    in — or None where that rule leaves an argument unread (the body entered twice with
    different arguments)."""
    assert context.values is not None
    arguments = list(site["arguments"] or [])
    for slot, argument in enumerate(arguments):
        if not isinstance(argument, Mapping) or argument.get("kind") != "parameter":
            continue
        position = read_through_hand_off(context.values, path, site, slot)
        if position is None:
            return None
        outer, outer_slot = position
        if outer is site:
            continue
        # `outer_slot` is the index of a WRITTEN argument (`values.argument_slots`), not a
        # catalog's position, so it is read as an index.
        outer_arguments = outer["arguments"] or []
        held = outer_arguments[outer_slot] if 0 <= outer_slot < len(outer_arguments) else None
        if held is None:
            continue
        arguments[slot] = _captured_at(
            _own_method(dict(held), dict(outer)), dict(outer), outer_slot
        )
    return {**site, "arguments": arguments}


def _unread(reason: str) -> Mapping[str, Any]:
    """What a part holds where the walk could not read it, and why: immutable, as every
    unresolved capture the walk writes is (`_POISONED`)."""
    return MappingProxyType({"kind": "unresolved", "reason": reason})


def _forked(
    use: dict[str, Any] | None,
    captures: dict[str, Any],
    siblings: Sequence[dict[str, Any]],
    context: _ChainContext,
    handed: Sequence[tuple[dict[str, Any], _Outcomes]] = (),
) -> list[dict[str, Any]]:
    """The captures a chain carries on to `use` (a fork, a consumer it is handed to, the call
    that sends the chain's request at its end (`_sends`), or None: the chain's end with no such
    call, whose use is the method's exit), one per path: rule 9 (spec 2026-11-02),
    by the value walk's own enumeration (`values.Flow.paths`), never a copy of it.

    Each call folded in place since the last fork (`_FOLDS`), and each hand-off of the value with
    the paths its body takes, is one event; a configuring call AFTER the use by ordinal that
    shares its `loop_group` (`siblings`), or a hand-off of the value there (`handed`), can run
    before a later run of the use, so it is one too. `Flow.paths` splits each event not on every path to the use, proves each side, makes a
    call on a configuring call's result run where that call did, collapses two or more counted
    splits, and caps the paths the chain holds (`_WIDTH`, with a walk back's). Each path's
    captures are rebuilt from those before the first event, folding what it gathered in order;
    a path that ended at a reason has every part its events set unknown (rule 2), its row
    `partial`. A fold that changed nothing is no split. Never a row dropped. The decisions are
    made once: each path carries on with no folds left to decide, and its choices on its trail
    (`_TRAIL`), counted by the value walk's rule (`_unsure`)."""
    folds = captures.get(_FOLDS, ())
    assert context.flow is not None
    flow = context.flow
    method = context.caller if use is None else str(use["caller"])
    used_at = None if use is None else int(use["ordinal"])
    inside = flow.inside(method, -1, used_at)
    base = {key: value for key, value in captures.items() if key != _FOLDS}
    # A fold that changed nothing (a void call no step names, which captures nothing) is no
    # split, as an event that changes nothing on any path is none in the value walk.
    after = [*(snapshot for _, _, snapshot, _ in folds[1:]), captures]
    events: list[tuple[int, _Outcomes, int | None]] = []
    # The use's window, as the value walk reads it (`Flow.inside`): a call folded in place after
    # the use by ordinal, outside its loop, runs only after it — `r = b.setUri("/b");
    # execute(b.build()); r.setUri("/c")` sends no request to `/c` (fix round 5, concern 1).
    outside = False
    for index, (site, parent, snapshot, outcomes) in enumerate(folds):
        if not inside(int(site["ordinal"])):
            outside = True
            continue
        if outcomes is None:
            changed = _without_rule_9(snapshot) != _without_rule_9(after[index])
            outcomes = (((), (_site_key(site),)),) if changed else (((), ()),)
        events.append((int(site["ordinal"]), outcomes, None if parent is None else parent[1]))
    events += [
        (int(site["ordinal"]), (((), (_site_key(site),)),), None)
        for site in siblings
        if used_at is not None
        and int(site["ordinal"]) > used_at
        and (_chain_key(site) is None or _configures(site, context))
        and inside(int(site["ordinal"]))
    ]
    # A hand-off of the value after the use in its loop is one more such call (review 3
    # re-review 3, N-2), read by the same `HandOffs` paths and the same `Flow.inside` test.
    events += [
        (int(site["ordinal"]), outcomes, None)
        for site, outcomes in handed
        if used_at is not None and int(site["ordinal"]) > used_at and inside(int(site["ordinal"]))
    ]
    if not events and not outside:
        return [base]
    held = captures.get(_WIDTH, 1)
    # The cap counts the WHOLE path, as the value walk's does (`_windowed`): every path this
    # chain split into at an earlier fork or across a continuation, and those of a walk back to
    # its root, whatever they set — the paths multiply whether or not a split counts.
    width = held * (1 if context.path is None else 2 ** split_sites(context.path))
    windows = flow.paths(method, None, events, used_at, use is None, context.counting, width)
    # Every event ran its first path, in place, and nothing was decided: the captures as folded.
    first = [outcomes[0] for _, outcomes, _ in events]
    if (
        not outside
        and all(not steps and not isinstance(gathered, str) for steps, gathered in first)
        and windows == (((), tuple(call for _, gathered in first for call in gathered)),)
    ):
        return [base]
    start = {key: value for key, value in folds[0][2].items() if key != _FOLDS} if folds else base
    variants: list[dict[str, Any]] = []
    for trail, gathered in windows:
        if isinstance(gathered, str):
            variant = dict(base)
            _fold(variant, dict.fromkeys(_parts_of(events, context), _unread(gathered)))
            variant[_UNPROVEN] = True
        else:
            variant = dict(start)
            _apply(gathered, variant, context, trail)
            if captures.get(_UNPROVEN):
                variant[_UNPROVEN] = True
        variant[_TRAIL] = (*captures.get(_TRAIL, ()), *trail)
        variant[_WIDTH] = held * len(windows)
        variants.append(variant)
    return variants


def _parts_of(
    events: Sequence[tuple[int, _Outcomes, int | None]], context: _ChainContext
) -> set[str]:
    """Every part the events' paths could set: what each gathered call folds, and every part a
    step sets for a path that ends at a reason — what a path past the cap leaves unread."""
    parts: set[str] = set()
    for _, outcomes, _ in events:
        for _, gathered in outcomes:
            if isinstance(gathered, str):
                parts.update(context.step_parts)
                continue
            scratch: dict[str, Any] = {}
            _apply(gathered, scratch, context)
            parts.update(field for field in scratch if not field.startswith("\x00"))
    return parts


def _unsure(captures: Mapping[str, Any], context: _ChainContext) -> bool:
    """Whether a chain end is inexact by rule 9: the choices its own walk made (`_TRAIL`), with
    the value walk's back to its root where it walked back, counted by the value walk's one
    rule (`values.inexact`), or a part on its path not read (`_UNPROVEN`)."""
    trail = (*captures.get(_TRAIL, ()), *(() if context.path is None else context.path.trail))
    return inexact(Path(trail)) or bool(captures.get(_UNPROVEN))


def _counts(
    site: Mapping[str, Any] | None,
    published: frozenset[str],
    steps: list[dict[str, Any]],
    undeclared_owners: tuple[str, ...],
    undeclared_poisons: tuple[str, ...],
) -> bool:
    """Whether a call `site` a split gathered counts for rows showing `published`
    (`values.counts_split`): the parts it sets are the capture names its step declares
    (`collects` as `collected`), or the poisons an undeclared member sets — the same data the
    walk folds; a call no step names passes through uncaptured (D02 §4) and sets none. A site
    this run cannot read sets parts not known, so it counts. A split is judged by every call
    its paths gather, and one whose path ends at a reason (a hand-off into code we do not have)
    counts whatever this says: its parts are not known (`values._counted`, review 3 re-review
    2, C-1)."""
    if site is None:
        return True
    step = _matching_step(dict(site), steps)
    if step is None:
        parts = set(undeclared_poisons) if site.get("owner") in undeclared_owners else set()
    else:
        parts = set(step["captures"])
        if step.get("collects"):
            parts.add(_COLLECTED_PART)
        if step.get("poisons"):
            parts.update(step["poisons"])
    return counts_split(parts, published)


def _without_rule_9(captures: dict[str, Any]) -> dict[str, Any]:
    """`captures` with the walk's own rule-9 bookkeeping taken out, as a row reads them."""
    return {key: value for key, value in captures.items() if key not in _RULE_9}


def _configured_for(
    site: dict[str, Any],
    consumer: dict[str, Any],
    captures: dict[str, Any],
    context: _ChainContext,
) -> list[dict[str, Any]]:
    """What `site`'s value carries when `consumer` takes it (ruling 4, spec 2026-10-30): a
    copy of `captures` with each call on that value made before `consumer` that configures
    it folded in, in ordinal order, with what is called on a configuring call's own result,
    which is the value again. A call configures the value as `_fold_or_fork` says: it is void,
    or it returns the object it was called on. So `spec = sink(t); spec.topic("x");
    handle(spec)` hands `handle` the topic; a call made after `consumer` never reaches it.

    One set of captures per path, as `_forked` decides them with `consumer` as the use (rule
    9): a configuring call on one branch is handed on with it and without it. A hand-off of the
    value before `consumer` folds what its body does, as `_fold_or_fork` reads it (C-2)."""
    handed = dict(captures)
    visited: set[Any] = set()

    def fold(producer: dict[str, Any], parent: tuple[str, int] | None) -> None:
        value = _chain_key(producer)
        if value is None or value in visited:
            return
        visited.add(value)
        calls = context.by_receiver.get(value, [])
        for call, outcomes in _in_order(calls, _handed(producer, calls, handed, context)):
            if call is site or call is consumer:
                continue
            if int(call["ordinal"]) >= int(consumer["ordinal"]):
                continue
            if outcomes is not None:
                handed[_FOLDS] = (*handed.get(_FOLDS, ()), (call, parent, dict(handed), outcomes))
                _apply(outcomes[0][1], handed, context, outcomes[0][0])
            elif _chain_key(call) is None or _configures(call, context):
                handed[_FOLDS] = (*handed.get(_FOLDS, ()), (call, parent, dict(handed), None))
                _fold_site(call, handed, context)
                fold(call, _site_key(call))

    fold(site, None)
    return _forked(consumer, handed, (), context)


def _hold_executing_call(
    site: dict[str, Any], captures: dict[str, Any], context: _ChainContext
) -> None:
    """The call that executes `site`'s built value, held in `captures` under
    `_EXECUTED_BY` for the chain's consumer — Ktor's `HttpStatement(builder, client)`,
    whose `client` argument `fluent` reads (`_client_of`). Only where exactly one call
    executes the value: a request handed to two would have two clients, and which one a
    row means is not known. That holds across methods too — a helper's request sent from
    two methods is two clients — and one executing call in another method is read in its
    own frame, since `_client_of` stamps the argument with that call's own site."""
    name = str(site["name"])
    if name not in context.via_argument_names:
        return
    executing = _executing_calls(site, context)
    if len(executing) != 1:
        return
    captures[_EXECUTED_BY] = executing[0]


def _continuations(
    site: dict[str, Any], captures: dict[str, Any], context: _ChainContext
) -> list[dict[str, Any]]:
    """The consumers that continue the chain from `site` (spec 2026-09-21 §5):
    every row in this caller taking `site`'s own chain key as an argument
    that matches a continuing join — the one the chain's root or a step
    declared (`via_argument_of … continue: true`, riding in `captures`), or
    the one a `terminal` entry of `site`'s own name declared (`build`'s
    `terminal_via_argument … continue: true`). Empty for every chain of
    every catalog that spells neither."""
    filters: list[_JoinFilter] = []
    declared = captures.get(_CONTINUE)
    if isinstance(declared, _JoinFilter):
        filters.append(declared)
    terminal = context.via_argument_names.get(str(site["name"]))
    if terminal is not None and terminal.continues:
        filters.append(terminal)
    found: list[dict[str, Any]] = []
    for join_filter in filters:
        for consumer in _consumers(site, context.sites, join_filter):
            if all(consumer is not seen for seen in found):
                found.append(consumer)
    return found


def _continue(consumer: dict[str, Any], captures: dict[str, Any], context: _ChainContext) -> None:
    """Continues the walk from `consumer` (spec 2026-09-21 §5): its own
    receiver ancestry first — `from("ch")` before `handle(sinkSpec)`, roots
    included — then the handed-on chain's captures on top (a poison the
    prefix set stays, `_fold`'s rule), then the consumer's own step, and on
    along its result chain, executable from here: the consumer IS the
    terminal, so a flow needs no `get()` declared to derive. The handed-on
    chain's `_CONTINUE` does not travel — the continued chain ends where it
    ends, unless the consumer's own step hands it on again."""
    continued = _prefix_captures(consumer, context, context.roots)
    _fold(continued, {field: value for field, value in captures.items() if field != _CONTINUE})
    _fold_bean_captures(continued, context)
    _fold_site(consumer, continued, context)
    _walk(consumer, continued, terminal=consumer, context=context)


def _reaches_terminal(site: dict[str, Any], context: _ChainContext) -> bool:
    """Whether `site` makes its chain executable: a plain terminal by name, or
    a `terminal_via_argument` one whose built value some executing call
    actually consumes — in this caller, or across returns and parameters
    (`_executing_calls`)."""
    name = str(site["name"])
    return name in context.terminal_names or (
        name in context.via_argument_names and _has_execute_join(site, context)
    )


def _fold_site(site: dict[str, Any], captures: dict[str, Any], context: _ChainContext) -> None:
    """Folds what one row the walk reached contributes into `captures`, in
    place: the captures and collected entries of the step it matches, or —
    where it matches none and its owner is one `undeclared_steps` names —
    the catalog's poisons for an unknown member (spec 2026-09-21 §5: an
    undeclared member of a flow definition is a `divert`). A terminal is a
    declared word too, so a terminal-named row on a listed owner poisons
    nothing. Every other unmatched row passes through uncaptured (D02
    §4)."""
    step = _matching_step(site, context.steps)
    if step is None:
        if site["owner"] in context.undeclared_owners and not _reaches_terminal(site, context):
            _fold(captures, dict.fromkeys(context.undeclared_poisons, _POISONED))
        return
    # Last wins (D02 §4): a repeated step overwrites its own earlier
    # capture here, in visitation order, with no extra bookkeeping.
    # `site`'s own arguments are what a `when` guard (D02 §2's
    # `fluent` style) reads, so the guard is evaluated here, in
    # `_resolve_captures`'s caller, rather than inside it.
    folded = _step_captures(step, site)
    # Spec 2026-09-21 §5 and fix round 1 (finding 3): a link's meaning depends
    # on where it sits. A handler captured AFTER a link the chain holds READS
    # the linked channel (the DSL subscribes the next endpoint to it —
    # `_READS_LINK` keeps the link's value, readable or not, because an
    # unreadable link before the handler still means the handler reads
    # SOMETHING other than the wire or the source); a link captured AFTER a
    # handler is that handler's OUTPUT channel (`_LINK_SENDER` holds it) and
    # leaves what the handler read untouched.
    if "channel_link" in folded:
        if "handler" in captures:
            captures[_LINK_SENDER] = captures["handler"]
        else:
            captures.pop(_LINK_SENDER, None)
    elif "handler" in folded and "channel_link" in captures:
        captures[_READS_LINK] = captures["channel_link"]
    _fold(captures, folded, step["repeats"])
    if step["continue_via"] is not None:
        captures[_CONTINUE] = step["continue_via"]
    # F5 §6.2 (W29): a `collects` step ACCUMULATES instead, because the thing it
    # reads is repeatable — a request may carry any number of headers, and
    # last-wins would keep only the final one and silently claim it was the only
    # one. Appended to a tuple rather than a list so each branch of a fork gets
    # its own value by copy, exactly as `dict(captures)` in `_walk` gives each
    # branch its own captures.
    collected = _step_collects(step, site)
    if collected:
        previous = captures.get(_COLLECTED) or ()
        captures[_COLLECTED] = (*previous, *collected)
    # `OI-73`: a step whose captured argument IS a lambda takes its captures from
    # the lambda's own body. `uri(b -> b.path("/x").queryParam("q", term).build())`
    # is the idiomatic way to build a URL with query parameters, and the address
    # is the row's identity — without this the row derives with `path` NULL and a
    # real outbound call has no address at all.
    _fold_lambda_captures(captures, context)
    # Spec 2026-09-21 §4: a step whose captured argument is a BEAN reference
    # takes its value from the bean — its name, or the captures of its own
    # chain — resolved here, where the step folded, so a later setter's
    # literal overrides it exactly as it overrides any earlier capture.
    _fold_bean_captures(captures, context)


def _fold(captures: dict[str, Any], folded: dict[str, Any], repeats: Sequence[str] = ()) -> None:
    """Last wins (D02 §4), except for a field a catalog poison already holds:
    `_POISONED` stays to the chain's end, so the `handle` after a `divert`
    never becomes the row's handler (spec 2026-09-21 §5, §0b A5). A guard's
    own `_UNRESOLVED_ARGUMENT` is not a poison and is overwritten as it always
    was. A field the step `repeats` is added to instead (`_appended`)."""
    for field, value in folded.items():
        if captures.get(field) is _POISONED:
            continue
        captures[field] = _appended(captures.get(field), value) if field in repeats else value


def _accumulate(captures: dict[str, Any], folded: dict[str, Any], repeats: Sequence[str]) -> None:
    """`captures.update(folded)` for the walk back across a producer chain, with the fields
    the step `repeats` added to instead of overwritten."""
    for field, value in folded.items():
        captures[field] = _appended(captures.get(field), value) if field in repeats else value


def _appended(earlier: Any, value: Any) -> Any:
    """What a repeating field holds after one more call (spec 2026-10-30 §3g item 1): a
    tuple, oldest first, so each branch of a fork keeps its own by copy, as `_COLLECTED`
    does. A catalog poison is the value itself, not an entry to add to, so it replaces the
    tuple and stays (`_fold`)."""
    if value is _POISONED:
        return value
    if earlier is None:
        return (value,)
    return (*earlier, value) if isinstance(earlier, tuple) else (earlier, value)


def _matching_root(site: dict[str, Any], roots: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """The first declared root `site` is a call to: its owner, its name, and — where
    the root declares a `descriptor` — its parameter types (`_same_overload`)."""
    return next(
        (
            root
            for root in roots
            if site["owner"] in root["owners"]
            and site["name"] == root["method"]
            and _same_overload(root, site)
        ),
        None,
    )


def _same_overload(entry: dict[str, Any], site: dict[str, Any]) -> bool:
    """Whether `site` is the overload `entry` declares — every overload where the
    entry declares no `descriptor`, else the one whose PARAMETER TYPES are the
    declared ones. The parameter portion alone, `single_call._matching_method`'s
    own rule (F2 §4.1): a method is identified by its name and parameter types,
    and a return type moves between framework releases without a caller's source
    changing — ten `spring-kafka-template` rows once matched nothing in a 2.x
    module for exactly that."""
    declared = entry["descriptor"]
    if declared is None:
        return True
    recorded = site.get("descriptor")
    return recorded is not None and parameter_types(declared) == parameter_types(str(recorded))


def _validated_descriptor(entry: dict[str, Any], catalog: Catalog, where: str) -> str | None:
    """An entry's optional `descriptor`, refused unless it is spelled the way the
    extractor records one — a string opening with `(` and closing its parameter
    list — because a descriptor no call site can ever equal matches nothing, and
    an overload declared that way silently derives nothing (the `single_call`
    refusal, for its reason). The message names no language: `descriptor` is
    whatever the module's own extractor records at `target.descriptor`."""
    declared = entry.get("descriptor")
    if declared is None:
        return None
    if not (isinstance(declared, str) and declared.startswith("(") and ")" in declared):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{where}` entry `{entry.get('method')}` "
            f"declares `descriptor: {declared!r}`, which is not a method descriptor — its "
            f"parameter portion is compared against a call site's own `target.descriptor`, "
            f"so it must be spelled the way the extractor records one, opening with `(` "
            f"(spec 2026-09-21 §5)"
        )
    return declared


def _validated_repeats(step: dict[str, Any], catalog: Catalog) -> tuple[str, ...]:
    """A step's optional `repeats`, the captured fields it accumulates (spec 2026-10-30 §3g
    item 1): a list of names, each a capture the same step declares and each read off an
    argument position. A name the step does not capture would accumulate nothing, and a
    literal capture has no call to add up, so either would load and do nothing, silently."""
    declared = step.get("repeats")
    if declared is None:
        return ()
    captures = _merged_captures(step)
    if not isinstance(declared, list) or not all(isinstance(name, str) for name in declared):
        raise CatalogError(
            f"loading catalog {catalog.source}: step `{step.get('method')}` declares "
            f"`repeats: {declared!r}`, which is not a list of captured field names "
            f"(spec 2026-10-30 §3g item 1)"
        )
    for name in declared:
        if name not in captures:
            raise CatalogError(
                f"loading catalog {catalog.source}: step `{step.get('method')}` declares "
                f"`repeats: [{name}]` but captures no `{name}` — it can only accumulate a "
                f"field its own `captures` reads (spec 2026-10-30 §3g item 1)"
            )
        if not _ARG_REFERENCE.match(str(captures[name])):
            raise CatalogError(
                f"loading catalog {catalog.source}: step `{step.get('method')}` declares "
                f"`repeats: [{name}]` but captures `{name}: {captures[name]!r}`, which does "
                f"not read an argument — only an `argN` read has one value per call to add "
                f"up (spec 2026-10-30 §3g item 1)"
            )
    return tuple(declared)


def _validated_collects(step: dict[str, Any], catalog: Catalog) -> dict[str, Any] | None:
    """A step's optional `collects` (F5 §6.2, W29), refused unless it is `{kind, value,
    [name]}` with `kind` a word, `value` an `argN` position and `name` either an `argN`
    position or a literal name (a non-empty string). Anything else would load and collect
    nothing, or collect under a label nobody wrote. A literal spelled `argN` is a position:
    the two spellings share one key, and the position wins."""
    declared = step.get("collects")
    if declared is None:
        return None
    name = declared.get("name") if isinstance(declared, dict) else None
    if (
        not isinstance(declared, dict)
        or not set(declared) <= {"kind", "name", "value"}
        or not (isinstance(declared.get("kind"), str) and declared["kind"])
        or not _ARG_REFERENCE.match(str(declared.get("value")))
        or ("name" in declared and not (isinstance(name, str) and name))
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: step `{step.get('method')}` declares "
            f"`collects: {declared!r}`, which is not `{{kind, value: argN, name: argN or a "
            f"literal name}}` (F5 §6.2)"
        )
    return dict(declared)


def _validated_receiver_arg(step: dict[str, Any], catalog: Catalog) -> int | None:
    """A step's optional `receiver_arg`, refused unless it is an argument index — a
    non-negative integer, and not a boolean, which Python counts as one. An index no call
    site can carry joins nothing, and a step declared that way would load and silently
    never be reached (spec 2026-10-26 §3c)."""
    declared = step.get("receiver_arg")
    if declared is None:
        return None
    if isinstance(declared, bool) or not isinstance(declared, int) or declared < 0:
        raise CatalogError(
            f"loading catalog {catalog.source}: step `{step.get('method')}` declares "
            f"`receiver_arg: {declared!r}`, which is not an argument index — it names the "
            f"argument the step's receiver arrives as, a non-negative integer (spec "
            f"2026-10-26 §3c)"
        )
    return declared


def _validated_returns_receiver(entry: dict[str, Any], catalog: Catalog, kind: str) -> bool:
    """A step's or terminal's optional `returns_receiver`, refused unless it is a boolean.
    A string or a number would read as truthy and flag a call no evidence showed returns
    its own receiver, which joins calls that are not one chain (ruling 4, spec
    2026-10-30)."""
    declared = entry.get("returns_receiver", False)
    if not isinstance(declared, bool):
        raise CatalogError(
            f"loading catalog {catalog.source}: {kind} `{entry.get('method')}` declares "
            f"`returns_receiver: {declared!r}`, which is not true or false — it says the "
            f"call returns the object it was called on (ruling 4, spec 2026-10-30)"
        )
    return declared


def _configures(site: dict[str, Any], context: _ChainContext) -> bool:
    """Whether `site` returns the object it was called on (ruling 4, spec 2026-10-30): the
    step it matches, or the terminal it names, is declared `returns_receiver: true`. Such a
    call configures that object, so the walk folds it, and what is called on its result,
    into the chain in place, as it folds a void setter, instead of forking."""
    if _matching_step(site, context.receiver_terminals) is not None:
        return True
    step = _matching_step(site, context.steps)
    return step is not None and step["returns_receiver"]


def configuring_calls(
    catalog: Catalog, sites: Iterable[Mapping[str, Any]]
) -> frozenset[tuple[str, str, str]]:
    """The `(owner, name, descriptor)` of each of `sites` that a step or terminal of
    `catalog` declares `returns_receiver: true`, in the site's own spelling — the exact
    overload the step matched, never every overload of its name: the set the value walk's chain
    reader takes as `configuring` (ruling 4, spec 2026-10-30, the backward half). Matched
    as the forward walk matches a step (`_matching_step`), so the two walks agree on which
    calls configure a chain."""
    _, _, steps = _declared_entries(catalog)
    flagged = [step for step in steps if step["returns_receiver"]]
    terminals = _terminal_index(catalog.matches.get("terminal", []), catalog)[2]
    if not flagged and not terminals:
        return frozenset()
    methods = {str(entry["method"]) for entry in (*flagged, *terminals)}
    return frozenset(
        (str(site["owner"]), str(site["name"]), str(site.get("descriptor")))
        for site in sites
        if str(site["name"]) in methods
        and (
            _matching_step(dict(site), flagged) is not None
            or _matching_step(dict(site), terminals) is not None
        )
    )


def _void_calls(index: ValueIndex) -> frozenset[tuple[str, str, str]]:
    """Every call of the module that returns nothing (D00 §5: `result` null), as `(owner, name,
    descriptor)`: inside a body the chain's value is handed to, such a call on it configures it,
    as a void call in the chain's own method does (`_walk`). A construction is not one: it makes
    its value."""
    return frozenset(
        (str(site["owner"]), str(site["name"]), str(site.get("descriptor")))
        for site in index.sites.values()
        if site.get("result") is None and site["name"] != "<init>"
    )


def _receiver_of(site: dict[str, Any], extension_steps: dict[str, list[dict[str, Any]]]) -> Any:
    """The value id `site` joins a chain through (spec 2026-10-26 §3c): its own `receiver`,
    or — where it matches a step declaring `receiver_arg: N` — argument N's value id. An
    extension function compiles to a STATIC method, so `HttpRequestKt.url(builder, "…")`
    has a null `receiver` and the builder it extends is argument 0, an `instance`
    whose `source` is the builder's id. The step's owner and descriptor still decide the
    match, so a same-named call anywhere else joins as it always did. An argument carrying
    no `source` joins nothing, as a null `receiver` does.

    The FORWARD walk's join: a step is reached from the chain it extends. The backward
    prefix walk (`_prefix_captures`) still reads each producer's own `receiver`, so it
    stops at an extension call, as it stops at any static call."""
    candidates = extension_steps.get(str(site["name"]))
    if candidates:
        step = _matching_step(site, candidates)
        if step is not None:
            argument = _arg_at(site["arguments"], step["receiver_arg"])
            return None if argument is None else argument.get("source")
    return site["receiver"]


def _matching_step(site: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one declared step matching `site` — the whole entry, `captures`
    and its optional `when` guard together, since evaluating the guard
    (D02 §2's `fluent` style) needs `site`'s own arguments, read by
    `_step_captures` in `_walk` where they are at hand — or None where
    nothing does:
    "unmatched steps pass through uncaptured" (D02 §4). An owner-less step
    matches any owner; `_validate_steps` already refused any catalog where
    more than one entry could match the same row, so at most one candidate
    here ever applies."""
    name = str(site["name"])
    return next(
        (
            step
            for step in steps
            if step["method"] == name
            and (step["owners"] is None or site["owner"] in step["owners"])
            and _same_overload(step, site)
        ),
        None,
    )


def _validate_steps(steps: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a catalog where two step entries share a method name with no
    `owner` telling them apart — silent last-wins would hide exactly the bug
    it is meant to catch (`ports/catalogs.py`'s own discipline: an unchecked
    value does not stay in the file). Two entries are distinguishable only
    when BOTH declare an `owner` and the owners differ — or, sharing an
    owner, when BOTH declare a `descriptor` and the parameter types differ
    (spec 2026-09-21 §5); an owner-less entry matches every owner, and a
    descriptor-less one every overload, so either collides with any sibling
    regardless of what that sibling declares."""
    by_method: dict[str, list[dict[str, Any]]] = {}
    for step in steps:
        by_method.setdefault(step["method"], []).append(step)
    for method, group in by_method.items():
        if len(group) < 2:
            continue
        # Two entries are distinguishable only when both declare owners and no
        # owner is shared. Sets rather than values, because a list may now name
        # several (§3.1): `[JmsTemplate, JmsOperations]` beside `[JmsOperations]`
        # is two entries that both match a `JmsOperations` receiver, which is the
        # same silent last-wins this refusal exists to prevent — a scalar pair
        # could only collide by being equal. Two entries sharing an owner are
        # still distinguishable when BOTH declare a `descriptor` and the
        # descriptors differ (spec 2026-09-21 §5: the `handle` overloads on one
        # definition type); one of them declaring none would match every
        # overload, which is the same silent last-wins.
        overlapping = any(
            _overlapping_owners(first["owners"], second["owners"])
            and not _distinct_overloads(first, second)
            for index, first in enumerate(group)
            for second in group[index + 1 :]
        )
        if overlapping:
            raise CatalogError(
                f"loading catalog {catalog.source}: steps named `{method}` need distinct "
                f"`owner`s or distinct `descriptor`s to tell them apart (D02 §4's fluent "
                f"style)"
            )


def _overlapping_owners(first: tuple[str, ...] | None, second: tuple[str, ...] | None) -> bool:
    return first is None or second is None or bool(set(first) & set(second))


def _distinct_overloads(first: dict[str, Any], second: dict[str, Any]) -> bool:
    return (
        first["descriptor"] is not None
        and second["descriptor"] is not None
        and parameter_types(first["descriptor"]) != parameter_types(second["descriptor"])
    )


def _validate_captures(
    entries: list[dict[str, Any]], catalog: Catalog, *, allow_when: bool
) -> None:
    """Refuses a catalog whose `url`/`body`/`response`/`channel`/`host`/`port` capture does
    not name a call-site position (`ports/catalogs.py`'s own discipline
    again: an unchecked value does not stay in the file).

    These four fields address an argument by position, and anything that is
    not `argN` — a typo, a bare number, a field name — silently captures
    nothing: the row still derives, with the payload column NULL and the url
    unresolved, which is indistinguishable from a call site that genuinely
    carries neither. A capture out of *range* is a different answer and
    cannot be checked here, because the range belongs to each matched call
    site rather than to the catalog; ruling I1 already covers it at derive
    time, where the site is known.

    `url`/`channel` exclusivity is NOT checked here, per entry — that is
    `_validate_url_channel_exclusivity`'s own job, over the UNION of every
    root's and every step's own captures (fix round 1: a per-entry-only
    check let `channel` on one step and `url` on a DIFFERENT step load with
    no error at all, silently discarding the url capture at derive time —
    mutation-proven against a real okhttp-shaped probe).

    `when` (D02 §2's `fluent` style) is a STEP's own guard — a root starts
    the chain, with no prior capture a guard could ever condition, so
    `allow_when=False`
    (roots) refuses ANY declared `when` outright, well-formed or not;
    `allow_when=True` (steps) instead checks the guard is exactly `{arg:
    int, equals: str}`. Both checked here, at the same load-time pass,
    rather than only discovered the first time a call site reaches a
    misplaced or malformed guard."""
    for entry in entries:
        for field, value in entry["captures"].items():
            # N8's list form: a reference beside `absent` and `case`, each checked, because a
            # misspelt one would load and read every row as GET.
            if field == "http_method" and _is_verb_list(value) and not _valid_verb_list(value):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`http_method: {value!r}` — a verb list reads `{{keyword: name}}` or "
                    f"`{{arg: N, keyword: name}}` beside `absent: <verb>` and `case: "
                    f"{'|'.join(_VERB_CASES)}` (D02 §2's `fluent` style)"
                )
            # `{bean_via: argN}` is a position too (spec 2026-09-21 §4): the
            # argument at it is read as a bean reference rather than as the
            # value itself — the container hop, `channel: {bean_via: arg0}`.
            if field in _ARGUMENT_FIELDS and not (
                _capture_reference(value) is not None or _valid_bean_via(value)
            ):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`{field}: {value}`, which is not a call-site position — an argument "
                    f"capture reads `argN`, `{{keyword: name}}`, `{{arg: N, keyword: name}}` "
                    f"or `{{{_BEAN_VIA}: argN}}` (D02 §4's fluent style)"
                )
            # Spec 2026-09-21 §4: the two consumer captures, each `argN` or its
            # one literal spelling — anything else is a typo that would
            # silently capture nothing, the same reason the check above exists.
            if field == "handler" and not (
                _capture_reference(value) is not None or value == _HANDLER_NONE
            ):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`handler: {value}` — a handler reads `argN` or is the literal "
                    f"`{_HANDLER_NONE}` (spec 2026-09-21 §5's `discard`)"
                )
            if field in _CHANNEL_NAME_FIELDS and not (
                _ARG_REFERENCE.match(str(value)) or _valid_bean_via(value)
            ):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry['method']}` captures "
                    f"`{field}: {value!r}` — a channel name reads `argN` or "
                    f"`{{{_BEAN_VIA}: argN}}` (spec 2026-09-21 §4, §5)"
                )
        when = entry.get("when")
        if when is None:
            continue
        if not allow_when:
            raise CatalogError(
                f"loading catalog {catalog.source}: root `{entry['method']}` declares "
                f"`when` — `when` guards steps only; a root has no prior chain to guard "
                f"(D02 §2's `fluent` style)"
            )
        if not _valid_when(when):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry['method']}` declares "
                f"`when: {when!r}`, which must be `{{arg: int, equals: str}}` exactly "
                f"(D02 §2's `fluent` style, the value-guarded step)"
            )


def _valid_when(when: Any) -> bool:
    """Whether a declared `when` guard is exactly `{arg: int, equals:
    str}` — no missing key, no extra key, no wrong-typed value."""
    return (
        isinstance(when, dict)
        and set(when) == _WHEN_KEYS
        and isinstance(when.get("arg"), int)
        and isinstance(when.get("equals"), str)
    )


def _valid_bean_via(value: Any) -> bool:
    """Whether a capture value is exactly `{bean_via: argN}` (spec 2026-09-21
    §4) — the shape `_resolve_captures` holds as a bean reference and
    `_fold_bean_captures` resolves."""
    return (
        isinstance(value, dict)
        and set(value) == {_BEAN_VIA}
        and _ARG_REFERENCE.match(str(value[_BEAN_VIA])) is not None
    )


def _validated_compose(
    root: dict[str, Any], catalog: Catalog
) -> tuple[str, tuple[str, ...], str] | None:
    """A root's `compose:` as `(field, halves, join)` (spec 2026-09-21 §4):
    exactly one field naming a non-empty list of halves, beside a `join`
    string — or None for the root that declares none. Refused otherwise,
    because a malformed composition would derive `path` NULL on every chain
    from the root with nothing saying why."""
    compose = root.get("compose")
    if compose is None:
        return None
    fields = [key for key in compose if key != "join"] if isinstance(compose, dict) else []
    halves = compose.get(fields[0]) if len(fields) == 1 else None
    if (
        halves is None
        or not isinstance(compose.get("join"), str)
        or not isinstance(halves, list)
        or not halves
        or not all(isinstance(half, str) for half in halves)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{root['method']}` declares "
            f"`compose: {compose!r}`, which must be `{{<field>: [half, …], join: str}}` "
            f"exactly (spec 2026-09-21 §4)"
        )
    return str(fields[0]), tuple(str(half) for half in halves), str(compose["join"])


def _validated_method_annotation(
    root: dict[str, Any], catalog: Catalog
) -> tuple[str, str, str] | None:
    """A root's `method_annotation:` as `(annotation descriptor, arg, into)`
    (spec 2026-09-21 §4): the constructing method's own annotation, the
    attribute to read and the capture field it fills — exactly those three
    strings, or None for the root that declares none. `annotation` is
    converted to the SCIP form the annotation index is keyed in, once here."""
    declared = root.get("method_annotation")
    if declared is None:
        return None
    if (
        not isinstance(declared, dict)
        or set(declared) != {"annotation", "arg", "into"}
        or not all(isinstance(declared[key], str) and declared[key] for key in declared)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{root.get('method')}` declares "
            f"`method_annotation: {declared!r}`, which must be `{{annotation, arg, into}}` "
            f"exactly (spec 2026-09-21 §4)"
        )
    return _catalog_symbol(declared["annotation"]), declared["arg"], declared["into"]


def _method_annotation_capture(root: dict[str, Any], context: _ChainContext) -> dict[str, Any]:
    """The capture a root's `method_annotation` reads off the constructing
    method (spec 2026-09-21 §4): `{into: <string argument>}` where the method
    carries the annotation with that attribute as a string literal —
    `@ServiceActivator(inputChannel = "orders")` on the factory method that
    builds the outbound handler — and nothing at all otherwise. Absent is no
    claim: the chain then derives exactly as it would without the word."""
    if root["method_annotation"] is None:
        return {}
    annotation, arg, into = root["method_annotation"]
    for used, args in context.annotations.get(context.caller, []):
        if used == annotation and isinstance(args.get(arg), str):
            return {into: {"kind": "string", "value": args[arg]}}
    return {}


def _fold_bean_captures(captures: dict[str, Any], context: _ChainContext) -> None:
    """Replaces every captured value that is a bean REFERENCE (`_resolve_captures`'
    `bean_via` marker) with what the bean answers, in place (spec 2026-09-21
    §3a, §4): on `channel_link`, the bean's NAME as a string argument — the
    channel it is registered under, which is what a `read_by` edge names too;
    on any other field, the value the bean's own chain captured under that
    field (`_bean_chain_capture` — the container hop). A reference nothing
    resolves reads as the compiler's own `unresolved` kind, with the reason,
    which every downstream reader already answers as a read failure — and NOT
    as `_POISONED`: a bean the fold could not name is this setter's own
    failure, and a later `setOutputChannelName("x")` is the setter the
    framework honours, so it must be free to override it.

    One hop only: in the collecting context (`beans` None) a reference is not
    followed — the field is `_POISONED` there — and a container built in a
    third bean is unresolved (§4)."""
    for field, value in list(captures.items()):
        if not isinstance(value, dict) or value.get("kind") != _BEAN_VIA:
            continue
        if context.beans is None:
            # The second hop (§4): a statement about the chain, not a read
            # failure a later setter lifts — the container's own destination
            # lives in a third bean this walk does not reach.
            captures[field] = _POISONED
            continue
        if value.get("caller") != context.caller:
            # A parameter index inside a lambda body is into the LAMBDA's signature.
            captures[field] = _unresolved_bean(NOT_READABLE)
            continue
        bean = _bean_reference(value.get("argument"), context)
        if bean is None:
            captures[field] = _unresolved_bean(NOT_READABLE)
        elif isinstance(bean, Unresolved):
            captures[field] = _unresolved_bean(_BEAN_REASONS[bean.reason])
        elif field in _CHANNEL_NAME_FIELDS:
            captures[field] = {"kind": "string", "value": bean.name}
        else:
            captures[field] = _bean_chain_capture(bean, field, context)


# Why the bean table did not name one bean, as the value walk's reason (ruling 2026-11-05: one
# reason list, `values._REASONS`). `none`: no recipe of the module answers, so the container
# makes the value — what the walk answers for a container-filled parameter with no recipe.
# `UNREAD`: the one candidate's hierarchy goes into code that is not scanned.
_BEAN_REASONS = {"none": EXTERNAL, "ambiguous": NON_ENUMERABLE, UNREAD: EXTERNAL}


def _unresolved_bean(reason: str) -> dict[str, Any]:
    """The compiler's own `unresolved` shape (`_UNRESOLVED_ARGUMENT`), with one of
    the value walk's reasons — a fresh mapping, so `_fold` overwrites it as it does
    any read failure that is not a catalog poison."""
    return {"kind": "unresolved", "reason": reason}


def _bean_reference(
    argument: dict[str, Any] | None, context: _ChainContext
) -> BeanRef | Unresolved | None:
    """The bean one argument names (spec 2026-09-21 §3a), by the two shapes a
    reference takes in a factory method: the caller's own injected parameter —
    `{kind: parameter, value: i}`, read off the declared signature for its
    erased type, name and qualifier — or the RESULT of a direct call, in this
    same caller, to a declaring method (`bean_called`; the call's target joined
    to its symbol through `method_descriptor`, the same arithmetic every
    caller-to-callee join uses). Anything else — a field, a literal, a call to
    a method that declares no bean — is None: the code is there and this fold
    does not follow it. Only ever called with a bean table in hand
    (`_fold_bean_captures` answers the collecting context's case before
    reaching here); a context without one resolves nothing."""
    if context.beans is None or argument is None:
        return None
    if argument.get("kind") == "parameter" and isinstance(argument.get("value"), int):
        return injected_bean(
            context.beans,
            context.caller,
            context.facts.caller_parameters,
            int(argument["value"]),
            context.catalog.bean_model,
        )
    source = argument.get("source")
    if source is None:
        return None
    producer = next((site for site in context.sites if _chain_key(site) == source), None)
    if producer is None or producer.get("owner") is None or producer.get("descriptor") is None:
        return None
    bare = method_descriptor(
        str(producer["owner"]), str(producer["name"]), str(producer["descriptor"])
    )
    full = context.method_symbols.get(bare)
    return context.beans.bean_called(full) if full is not None else None


def _bean_chain_capture(bean: BeanRef, field: str, context: _ChainContext) -> Any:
    """What a referenced bean's own chain captured under `field` (spec
    2026-09-21 §4's container hop): the bean's declaring method's sites,
    walked from each `beans:` root they hold with a fresh capture dict and a
    COLLECTING context — the same walk, the same steps and poisons, recording
    each chain end's captures instead of deriving — and the value under
    `field` where every end that captured one agrees. No declaring method, no
    root in it, no end capturing the field, or two ends disagreeing, is the
    `unresolved` kind with the reason: the adapter's destination is then unread
    (`path` NULL), never guessed from one of several containers' queues."""
    if bean.method is None:
        # A channel the container makes under its name: no code of the module builds it.
        return _unresolved_bean(EXTERNAL)
    sites = context.by_caller.get(bare_descriptor(bean.method), [])
    by_receiver: dict[Any, list[dict[str, Any]]] = {}
    for site in sites:
        by_receiver.setdefault(site["receiver"], []).append(site)
    collected: list[dict[str, Any]] = []
    collecting = replace(
        context,
        caller=bean.method,
        sites=sites,
        by_receiver=by_receiver,
        facts=replace(
            context.facts,
            caller_call_sites=sites,
            caller_parameters=context.all_parameters.get(bean.method, ()),
        ),
        beans=None,
        collect=collected,
    )
    for site in sites:
        root = _matching_root(site, context.bean_roots)
        if root is None:
            continue
        captures = {
            **_prefix_captures(site, collecting),
            **_resolve_captures(root["captures"], site),
        }
        _fold_bean_captures(captures, collecting)
        _walk(site, captures, terminal=None, context=collecting)
    values = [_literal_of(field, end, collecting) for end in collected if field in end]
    if not values:
        # No chain, or no end captured the field: the code is there, and the setters that set
        # a field are an open set, so "nothing sets it" is not proven.
        return _unresolved_bean(NOT_READABLE)
    if any(value != values[0] for value in values[1:]):
        return _unresolved_bean(NON_ENUMERABLE)
    return values[0]


def _literal_of(field: str, end: dict[str, Any], context: _ChainContext) -> Any:
    """What one chain end of a referenced bean captured under `field`, READ IN
    THAT BEAN'S OWN METHOD (fix round 1, finding 1) and handed back as a
    literal-shaped argument carrying no value id: value ids are per method
    (D00 §5), so a `source` the container's chain captured must never reach
    the adapter's `_derive`, where the field ladder's getter join and the
    `channel_via` ladder would search the ADAPTER method's sites for it — a
    same-numbered value there is unrelated, and reading it fabricates.

    So the read `_derive` would do runs here, against the collecting
    context's own facts: the field ladder (`_address_read`), then for a
    destination the array read and the end's own `channel_via` ladder,
    exactly as `_derive` orders them. The answer is a `string`, an `array`
    whose elements are strings (an unreadable element stays an `unresolved`
    element, so the adapter's read degrades as `channels_of` always has), a
    catalog poison as itself, or `unresolved`."""
    value = end[field]
    if value is _POISONED:
        return _POISONED
    argument = _address_read(value, context)
    if field != "channel":
        text = _string_value(argument)
        return (
            {"kind": "string", "value": text}
            if text is not None
            else _unresolved_bean(NOT_READABLE)
        )
    found: Sequence[tuple[str | None, str | None, str]] = channels_of(argument)
    forms = end.get("channel_via") or []
    if found[0][2] != "resolved" and forms:
        # **The backward walk, in the COLLECTING context** (spec §2b, Task 9) — and the
        # context is the whole point of this function. `_captured_at` stamped the capture
        # with the site it was read at, which is a site of the method that COLLECTED it, so
        # the position resolved here is that method's and never the adapter's. Resolving it
        # in the adapter's context would read a same-numbered value of an unrelated method
        # and publish it as a destination; `test_a_same_numbered_value_in_the_ADAPTERS_
        # method_is_not_the_containers_queue` is the guard, and it was written before this
        # line changed for exactly that reason.
        found = _walked_channels(argument, context, forms) or found
    elements = [
        {"kind": "string", "value": path}
        if resolution == "resolved" and path is not None
        else _unresolved_bean(NOT_READABLE)
        for _, path, resolution in found
    ]
    return elements[0] if len(elements) == 1 else {"kind": "array", "elements": elements}


def _undeclared_steps(
    matches: dict[str, Any], catalog: Catalog
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """`matches.undeclared_steps` as `(owners, poisons)` (spec 2026-09-21 §5:
    an undeclared member of a flow definition is a `divert`), both empty for
    a catalog declaring none. `owner` is one type or a list (§3.1), converted
    to SCIP form once here; `poisons` a non-empty list of field names,
    checked against the catalog's captures by `_validate_poisons`."""
    declared = matches.get("undeclared_steps")
    if declared is None:
        return (), ()
    poisons = declared.get("poisons") if isinstance(declared, dict) else None
    if (
        not isinstance(declared, dict)
        or set(declared) != {"owner", "poisons"}
        or not isinstance(poisons, list)
        or not poisons
        or not all(isinstance(field, str) for field in poisons)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `undeclared_steps` must be "
            f"`{{owner: <type|[types]>, poisons: [field, …]}}` exactly, got {declared!r} "
            f"(spec 2026-09-21 §5)"
        )
    owners = catalog_symbols(declared["owner"], f"{catalog.source}: undeclared_steps.owner")
    return owners, tuple(str(field) for field in poisons)


def _validate_poisons(
    roots: list[dict[str, Any]],
    steps: list[dict[str, Any]],
    undeclared_poisons: tuple[str, ...],
    catalog: Catalog,
) -> None:
    """Refuses a poison naming a field no root, step or composition of this
    catalog captures (spec 2026-09-21 §4's `poisons:`, on a step or under
    `undeclared_steps`): a field nobody captures cannot be made unreadable,
    so such a name is a typo the walk would carry silently as a key nothing
    reads. The same check also keeps a poison off the ladder keys
    (`channel_via`, `url_via`), whose readers iterate a list and cannot read
    a poison — the case `_step_captures`' guard-poisoning already had to
    step around."""
    captured: set[str] = set()
    for entry in (*roots, *steps):
        captured.update(field for field in entry["captures"] if field not in _VIA_KEYS)
        if entry.get("compose") is not None:
            captured.add(entry["compose"][0])
    declared: list[tuple[str, Any]] = [
        (step["method"], step["poisons"]) for step in steps if step["poisons"] is not None
    ]
    if undeclared_poisons:
        declared.append(("undeclared_steps", list(undeclared_poisons)))
    for where, poisons in declared:
        if not isinstance(poisons, list) or not all(isinstance(field, str) for field in poisons):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{where}` declares `poisons: "
                f"{poisons!r}`, which must be a list of capture field names"
            )
        unknown = sorted(set(poisons) - captured)
        if unknown:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{where}` declares `poisons` naming "
                f"`{'`, `'.join(unknown)}`, which no root or step of this catalog captures "
                f"(spec 2026-09-21 §4)"
            )


# The two linked-call ladders an entry may declare, each keyed to the capture
# it reads for: `channel_via` resolves `channel` (Task 12), `url_via` resolves
# `url` (A2 Task 8) — one grammar, `{owner, method, arg}`, two positions.
_VIA_KEYS = {"channel_via": "channel", "url_via": "url"}


def _merged_captures(entry: dict[str, Any]) -> dict[str, Any]:
    """An entry's own `captures` plus its `channel_via`/`url_via` ladder,
    when declared — folded into the SAME dict `_resolve_captures`/
    `_step_captures` already fold forward chain-wide, so a root's own
    `channel_via` forms travel alongside its `channel` capture through
    every later step exactly like `http_method`/`response_is` already do
    (neither is an `argN` position, so both take the same literal
    pass-through branch in `_resolve_captures`). Only ever called on an
    entry `_validate_channel_via_entries` already checked, at `run` start —
    `_channel_via_forms`'s own `_catalog_symbol` conversion is safe here."""
    captures = dict(entry.get("captures", {}))
    for key in _VIA_KEYS:
        if key in entry:
            captures[key] = _channel_via_forms(entry, key)
    return captures


def _with_narrowing(captures: dict[str, Any], catalog: Catalog, where: str) -> dict[str, Any]:
    """`captures` of a root that captures a handler, with the catalog's `annotations` under
    `NARROWED_BY` (design 2026-11-23 §4b): a decorator on the handler states the methods it
    serves, as an annotation on a handler does (`spring-mvc.yml`). Each entry is `{fqn,
    method: [verbs]}` or `{fqn, method_from: {arg: N, keyword: name}}`, the list form read as
    written. Unchanged where the catalog declares none or the root captures no handler."""
    entries = catalog.matches.get("annotations")
    if entries is None or "handler" not in captures:
        return captures
    where = f"{catalog.source}: annotations"
    if not isinstance(entries, list) or not entries:
        raise CatalogError(f"loading catalog {where}: a non-empty list of entries is required")
    narrowing = []
    for entry in entries:
        fqn = entry.get("fqn") if isinstance(entry, Mapping) else None
        verbs = entry.get("method") if isinstance(entry, Mapping) else None
        read = entry.get("method_from") if isinstance(entry, Mapping) else None
        if (
            not isinstance(fqn, str)
            or "." not in fqn
            or set(entry) not in ({"fqn", "method"}, {"fqn", "method_from"})
            or (
                verbs is not None
                and not (
                    isinstance(verbs, list)
                    and verbs
                    and all(isinstance(v, str) and v for v in verbs)
                )
            )
            or (
                read is not None
                and not (
                    isinstance(read, Mapping)
                    and (_capture_reference(dict(read)) is not None or _valid_verb_list(read))
                )
            )
        ):
            raise CatalogError(
                f"loading catalog {where}: `{entry!r}` — an entry is `{{fqn, method: [verbs]}}` "
                f"or `{{fqn, method_from: {{arg: N, keyword: name}}}}`"
            )
        owner, _, name = fqn.rpartition(".")
        narrowing.append(
            {
                "owners": catalog_symbols(owner, where),
                "method": name,
                "http_method": list(verbs) if verbs is not None else dict(read or {}),
            }
        )
    return {**captures, NARROWED_BY: tuple(narrowing)}


def class_field(template: str) -> str | None:
    """The field a `class_path` template's one `{field:<name>}` names; None where it names
    none, or more than one."""
    found = re.findall(r"\{field:([A-Za-z_][A-Za-z0-9_]*)\}", template)
    return found[0] if len(found) == 1 else None


def _with_class_path(captures: dict[str, Any], catalog: Catalog, where: str) -> dict[str, Any]:
    """`captures` of a root whose `url` capture reads a class (`{arg, keyword, class_path,
    case}`): the reference stays the `url` capture, and the template and the case go under
    `CLASS_PATH`. The template holds `{name}`, the class's name, or `{field:<name>}`, the value
    of that field of the class (`url = "/api/"`, read by the value walk, 2026-12-02), and may
    hold `{label}`, read by the catalog's `class_label`; `case: lower` respells the name. A
    list of such templates is one reading per template (Home Assistant's `url` and each member
    of `extra_urls`). Unchanged for every other capture."""
    url = captures.get("url")
    if not isinstance(url, Mapping) or "class_path" not in url:
        return captures
    template, case = url["class_path"], url.get("case")
    templates = template if isinstance(template, list) else [template]
    if (
        not templates
        or not all(isinstance(each, str) for each in templates)
        or any("{name}" not in each and class_field(each) is None for each in templates)
        or case not in (None, "lower")
        or any(("{label}" in each) != ("class_label" in catalog.matches) for each in templates)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: {where} `class_path` is a text, or a list of "
            f"texts, that holds "
            f"`{{name}}` or one `{{field:<name>}}`, beside `case: lower` or none, and holds "
            f"`{{label}}` exactly where "
            f"the catalog declares `class_label` (D02 §2's `fluent` style)"
        )
    class_label_rules(catalog.matches, catalog.source)
    reference = {key: value for key, value in url.items() if key not in ("class_path", "case")}
    # A position with no keyword (`*models`) is the spelled form, `argN`.
    return {
        **captures,
        "url": reference if "keyword" in reference else f"arg{reference.get('arg', 0)}",
        CLASS_PATH: (tuple(templates), case),
    }


@dataclass(frozen=True)
class HandlerClass:
    """`matches.supertype` of a catalog that declares `dispatch` (the servlet catalog's word):
    the framework class whose subclasses answer by the names of their methods."""

    owners: tuple[str, ...]
    # The class the framework uses where the handler argument is not written (the handler
    # capture's `absent`), None where the catalog states none.
    absent: str | None = None


def _with_handler_through(captures: dict[str, Any], catalog: Catalog, where: str) -> dict[str, Any]:
    """`captures` of a root that captures a handler, with the catalog's `supertype` under
    `HANDLER_THROUGH`: a handler value that is a class below it is read by the catalog's
    `dispatch` table. A handler capture `{arg, keyword, absent: <class>}` names the class
    the framework uses where the argument is not written; the reference stays the capture.
    Unchanged where the catalog declares none."""
    declared = catalog.matches.get("supertype")
    if declared is None or "handler" not in captures:
        return captures
    owners = catalog_symbols(declared, f"{catalog.source}: supertype")
    handler, absent = captures["handler"], None
    if isinstance(handler, Mapping) and "absent" in handler:
        if not isinstance(handler["absent"], str):
            raise CatalogError(
                f"loading catalog {catalog.source}: {where} `handler.absent` is one class name"
            )
        (absent,) = catalog_symbols(handler["absent"], f"{catalog.source}: {where} handler.absent")
        handler = {key: value for key, value in handler.items() if key != "absent"}
    return {
        **captures,
        "handler": handler,
        HANDLER_THROUGH: HandlerClass(tuple(owners), absent),
    }


def _validate_channel_via_entries(entries: list[dict[str, Any]], catalog: Catalog) -> None:
    """Refuses a broken `channel_via` or `url_via` ladder before any call
    site is matched, on the RAW (pre-`_catalog_symbol`) `roots`/`steps`
    entries — the same two-phase discipline `single_call._validate_methods`
    keeps for its own `channel_via` (shape checked here; `_channel_via_forms`'s
    symbol conversion only ever runs on an entry this already passed).
    A ladder without the capture it reads for (`channel_via` without
    `channel`, `url_via` without `url`) is missing the position it
    describes — the same `single_call` rule, `_merged_captures` never
    reaches it because this raises first."""
    for entry in entries:
        for key, field in _VIA_KEYS.items():
            # `url_via` reads ONE position: a URL is one string, where a topic
            # list is several — so `all_strings` is `channel_via`'s alone.
            arg_forms = 'int|"all_strings"' if key == "channel_via" else "int"
            for form in _channel_via_entries(entry, key):
                valid = (
                    isinstance(form, dict)
                    and isinstance(form.get("owner"), str)
                    and isinstance(form.get("method"), str)
                    and (
                        isinstance(form.get("arg"), int)
                        or (key == "channel_via" and form.get("arg") == "all_strings")
                    )
                    # `arity` is optional, and an int when declared: the linked
                    # call's argument count, which tells a one-string constructor from the
                    # four-argument constructor once owner and method agree.
                    and valid_via_arity(form)
                    # `descriptor` is optional too, and a string when declared: the
                    # linked call's whole JVM descriptor (spec 2026-09-21 §5), which
                    # tells `ContainerProperties(String...)` from `(Pattern)` where
                    # arity cannot — both take one argument.
                    and ("descriptor" not in form or isinstance(form["descriptor"], str))
                )
                if not valid:
                    raise CatalogError(
                        f"loading catalog {catalog.source}: `{entry.get('method')}` declares "
                        f"a `{key}` entry that must be `{{owner, method, arg: {arg_forms}, "
                        f"arity?: int, descriptor?: str}}`, "
                        f"got {form!r}"
                    )
            if key in entry and field not in entry.get("captures", {}):
                raise CatalogError(
                    f"loading catalog {catalog.source}: `{entry.get('method')}` declares "
                    f"`{key}` without a `{field}` capture — `{key}` says how to read an "
                    f"instance already named by `{field}`, never a position on its own "
                    f"(D02 §2's `fluent` style, mirroring single_call's own rule)"
                )


def _channel_via_entries(entry: dict[str, Any], key: str = "channel_via") -> list[Any]:
    """`channel_via`'s (or `url_via`'s — `key`) `{owner, method, arg}` |
    `[{...}, ...]` grammar, normalized to a list without touching the
    entries themselves — the `single_call`/`interface_implementation`
    precedent, shared in spirit rather than in code (this module owns its
    own root/step shape, never a `methods`/`registration` row)."""
    via = entry.get(key)
    if via is None:
        return []
    return via if isinstance(via, list) else [via]


def _channel_via_forms(entry: dict[str, Any], key: str = "channel_via") -> list[dict[str, Any]]:
    """`channel_via` (or `url_via` — `key`) entries, each declared `owner`
    converted to the SCIP symbol form once — only ever called on an entry
    `_validate_channel_via_entries` already passed, at `run` start."""
    return [
        {
            "owner": _catalog_symbol(form["owner"]),
            "method": form["method"],
            "arg": form["arg"],
            **({"arity": form["arity"]} if "arity" in form else {}),
            **({"descriptor": form["descriptor"]} if "descriptor" in form else {}),
        }
        for form in _channel_via_entries(entry, key)
    ]


def _terminal_index(
    entries: list[Any], catalog: Catalog
) -> tuple[set[str], dict[str, _JoinFilter | None], list[dict[str, Any]]]:
    """Splits `matches.terminal` into method names that end a chain on their
    own, and ones that only do so through the execute-join (checkpoint
    ruling: the catalog marks it `terminal_via_argument: true` on the
    terminal entry) — the OkHttp shape, where `build`'s own row carries no
    link to `newCall` except through a *different* row's argument `source`.
    A bare `true` joins to any row carrying the argument link; an
    `{owner, method}` mapping instead narrows the join to that one declared
    call, closing the fabrication a bare join leaves open — `Request r =
    builder.build(); log.debug("…", r)` consumes `build`'s own result too,
    and without a filter that non-executing use would complete the chain.

    The third is the terminals declared `returns_receiver: true` (ruling 4, spec
    2026-10-30), in either form: they return the object they were called on. Each keeps its
    optional `owner` and `descriptor`, and is matched on them as a step is
    (`_matching_step`), so a flag on one type's `send` says nothing of another's."""
    plain: set[str] = set()
    via_argument: dict[str, _JoinFilter | None] = {}
    returns_receiver: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, str):
            plain.add(entry)
            continue
        if _validated_returns_receiver(entry, catalog, "terminal"):
            returns_receiver.append(
                {
                    "method": entry["method"],
                    "owners": (
                        catalog_symbols(entry["owner"], f"{catalog.source}: terminal[].owner")
                        if "owner" in entry
                        else None
                    ),
                    "descriptor": _validated_descriptor(entry, catalog, "terminal"),
                }
            )
        marker = entry.get("terminal_via_argument")
        if not marker:
            plain.add(entry["method"])
            continue
        # `owner` may name SEVERAL types, and a scalar stays valid — the same widening
        # `matches.owner` already carries (§3.1). One library reaching a wire through two
        # clients is the ordinary case, not an exotic one: `SendMessageRequest` is handed
        # to `SqsClient` or to `SqsAsyncClient`, one builder chain, one address, two
        # receivers. Before this, two entries sharing a method name silently overwrote
        # each other in this dict and the FIRST one stopped deriving — which is how a
        # widening can remove coverage instead of adding it.
        # Spec 2026-09-21 §5's `continue: true`: only with an `{owner, method}`
        # marker — a bare `true` would continue the walk into ANY consumer of the
        # built value, a log statement included, which is the fabrication the
        # mapping form closes for the execute-join and would reopen here.
        continues = bool(entry.get("continue"))
        if continues and not isinstance(marker, dict):
            raise CatalogError(
                f"loading catalog {catalog.source}: terminal `{entry['method']}` declares "
                f"`continue: true` without an `{{owner, method}}` `terminal_via_argument` "
                f"naming the consumer to continue into (spec 2026-09-21 §5)"
            )
        via_argument[entry["method"]] = (
            _JoinFilter(
                owners=catalog_symbols(marker["owner"], "terminal_via_argument.owner"),
                methods=_method_names(marker["method"]),
                continues=continues,
            )
            if isinstance(marker, dict)
            else None
        )
    return plain, via_argument, returns_receiver


def _validated_continuation(entry: dict[str, Any], catalog: Catalog) -> _JoinFilter | None:
    """A root's or step's `via_argument_of: {owner, method}` with `continue:
    true` (spec 2026-09-21 §5) as the continuing join, or None where the entry
    declares neither. The two go together: `via_argument_of` without
    `continue` would be an execute-join on a root, which `terminal_via_argument`
    already is, and `continue` without a consumer names nothing to continue
    into."""
    via = entry.get("via_argument_of")
    continues = entry.get("continue")
    if via is None and continues is None:
        return None
    if (
        continues is not True
        or not isinstance(via, dict)
        or set(via) != {"owner", "method"}
        or not isinstance(via["method"], str | list)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{entry.get('method')}` declares "
            f"`via_argument_of: {via!r}` with `continue: {continues!r}` — the pair is "
            f"`via_argument_of: {{owner, method}}` with `continue: true` exactly "
            f"(spec 2026-09-21 §5)"
        )
    return _JoinFilter(
        owners=catalog_symbols(via["owner"], f"{catalog.source}: via_argument_of.owner"),
        methods=_method_names(via["method"]),
        continues=True,
    )


def _method_names(declared: Any) -> tuple[str, ...]:
    """`terminal_via_argument.method` as the executing call names it accepts: one name or
    a list of them (`[send, sendAsync]`), a scalar staying valid exactly as it does for
    `owner` (§3.1). An EMPTY list is refused rather than read as "joins to nothing" — a
    catalog that names no executing call has declared a terminal that can never be
    reached, and every chain on it would derive nothing with no error saying why."""
    if isinstance(declared, list):
        if not declared:
            raise CatalogError(
                "terminal_via_argument.method names an EMPTY list; name at least one method"
            )
        return tuple(str(name) for name in declared)
    return (str(declared),)


def _has_execute_join(site: dict[str, Any], context: _ChainContext) -> bool:
    """Whether some executing call consumes `site`'s built value (`_executing_calls`).

    Within the method, that is a row carrying an argument whose
    `source` names `site`'s own `result` — the OkHttp `build()` → `newCall()`
    split, joined through D00 §5's `arguments[].source` rather than through
    `receiver`/`result` chaining, because `newCall`'s own receiver is the
    client, not the request builder. The join filter, when the catalog
    declared one, additionally requires the joining row itself to be that
    exact owner+method — otherwise any consumer of the built value (a log
    statement, an equality check) would count as executing it.

    The value joined on is the row's CHAIN KEY (CP-3), not its `result`: a
    constructor's `result` is void and the constructed value's id is its
    `receiver`, which is what `execute`'s argument `source` names when the
    request is `new HttpPost("…")` handed straight over with no `build()`
    between — the Apache constructor form, a `<init>` root that is itself the
    terminal (A2 Task 8 fix round 1; reading `result` here made every such
    chain derive nothing). `_walk` and `_linked_constructor` already key a
    constructor the same way."""
    return bool(_executing_calls(site, context))


def _end_consumers(
    terminal: dict[str, Any] | None, context: _ChainContext
) -> tuple[dict[str, Any], ...]:
    """`ChainEnd.consumers`: the executing calls of the terminal a chain reached, or none
    where it reached none or reached it by name alone (a plain terminal executes itself)."""
    if terminal is None or str(terminal["name"]) not in context.via_argument_names:
        return ()
    return tuple(_executing_calls(terminal, context))


def _executing_calls(site: dict[str, Any], context: _ChainContext) -> list[dict[str, Any]]:
    """Every call that executes `site`'s built value (Quartz spec 2026-10-28 §3c): the
    same-method consumers `_consumers` finds through an argument's own `source`, then those
    the value walk pairs with `site` across returns and parameters (`context.joined`) — a
    request built in a helper and returned to the method that sends it. One record per
    call, by `(caller, ordinal)`; same-method calls first, in ordinal order (NFR-1).

    Where neither finds one, those the value walk pairs only by identity (`context.identified`,
    spec 2026-11-02 rules 4 and 8): the value is executed, though what was done to it before is
    not read — the row is kept, `_executed_unread` capping it at `partial`."""
    found = _consumers(site, context.sites, context.via_argument_names[str(site["name"])])
    seen = {_site_key(consumer) for consumer in found}
    for consumer in context.joined.get(_site_key(site), ()):
        if _site_key(consumer) not in seen:
            seen.add(_site_key(consumer))
            found.append(consumer)
    if not found:
        found = list(context.identified.get(_site_key(site), ()))
    return found


def _executed_unread(terminal: dict[str, Any], context: _ChainContext) -> bool:
    """Whether `terminal` is executed only by calls the value walk paired with it by identity,
    its window not read (`_executing_calls`): what was done to the built value before it was
    executed is not known, so the row is no surer than `partial` (rule 2)."""
    if str(terminal["name"]) not in context.via_argument_names:
        return False
    here = _consumers(terminal, context.sites, context.via_argument_names[str(terminal["name"])])
    if here and _handed_before_use(terminal, here, context):
        return True
    key = _site_key(terminal)
    if key not in context.identified:
        return False
    return not here and not context.joined.get(key)


def _handed_before_use(
    terminal: dict[str, Any], consumers: Sequence[dict[str, Any]], context: _ChainContext
) -> bool:
    """Whether the value `terminal` built is handed on, between the terminal and EVERY consumer
    in its own method, in a way the walk cannot read as nothing (item 2 review, C3; rule 2): a
    hand-off into code we do not have (`escapes`, `cycle`), or into a body that does anything to
    it. Read per consumer (re-review, minor): a hand-off after the first execute leaves that
    execute's request as built, and the one row of one identity keeps the most exact reading
    (`fluent._Kept`), so only a hand-off before the first consumer makes the row `partial`. A
    call the catalog itself reads (`_declared_use`: a step, a consumer) is read by its words,
    not here."""
    if context.hand_offs is None:
        return False
    value = _chain_key(terminal) if str(terminal["name"]) == "<init>" else terminal.get("result")
    if value is None:
        return False
    first = min(int(consumer["ordinal"]) for consumer in consumers)
    by_ordinal = {int(site["ordinal"]): site for site in context.sites}
    for ordinal, outcomes in context.hand_offs.of(
        str(terminal["caller"]), int(str(value)), int(terminal["ordinal"])
    ):
        site = by_ordinal.get(ordinal)
        if ordinal >= first or site is None or _declared_use(site, {}, context):
            continue
        if any(isinstance(gathered, str) or gathered for _, gathered in outcomes):
            return True
    return False


def _joined_through_values(
    workspace: Workspace,
    values: ValueIndex,
    via_argument_names: dict[str, _JoinFilter | None],
    steps: list[dict[str, Any]],
) -> tuple[
    dict[tuple[str, int], tuple[dict[str, Any], ...]],
    dict[tuple[str, int], tuple[dict[str, Any], ...]],
    dict[tuple[tuple[str, int], tuple[str, int]], tuple[int | None, ...]],
]:
    """The execute-join, found through the value walk: each terminal site, by `(caller,
    ordinal)`, mapped to the declared executing calls whose arguments `values.producers_of`
    traces back to it — in the same method or across returns and parameters.

    Built from the executing call's side because the walk runs backward: one producer walk
    per argument of each declared call, where the other direction would walk every argument
    of the module once per terminal. The walk stops at a call named like a joined terminal
    on whatever owner the module calls it, so a path ends at the `build()` that made the
    value and never reads past it.

    **Only a call whose body is NOT in the module stops it** (`values.reached`). A catalog's
    terminal is a library call, so the module's own `build()` — a helper, or a class whose
    `build()` wraps the real chain (dolphinscheduler's `QuartzJobDetailBuilder`, Quartz spec
    §2c) — is never one, and stopping there would pair the executing call with a site no
    chain walk reaches as a terminal: the real chain inside would derive nothing, silently.
    Not stopping, the walk crosses that body's return as it crosses any other, to the
    library `build()` the chain does reach. A rule about where the body is, not a list of
    owners: the terminal's owner is often no root's or step's (`SendMessageRequest.builder()`
    roots the chain, `SendMessageRequest$Builder.build()` ends it, and steps are owner-free).

    Only an `{owner, method}` join takes part. A bare `true` names no executing call, so
    walking from "any row" would pair a built value with any use of it — the log statement
    the mapping form exists to exclude — and it stays the same-method `source` match. A
    continuing join (`continue: true`) stays there too: the walk continues from its consumer
    in THIS caller's sites, and a consumer in another method could be counted but never
    continued, which would derive the chain's pre-continuation captures as a row.

    **The walk lets an accessor on the built value past** (`past_accessors`): the join asks
    only WHICH `build()` made the argument, and `request.headers().put(k, v)` between the
    build and the send writes into the request without changing which call built it.

    **A path the window cannot read still pairs** (spec 2026-11-02 rules 4 and 8; item 2's B
    list): where the walk ends at `escapes` or `cycle` — the request handed to code we do not
    have between the build and the send — which `build()` made it is identity, which no
    hand-off changes, so the pair is read by the object reader (`which_object`) and returned in
    the second map. It is read only where nothing else executes the terminal
    (`_executing_calls`): what was done to the request is not known, so the row is no surer
    than `partial` (`_executed_unread`). Before, the request derived no row at all.

    **The third map names the hand-off toward a send in another method**: for each pair whose
    executing call is not in the terminal's method, the calls in the terminal's method that
    hand the value on toward it (`send(p)`), read off the producer walk's own path, or None
    where the path leaves the method by a return. It is where that method's steps are
    decided (`_sends`).

    **A step the chain walk folds is read** (controller ruling I-1 of the 2026-11-05 fix
    review, and review round 2's N-1): a pairing whose window a step call opened
    (`p.setUri(u)`, Ktor's `url(b, u)`) is read again with the steps of the producer's own
    method as `read_sites` (`_read_in`), and joins where nothing else opens it. A step in any
    other method on the way is not folded by the forward walk, so it keeps the pairing by
    identity, its row `partial`."""
    declared = {
        name: join_filter
        for name, join_filter in via_argument_names.items()
        if join_filter is not None and not join_filter.continues
    }
    if not declared:
        return {}, {}, {}
    ancestors = workspace.once(dispatch_of).ancestors
    terminals: set[tuple[str, str]] = set()
    in_module: set[tuple[str, str]] = set()
    executing: list[Mapping[str, Any]] = []
    for site in values.sites.values():
        name = str(site["name"])
        if name in declared:
            terminals.add((str(site["owner"]), name))
            # One call to it whose body was read puts the method in the module, at every
            # site that calls it.
            if _site_key(site) in values.reached:
                in_module.add((str(site["owner"]), name))
        if any(_joins(site, join_filter) for join_filter in declared.values()):
            executing.append(site)
    terminals -= in_module
    joined: dict[tuple[str, int], list[dict[str, Any]]] = {}
    identified: dict[tuple[str, int], list[dict[str, Any]]] = {}
    handed: dict[tuple[tuple[str, int], tuple[str, int]], list[int | None]] = {}
    # The module's step calls by method: a step the forward walk folds is one in the chain's
    # own method, before its reference, so only those are read (`_read_in`).
    read_by_method: dict[str, set[tuple[str, int]]] = {}
    for key, site in values.sites.items():
        if _matching_step(dict(site), steps) is not None:
            read_by_method.setdefault(key[0], set()).add(key)
    for consumer in executing:
        for slot in range(len(consumer["arguments"] or [])):
            producers = producers_of(values, consumer, slot, terminals, past_accessors=ancestors)
            identity_paths: tuple[tuple[Producer, Path], ...] = ()
            if any(producer.reason in (ESCAPES, CYCLE) for producer in producers):
                identity_paths = producer_paths(
                    values, consumer, slot, terminals, which_object=True
                )
            by_identity = tuple(dict.fromkeys(producer for producer, _ in identity_paths))
            read = tuple(
                producer
                for producer in by_identity
                if _read_in(values, consumer, slot, terminals, ancestors, producer, read_by_method)
            )
            for producer, into in (
                *((producer, joined) for producer in (*producers, *read)),
                *((producer, identified) for producer in by_identity if producer not in read),
            ):
                if producer.caller is None or producer.ordinal is None or producer.identity is None:
                    continue
                if not _joins(consumer, declared[producer.identity[1]]):
                    continue
                pairs = into.setdefault((producer.caller, producer.ordinal), [])
                if all(_site_key(paired) != _site_key(consumer) for paired in pairs):
                    pairs.append(dict(consumer))
            # Where a consumer in another method is reached from the producer's method: the
            # calls there that hand the value on toward it (`Path.calls_out_of`), or None for a
            # path that leaves the method by a return. Walked only for such a pair: most
            # executing calls are in the method that built the value (GUIDELINES §8.7).
            paths = identity_paths
            if any(
                producer.caller is not None and producer.caller != consumer["caller"]
                for producer in producers
            ):
                paths += producer_paths(values, consumer, slot, terminals, past_accessors=ancestors)
            for producer, path in paths:
                if producer.caller is None or producer.ordinal is None:
                    continue
                if producer.caller == consumer["caller"]:
                    continue
                toward = handed.setdefault(
                    ((producer.caller, producer.ordinal), _site_key(consumer)), []
                )
                for at in path.calls_out_of(producer.caller) or (None,):
                    if at not in toward:
                        toward.append(at)
    return (
        {key: tuple(pairs) for key, pairs in joined.items()},
        {key: tuple(pairs) for key, pairs in identified.items()},
        {key: tuple(toward) for key, toward in handed.items()},
    )


def _read_in(
    values: ValueIndex,
    consumer: Mapping[str, Any],
    slot: int,
    terminals: set[tuple[str, str]],
    ancestors: Any,
    producer: Producer,
    read_by_method: Mapping[str, set[tuple[str, int]]],
) -> bool:
    """Whether a pairing the producer walk read only by identity (`escapes` on the way) is
    read after all because every call that opened the window is a step the forward walk folds
    (controller ruling I-1 of the 2026-11-05 fix review): the walk again, with the steps of the
    producer's own method as `read_sites`, reaches `producer` and nothing it cannot read. The
    forward walk folds a step only in the chain's own method, before its reference (the send,
    or the hand-off toward it); a step in a method on the way (a send helper's `r.setUri(c)`)
    is not folded, so it still opens the window and the row stays `partial`."""
    if producer.caller is None or producer.caller not in read_by_method:
        return False
    again = producers_of(
        values,
        consumer,
        slot,
        terminals,
        past_accessors=ancestors,
        read_sites=frozenset(read_by_method[producer.caller]),
    )
    return any(
        found.caller == producer.caller and found.ordinal == producer.ordinal for found in again
    ) and not any(found.reason in (ESCAPES, CYCLE) for found in again)


def _joins(site: Mapping[str, Any], join_filter: _JoinFilter) -> bool:
    """Whether `site` is a call the join filter declares as executing."""
    return site["owner"] in join_filter.owners and site["name"] in join_filter.methods


def _site_key(site: Mapping[str, Any]) -> tuple[str, int]:
    """A call site's identity everywhere in D01: its caller and ordinal."""
    return (str(site["caller"]), int(str(site["ordinal"])))


def _consumers(
    site: dict[str, Any], sites: list[dict[str, Any]], join_filter: _JoinFilter | None
) -> list[dict[str, Any]]:
    """The rows `_has_execute_join` asks after, themselves: every row in
    this caller carrying `site`'s chain key as an argument `source`, narrowed
    to the filter's owner+method where one is declared — in ordinal order,
    which is the walk's (NFR-1)."""
    result = _chain_key(site)
    if result is None:
        return []
    found: list[dict[str, Any]] = []
    for candidate in sites:
        if join_filter is not None and (
            candidate["owner"] not in join_filter.owners
            or candidate["name"] not in join_filter.methods
        ):
            continue
        if any(argument.get("source") == result for argument in candidate["arguments"]):
            found.append(candidate)
    return found


def _chain_key(site: dict[str, Any]) -> Any:
    """The value id a following row's `receiver` must match to extend this
    row's own chain (checkpoint ruling CP-3): a constructor's `result` is
    void by construction, so its own `receiver` — the constructed value's id
    — is what the next call in the chain actually holds; every other call's
    own `result` is its answer, exactly as it is fed forward in real
    bytecode."""
    return object_of(site)


def _step_captures(step: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    """The captures one matched step contributes for `site` — plain
    `_resolve_captures` where the step declares no `when`, and D02 §2's
    `fluent` style's three-way guard answer otherwise, read off `site`'s own
    arguments:

    - the guard argument is a string literal equal to `when["equals"]` —
      the step's own captures apply, exactly as an unguarded step's would;
    - the guard argument is a string literal, but a DIFFERENT one — the
      step still matched the chain (D02 §2's `fluent` style: "the step
      matches the chain either way"), only its captures do not apply, so nothing here
      overwrites whatever an earlier step already folded in;
    - anything else (no argument at that position, the wrong kind, or the
      compiler's own `unresolved`) poisons every ARGUMENT capture this step
      declares to `_UNRESOLVED_ARGUMENT` — it might have been the guarded
      key, and an unreadable key must never let a chain preserve an
      earlier confident answer.

    Only the `_ARGUMENT_FIELDS` are poisoned (final review, minor): every
    other declared field is a literal the catalog already knows, not a
    position read off the call site, and none of their readers has an
    `unresolved` form to fall through to. `channel_via` is the case that
    proved it — `_merged_captures` folds a step's own ladder in under that
    same key, so poisoning it replaced a list of `{owner, method, arg}`
    forms with a one-key mapping, and `linked_channels` iterating that
    mapping raised `TypeError: string indices must be integers` the moment
    a later step rewrote `channel` with a readable argument. The same
    poisoning wrote the mapping itself into `http_method`, which reaches
    the `method` column unstringified. So a literal a guarded step declares
    is simply not folded in when the guard could not be read — the step
    contributed no readable evidence, and an earlier step's own literal is
    left standing rather than replaced by a value nothing can interpret.

    A step's `poisons:` (spec 2026-09-21 §4) come first, under whichever of
    the three answers applies: the fields it names are unreadable from this
    step on whatever its captures did, and a step that both poisons and
    captures one field has the capture win, as an unguarded step's own
    last-wins would."""
    poisoned = dict.fromkeys(step.get("poisons") or (), _POISONED)
    when = step.get("when")
    if when is None:
        return {**poisoned, **_resolve_captures(step["captures"], site)}
    guard = _arg_at(site["arguments"], when["arg"])
    if guard is not None and guard.get("kind") == "string" and isinstance(guard.get("value"), str):
        if guard["value"] == when["equals"]:
            return {**poisoned, **_resolve_captures(step["captures"], site)}
        return poisoned
    return {
        **poisoned,
        **{
            field: _UNRESOLVED_ARGUMENT
            for field, value in step["captures"].items()
            if _reads_an_argument(field, value)
        },
    }


def _fold_lambda_captures(captures: dict[str, Any], context: "_ChainContext") -> None:
    """Replaces any captured value that is a LAMBDA with what that lambda's own body
    captured, in place (`OI-73`).

    `webClient.get().uri(b -> b.path("/v2/inventory/search").queryParam("q", term).build())`
    is the idiomatic way to build a URL with query parameters, and before this the row
    derived with `path` NULL and `resolution: unresolved` — the call recorded and its whole
    address unread. The address IS the row's identity: DR-5 matches on the wire contract,
    so a pathless outbound row links to nothing and tells a reader only that this method
    calls out over HTTP.

    **This is reading, not guessing**, which is the objection the earlier behaviour was
    written against. The lambda is one argument of one call, the fact stream names the
    synthetic method it compiled to, and that method's own call sites are a chain of their
    own. There is no ambiguity about which builder belongs to this call — the argument says
    so — and nothing here reaches for a literal it cannot attribute.

    **Chain reconstruction stays within-method** (D00 §5). The lambda body is walked as its
    OWN chain over its OWN sites; only the captures come back, and the two chains are never
    spliced. One hop only: a lambda reached from inside a lambda is not followed, because
    each hop is a place the argument could belong to something else and the discipline that
    bounds `_prefix_captures` bounds this too.

    **Never a `handler`.** The fold reads a lambda that BUILDS the call's value; a handler
    lambda is the code the registration hands control to, so it is kept as the lambda it is.
    """
    for field, value in list(captures.items()):
        if not isinstance(value, dict) or value.get("kind") != "lambda":
            continue
        # A `handler` lambda is the CONSUMER itself, not a builder of the registration: its
        # body is what runs when the registration fires, and a chain inside that body is a
        # registration of its own. Folding it named a call inside the body as the handler
        # (task 9b fix round 1: a command whose body calls `run(helper)` was handed `helper`,
        # and one whose body opens a `with scope(…)` lost its row).
        if field == "handler":
            continue
        symbol = value.get("symbol")
        if symbol is None:
            continue
        folded, collected = _captures_of_body(str(symbol), context)
        if field in folded:
            captures[field] = folded[field]
        if collected:
            captures[_COLLECTED] = (*(captures.get(_COLLECTED) or ()), *collected)


def _captures_of_body(
    symbol: str, context: "_ChainContext"
) -> tuple[dict[str, Any], tuple[dict[str, Any], ...]]:
    """Everything the chain inside one lambda body captured and collected.

    Its sites are found by the lambda's own symbol — the fact stream records them under it
    as `caller`, exactly as it records any other method's — and linked by the same
    `result → receiver` key `_walk` follows. The head is the site no other site in the body
    feeds, so a body holding two independent chains folds both rather than guessing which
    one the caller meant; where they disagree on one field, last-wins holds as it does
    everywhere else.
    """
    # By BARE descriptor on both sides. `call_sites.caller` carries the module
    # coordinates a fact writes (D00 §5a) and a `lambda` argument's `symbol` does not —
    # a call argument never repeats them — so a lookup on the raw strings misses every
    # time, silently, which is exactly what the first version of this did.
    sites = context.by_caller.get(bare_descriptor(symbol), [])
    if not sites:
        return {}, ()
    produced = {_chain_key(site) for site in sites}
    folded: dict[str, Any] = {}
    collected: tuple[dict[str, Any], ...] = ()
    for site in sites:
        # Every site in the body, in ordinal order (the `call_sites` query, NFR-1). A
        # head-first walk would be the same order for the linear chain a builder produces,
        # and this needs no linkage to be correct: a step matches on its own method name,
        # and a site whose receiver came from outside the body is as much part of what the
        # lambda did as one whose receiver came from inside it.
        if site["receiver"] is not None and site["receiver"] not in produced:
            # ...except a site operating on something the body did not make and the
            # caller did not hand it, which belongs to no chain this argument names.
            continue
        step = _matching_step(site, context.steps)
        if step is None:
            continue
        folded.update(_step_captures(step, site))
        collected = (*collected, *_step_collects(step, site))
    return folded, collected


def _step_collects(step: dict[str, Any], site: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """The metadata entries one matched step contributes (F5 §6.2, W29).

    A `collects` block names a KIND — the catalog's own word for what this is, `header` or
    `query` — and the argument positions its name and value sit at:

        - { method: header, collects: { kind: header, name: arg0, value: arg1 } }

    `name` is optional: a Kafka partition key and an AMQP routing key have a value and no
    name at all, and writing one in would invent a label the wire does not carry. It may
    also be a literal string where the framework fixes the name and the call carries only
    the value — `virtualHost("api.example.com")` restricts the `Host` header, `name: Host` —
    so the entry is keyed (and redacted) on the name the wire carries.

    **The value is the RAW argument here, not a string.** Resolving it is the caller's
    job, because whether it resolved is what the entry's own `resolution` records — an
    entry read off a variable is present-and-unresolved, which is a different and more
    useful answer than absent. That distinction is the whole reason D01 gives every entry
    its own trust columns.
    """
    collects = step.get("collects")
    if not collects:
        return ()
    arguments = site["arguments"]
    declared_name = collects.get("name")
    name = (
        None
        if declared_name is None
        else _arg_at(arguments, _arg_index(declared_name))
        if _ARG_REFERENCE.match(str(declared_name))
        else {"kind": "string", "value": str(declared_name)}
    )
    value = _arg_at(arguments, _arg_index(collects["value"]))
    return tuple(
        {"kind": str(collects["kind"]), "name": name, "value": held} for held in _held_values(value)
    )


def _held_values(argument: dict[str, Any] | None) -> tuple[dict[str, Any] | None, ...]:
    """One entry's value, or each of them where the position holds several.

    **A VARARGS position arrives as an array, and the elements are the answer.** Every
    header-setting API in the measured set is varargs — spring-webflux 6.1.6 declares
    `header(String name, String... values)`, and `header("X-Tenant", "acme")` compiles to
    an array construction, which the scanner models as
    `{"kind": "array", "elements": [...]}`. Reading the array itself resolves to no
    literal, so the first version of this recorded every header as `unresolved` including
    the ones written as literals — a table full of "present, value unreadable" for values
    written in plain sight.

    One entry per element rather than one joined entry, because that is the wire:
    `header("Accept", "a", "b")` sends two values under one name, and the table's own
    ordering already contemplates a repeated name as legal HTTP.

    An empty array is a call that sets nothing and contributes no entry — `uri`'s own
    trailing `Object...` arrives empty on every call that passes no template variable, so
    this is the ordinary case rather than an edge.
    """
    if argument is not None and argument.get("kind") == "array":
        elements = argument.get("elements") or []
        return tuple(element for element in elements)
    return (argument,)


def _resolve_captures(declared: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    """One matched row's own captured values: `url`/`body`/`response` read
    the `argN`-addressed argument off `site` itself (the raw D00 §5 argument,
    resolved later exactly as `single_call` resolves a positional one);
    `http_method` reads one too where the catalog spelled `argN`, and is the
    catalog's own literal otherwise; every other field (`response_is`) is
    always the literal, unchanged.

    The two-spelling field is decided HERE rather than at load, because
    `argN` is a positional read and a verb literal is not: the same key means
    "read argument 0" in one row and "the verb is DELETE" in the next, and
    only the value itself says which."""
    resolved: dict[str, Any] = {}
    for field, value in declared.items():
        if _valid_bean_via(value):
            # Spec 2026-09-21 §4: the argument is a bean REFERENCE. Held with
            # the site's own caller until `_fold_bean_captures` resolves it —
            # a `parameter` argument is an index into THAT method's signature,
            # and a marker folded up out of a lambda body would otherwise be
            # read against the enclosing method's.
            resolved[field] = {
                "kind": _BEAN_VIA,
                "argument": _arg_at(site["arguments"], _arg_index(value[_BEAN_VIA])),
                "caller": site["caller"],
            }
        elif field == "http_method" and _is_verb_list(value):
            resolved[field] = _listed_verbs(value, site)
        elif _reads_an_argument(field, value):
            reference = _capture_reference(value)
            read = _own_method(_arg_at(site["arguments"], reference), site)
            # The written argument the reference names, which is the position the walk reads.
            slot = None if reference is None else argument_slot(site["arguments"], reference)
            # No slot, nothing to name: a capture that is not a positional read, an argument
            # the call does not write, or one an unpacked value may be, is a position the walk
            # cannot be told and must not be asked about.
            resolved[field] = (
                read if slot is None or slot == UNPACKED_SLOT else _captured_at(read, site, slot)
            )
        else:
            resolved[field] = value
    return resolved


def _is_verb_list(value: Any) -> bool:
    """Whether an `http_method` capture is the list form (`_VERB_LIST_KEYS`)."""
    return isinstance(value, Mapping) and bool(_VERB_LIST_KEYS & set(value))


def _listed_verbs(declared: Mapping[str, Any], site: dict[str, Any]) -> Any:
    """The verbs a list-form `http_method` capture reads off `site` (N8): the `absent` verb
    where the argument is not written or is `None`; one string argument per element, each
    respelled by `case`, where it is a list or set the code writes (an empty one is an empty
    tuple: no verb at all, which the engine reads as a refusal); and the argument itself where
    it is anything else, which reads as no verb, the honest gap."""
    reference = {key: declared[key] for key in _REFERENCE_KEYS if key in declared}
    argument = _arg_at(site["arguments"], reference)
    case = declared.get("case")
    absent = declared.get("absent")
    if argument is None or argument.get("kind") == "null":
        return None if absent is None else respell_verb(str(absent), case)
    elements = argument.get("elements")
    if argument.get("kind") == "array" and all(
        _string_value(element) is not None for element in elements or ()
    ):
        return tuple(
            {**element, "value": respell_verb(str(element["value"]), case)}
            for element in elements or ()
        )
    # Anything else is a value the walk reads (a module constant, a parameter element), at the
    # position the call wrote it.
    slot = argument_slot(site["arguments"], reference)
    if slot is None or slot == UNPACKED_SLOT:
        return argument
    return {
        **(_captured_at(argument, site, slot) or {}),
        VERBS_TO_READ: (case, None if absent is None else respell_verb(str(absent), case)),
    }


def respell_verb(verb: str, case: Any) -> str:
    """`verb` as a verb list's `case` respells it (`_VERB_CASES`); as written where it names
    none."""
    respell = _VERB_CASES.get(str(case))
    return verb if respell is None else respell(verb)


def _valid_verb_list(value: Mapping[str, Any]) -> bool:
    """Whether a list-form `http_method` capture is well formed: an argument reference beside
    `absent` (a verb) and `case` (one of `_VERB_CASES`), and nothing else."""
    reference = {key: value[key] for key in _REFERENCE_KEYS if key in value}
    return (
        set(value) <= _REFERENCE_KEYS | _VERB_LIST_KEYS
        and "keyword" in reference
        and argument_reference(reference, spelled=True) is not None
        and ("absent" not in value or (isinstance(value["absent"], str) and value["absent"] != ""))
        and ("case" not in value or value["case"] in _VERB_CASES)
    )


def _captured_at(
    argument: dict[str, Any] | None, site: dict[str, Any], slot: int
) -> dict[str, Any] | None:
    """The site and slot a capture was READ AT, carried with the capture (Task 9).

    **The walk names a position by `(caller, ordinal, slot)`** — `values._of_site` builds
    exactly that origin — and the ordinal is not decoration: `values._used_at` reads it as
    "where a value is USED", which is what bounds the `escapes` window. A capture folds up
    out of a chain and loses the site it came from, so without this a hop could only be
    resolved with no ordinal at all, and `_through` reads that as the whole tail of the
    method: every value's escape window widens and destinations that resolve today answer
    `escapes` instead.

    Carried ON the argument rather than beside it because a capture travels through
    `_fold`, `_fold_lambda_captures` and `_fold_bean_captures` as a single value; anything
    kept alongside would have to be folded in step with it, in four places, and the first
    one missed would be silent.

    Every reader of these arguments selects the keys it wants (`kind`, `value`, `source`,
    `elements`), so an extra key travels harmlessly — the same way `_own_method`'s
    `caller` already does.
    """
    if argument is None:
        return None
    # An argument read through a hand-off already says where it was read (`_read_through`).
    if _CAPTURED_AT in argument:
        return argument
    return {**argument, _CAPTURED_AT: (site["caller"], site["ordinal"], slot)}


def _own_method(argument: dict[str, Any] | None, site: dict[str, Any]) -> dict[str, Any] | None:
    """The argument with the site's own caller stamped on it, of every kind and through
    every `elements` and `candidates` it holds (ruling 2 of the object-identity design).

    A value id (`source`) and a parameter index are both meaningful only inside the
    method that wrote them (D00 §5), and captures fold up out of lambda bodies into a
    chain whose own method is the enclosing one: read there, a lambda's `source: 20` is
    the enclosing method's call 20, and its `parameter 1` is the enclosing signature's.
    So each argument carries its method, and its readers (`sites_of`, `parameters_of`)
    look it up there rather than in the chain's. The same discipline as the `bean_via`
    marker above, for the same reason. The `parameter` rung of the field ladder (spec
    2026-09-21 §3c) reads the same key."""
    if argument is None:
        return None
    # An argument read through a hand-off already carries its own method (`_read_through`).
    if _CAPTURED_AT in argument:
        return argument
    stamped = {**argument, "caller": site["caller"]}
    for key in ("elements", "candidates"):
        held = argument.get(key)
        if isinstance(held, list):
            stamped[key] = [
                _own_method(member, site) if isinstance(member, dict) else member for member in held
            ]
    return stamped


def _reads_an_argument(field: str, value: Any) -> bool:
    """Whether one declared capture addresses a call-site position rather than
    stating a value. Spelled once because `_resolve_captures` and
    `_step_captures`'s guard-poisoning must agree exactly: a field poisoned in
    one and read as a literal in the other would write the poison mapping
    itself into the `method` column.

    An address field always does; any other field does exactly when its
    value is spelled `argN` (the comment above `_HANDLER_NONE` has the
    history) — no literal a catalog states on those fields is spelled that
    way, and a list (`channel_via`'s forms) or a mapping (`{bean_via: …}`)
    never matches the pattern."""
    return field in _ARGUMENT_FIELDS or _capture_reference(value) is not None


def _arg_index(value: Any) -> int | None:
    match = _ARG_REFERENCE.match(str(value))
    return int(match.group(1)) if match else None


def _capture_reference(value: Any) -> Any:
    """A capture's argument reference: `argN`, or a keyword form `{keyword: name}` /
    `{arg: N, keyword: name}` (design 2026-11-06-reading-decorators §3a); None for anything
    else, `{bean_via: argN}` among them."""
    return argument_reference(value, spelled=True)
