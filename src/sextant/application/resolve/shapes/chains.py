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
`engines/fluent/` turns one into endpoint rows. Moved out of that engine whole, with no
change in behaviour, so a second consumer can read the same walk.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.beans import (
    BeanTable,
    bean_table,
    known_channels,
)
from sextant.application.resolve.base.conditions import annotation_index
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import (
    ValueIndex,
)
from sextant.application.resolve.shapes.arguments import arg_at
from sextant.application.resolve.shapes.call_facts import (
    CallFacts,
    FieldFacts,
    bound_call_site_index,
    declared_parameters_of,
    field_facts,
    supertype_reference_by_type,
)
from sextant.application.resolve.shapes.call_words import field_sources_of
from sextant.application.resolve.shapes.chain_capture_rules import VIA_KEYS
from sextant.application.resolve.shapes.chain_captures import (
    prefix_captures,
    root_captures,
)
from sextant.application.resolve.shapes.chain_context import ChainContext, ChainEnd
from sextant.application.resolve.shapes.chain_entries import (
    ChainWords,
    Step,
    spells_bean_via,
    with_heirs,
)
from sextant.application.resolve.shapes.chain_forks import (
    counts,
)
from sextant.application.resolve.shapes.chain_joins import (
    joined_through_values,
    reaches_terminal,
)
from sextant.application.resolve.shapes.chain_match import (
    matching_root,
    matching_step,
    site_key,
)
from sextant.application.resolve.shapes.chain_types import other_types
from sextant.application.resolve.shapes.chain_walk import fold_bean_captures, fold_site, walk
from sextant.application.resolve.shapes.chain_words import (
    CONTINUE,
)
from sextant.application.resolve.values import (
    CHAIN,
    CYCLE,
    ESCAPES,
    EXTERNAL,
    NON_ENUMERABLE,
    RECEIVER,
    Flow,
    HandOffReader,
    producer_paths,
    shared_index,
)
from sextant.domain.symbols import (
    bare_descriptor,
    returned_type,
)


def chain_ends(
    resolve: Resolve,
    catalog: Catalog,
    words: ChainWords,
    published: frozenset[str] | None = None,
    pairs_every_send: bool = False,
) -> Iterator[ChainEnd]:
    """Every executable chain's end in the module, in the walk's order (ordinal order
    per caller, NFR-1): the walk over one caller's own `call_sites` from each declared
    root, through bean hops, lambda bodies and continuations, recording each chain that
    reached a terminal.

    `words` is the chain to walk, as `chain_words` read it off the catalog: its owners are
    widened here (`with_heirs`), once, and nowhere before. Every other key of `matches` is its
    consumer's.

    `published` is the capture names the caller's rows show (the user's ruling of 2026-11-03,
    option A): a call on a branch that sets none of them is no split for the several-splits
    rule. None, a reader that states none: every split counts.

    `pairs_every_send` is for a reader that reads every executing call of an end itself, each
    on its own path (`ChainEnd.consumers`; Quartz's `scheduleJob` pairings): it takes ONE end
    per path of a chain, never one per send (`_sends`)."""
    workspace = resolve.workspace
    words = with_heirs(words, workspace.once(dispatch_of))
    # `arguments` arrives decoded from the workspace (`_DECODED_COLUMNS`), as
    # single_call reads it: both the root scan below and the shared
    # `argument_descriptor`'s `call_wrappers` one-hop read the list, never text.
    # Indexed once per load, not once per catalog (`Workspace.once`, `CallSiteIndex`);
    # the shared lists are read, never written into.
    site_index = bound_call_site_index(resolve)
    by_caller = site_index.by_caller
    # The same index keyed by BARE descriptor, for following a `lambda` argument into its
    # own body (`OI-73`): a call argument names the synthetic method without the module
    # coordinates the `caller` column carries, so the two spellings never match directly.
    by_bare_caller: dict[str, list[dict[str, Any]]] = {}
    for caller_symbol, caller_sites in by_caller.items():
        by_bare_caller[bare_descriptor(caller_symbol)] = caller_sites
    # The method symbols a `handler` capture joins a lambda's bare body name to
    # (spec 2026-09-21 §3c) — `arguments.handler_of`'s join, keyed the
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
    resolves_beans = spells_bean_via(words)
    if resolves_beans or any("handler" in entry.captures for entry in words.walked):
        method_symbols = workspace.once(method_symbols_of)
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
        field_sources = field_facts(workspace, field_sources_of(catalog))
    # §4's `method_annotation`: the constructing method's own annotations, read
    # through the shared index only where a root declares the word.
    annotations = (
        annotation_index(workspace)
        if any(root.method_annotation is not None for root in words.roots)
        else {}
    )
    supertypes = workspace.once(supertype_reference_by_type)
    # A list, not a set — NFR-1, the same reason single_call's own
    # `referenced` accumulator is one.
    referenced: list[str] = []
    # The walk's index, SHARED across every catalog in this resolve
    # (`index_build.shared_index`). `ChainContext` is frozen and rebuilt per caller, so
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
    walk_index = shared_index(resolve)
    flow = Flow(walk_index)
    # Which splits count for the caller's rows: those whose call sets a part they show,
    # read off the same steps and capture names the walk folds (`_parts_set`).
    counting = (
        None
        if published is None
        else lambda method, ordinal: counts(
            walk_index.calls.sites.get((method, ordinal)),
            published,
            words,
        )
    )
    # Rules 1 and 2 in the forward walk (review 3 re-review 2, C-2), read by the value walk's
    # own code. Inside a body the chain's value is handed to, a call configures it as it does in
    # the chain's own method: it is void, or it returns the object it was called on (`walk`).
    # Built only where a hand-off is met (`values.HandOffReader`).
    hand_offs = HandOffReader(
        walk_index,
        lambda: configuring_calls(words, walk_index.calls.sites.values()) | _void_calls(walk_index),
        counting,
    )
    step_parts = frozenset(
        field for step in words.steps for field in step.captures if field not in VIA_KEYS
    )
    # The execute-join's cross-method half, indexed once per catalog run (GUIDELINES §8.7):
    # one producer walk per argument of each declared executing call, never one per terminal
    # the chain walk reaches. Empty for a catalog declaring no `{owner, method}` join.
    joined, identified, handed_toward = joined_through_values(workspace, walk_index, words)
    # The steps that join through an argument (`receiver_arg`), by name — empty for every
    # catalog declaring none, which then indexes each site by its own `receiver` exactly as
    # before and pays nothing for the rule (GUIDELINES §8.7).
    extension_steps: dict[str, list[Step]] = {}
    for step in words.steps:
        if step.receiver_arg is not None:
            extension_steps.setdefault(step.method, []).append(step)
    caller_parameters = workspace.once(declared_parameters_of)
    # Where every walk records each chain end, for this loop to yield caller by caller.
    ends: list[ChainEnd] = []
    reached: set[tuple[str, int]] = set()
    contexts: dict[str, ChainContext] = {}

    def context_of(caller: str) -> ChainContext:
        """One caller's context, built once, for a chain walked back across methods: it folds
        each of its calls in the context of the method it is in. Kept only for the callers a
        walk back reaches: keeping every caller's held tens of thousands alive on a large
        module, a measured part of what the walk back first cost (spec 2026-10-30, "As
        built")."""
        if caller not in contexts:
            contexts[caller] = built_context(caller)
        return contexts[caller]

    def built_context(caller: str) -> ChainContext:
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
        return ChainContext(
            values=walk_index,
            flow=flow,
            counting=counting,
            hand_offs=hand_offs,
            context_of=context_of,
            step_parts=step_parts,
            caller=caller,
            sites=sites,
            by_receiver=by_receiver,
            words=words,
            joined=joined,
            identified=identified,
            handed_toward=handed_toward,
            catalog=catalog,
            facts=facts,
            field_sources=field_sources,
            by_caller=by_bare_caller,
            method_symbols=method_symbols,
            beans=beans,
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
        owner in site_index.positions_by_owner for root in words.roots for owner in root.owners
    )
    ends_a_chain = words.terminals.names | set(words.terminals.via_argument)
    # A call on the catalog's `router_object` whose facts name no owner is a call on the type
    # the catalog states for that name.
    held = words.router_object
    for caller, sites in by_caller.items():
        if held is not None:
            sites = [
                {**site, "owner": held.type}
                if site.get("owner") is None and site.get("receiver_field") == held.field
                else site
                for site in sites
            ]
        # Built at the first root or rootless terminal the caller has: most callers have
        # neither, and building one per caller per catalog was the walk's largest fixed cost
        # (spec 2026-10-30, "As built").
        context: ChainContext | None = None
        # Sites are already ordinal-ordered (the `call_sites` query), so a
        # fork — several rows sharing one receiver — is walked in ordinal
        # order too (NFR-1), via `by_receiver`'s own insertion order below.
        for site in sites:
            root = matching_root(site, words.roots)
            if root is None:
                continue
            if context is None:
                context = contexts.get(caller) or built_context(caller)
            rooted = replace(context, root=site)
            # A root's own captures fold ON TOP of whatever the chain already
            # carried before reaching it — the root is later in the chain, so
            # last-wins holds exactly as it does forward of here.
            captures = {**prefix_captures(site, rooted), **root_captures(root, site, rooted)}
            if root.continue_via is not None:
                captures[CONTINUE] = root.continue_via
            fold_bean_captures(captures, rooted)
            walk(site, captures, terminal=None, context=rooted)
            yield from ends
            ends.clear()
        # Ruling 5 (spec 2026-10-30): a terminal no root walk reached has its root in another
        # method — a builder started in a helper and finished here. After the root walks, so
        # a terminal they reached is never walked twice.
        for site in sites if walks_back else ():
            if str(site["name"]) not in ends_a_chain or site_key(site) in reached:
                continue
            if context is None:
                context = contexts.get(caller) or built_context(caller)
            if not reaches_terminal(site, context):
                continue
            if rootless is None:
                rootless = _rootless_walk(words, walk_index)
                # No call of the module matched a root: nothing is walked back from here on.
                walks_back = bool(rootless.declared)
                if not walks_back:
                    break
            _walk_back(site, context, context_of, rootless)
            yield from ends
            ends.clear()


def method_symbols_of(workspace: Workspace) -> dict[str, str]:
    """The module's method symbols by bare descriptor, first wins — the
    `Workspace.once` builder, so the walk and its consumer share one fold."""
    method_symbols: dict[str, str] = {}
    for row in workspace.query("method_symbols"):
        method_symbols.setdefault(bare_descriptor(str(row["symbol"])), str(row["symbol"]))
    return method_symbols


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
    # Whether a type is one no chain of the catalog can be on (`chain_types`).
    is_other: Callable[[str], bool] = lambda type_: False


def _rootless_walk(words: ChainWords, index: ValueIndex) -> _RootlessWalk:
    """The calls `_walk_back` chains through: every `(owner, name)` the module calls whose
    name is a root's or a step's, on an owner the entry names where it names one. Read off
    the module's own calls because the value walk matches a call on its exact owner and name,
    and most steps name no owner. A call whose body is in the module is never one: the walk
    crosses its return to the library call inside, as the execute-join's walk does
    (`joined_through_values`). `configuring` is `configuring_calls`' set, so the two walks
    agree on which calls configure a chain (ruling 4).

    Empty where the module calls no root of the catalog: a chain the walk back finds must
    start at one, so no terminal is walked there (GUIDELINES §8.7)."""
    owners_by_name: dict[str, list[tuple[str, ...] | None]] = {}
    for root in words.roots:
        owners_by_name.setdefault(root.method, []).append(root.owners)
    step_owners: dict[str, list[tuple[str, ...] | None]] = {}
    for step in words.steps:
        owners_by_name.setdefault(step.method, []).append(step.owners)
        step_owners.setdefault(step.method, []).append(step.owners)
    declared: set[tuple[str, str]] = set()
    in_module: set[tuple[str, str]] = set()
    root_names = {root.method for root in words.roots}
    started: list[Mapping[str, Any]] = []
    # The calls that take the chain as an argument (`receiver_arg`): what one gives, the chain
    # is on.
    extensions = [step for step in words.steps if step.receiver_arg is not None]
    extended: list[Mapping[str, Any]] = []
    types: set[str] = set()
    for site in index.calls.sites.values():
        name = str(site["name"])
        if name in root_names and matching_root(dict(site), words.roots) is not None:
            started.append(site)
            # A constructor root builds its owner (its descriptor hands back nothing); any
            # other root builds what it hands back (item 2 re-review, N1).
            built = (
                str(site["owner"])
                if name == "<init>"
                else returned_type(str(site.get("descriptor") or "()V"))
            )
            if built is not None:
                types.add(built)
        if extensions and matching_step(dict(site), extensions) is not None:
            extended.append(site)
        owner = str(site["owner"])
        named = owners_by_name.get(name)
        if named is None or not any(owners is None or owner in owners for owners in named):
            continue
        if any(owner in owners for owners in step_owners.get(name, ()) if owners is not None):
            types.add(owner)
        declared.add((owner, name))
        if site_key(site) in index.call_edges.reached:
            in_module.add((owner, name))
    if not started:
        return _RootlessWalk(frozenset(), frozenset())
    held = set() if words.router_object is None else {words.router_object.type}
    return _RootlessWalk(
        frozenset(declared - in_module),
        configuring_calls(words, index.calls.sites.values()),
        frozenset(types),
        other_types(index, [*started, *extended], owners_by_name, types | held),
    )


def _walk_back(
    terminal: dict[str, Any],
    context: ChainContext,
    context_of: Callable[[str], ChainContext],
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
    B list: `send(b) { Objects.requireNonNull(b); http.execute(b.build()); }` derived nothing).

    A terminal called on a type no chain of the catalog can be on (`chain_types`) is not read."""
    if not rootless.declared or (
        terminal["owner"] is not None and rootless.is_other(str(terminal["owner"]))
    ):
        return
    assert context.values is not None
    for producer, path in producer_paths(
        context.values,
        terminal,
        RECEIVER,
        replace(
            CHAIN,
            declared=rootless.declared,
            configuring=rootless.configuring,
            counting=context.counting,
        ),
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
            fold_site(terminal, captures, context)
            walk(
                terminal,
                captures,
                terminal=None,
                context=replace(context, root=terminal, path=path, inexact=True),
            )
            continue
        if not producer.chain:
            continue
        chain = [_site_at(caller, ordinal, context_of) for caller, ordinal in producer.chain]
        root = matching_root(chain[0], context.words.roots)
        if root is None:
            continue
        rooted = replace(context_of(str(chain[0]["caller"])), root=chain[0])
        captures = {
            **prefix_captures(chain[0], rooted),
            **root_captures(root, chain[0], rooted),
        }
        if root.continue_via is not None:
            captures[CONTINUE] = root.continue_via
        fold_bean_captures(captures, rooted)
        for site in chain[1:]:
            fold_site(site, captures, context_of(str(site["caller"])))
        fold_site(terminal, captures, context)
        walk(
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
    caller: str, ordinal: int, context_of: Callable[[str], ChainContext]
) -> dict[str, Any]:
    """The call site `(caller, ordinal)`, as its caller's own walk reads it."""
    return next(site for site in context_of(caller).sites if int(site["ordinal"]) == ordinal)


def configuring_calls(
    words: ChainWords, sites: Iterable[Mapping[str, Any]]
) -> frozenset[tuple[str, str, str]]:
    """The `(owner, name, descriptor)` of each of `sites` that a step or terminal of
    `words` declares `returns_receiver: true`, in the site's own spelling — the exact
    overload the step matched, never every overload of its name: the set the value walk's chain
    reader takes as `configuring` (ruling 4, spec 2026-10-30, the backward half). Matched
    as the forward walk matches a step (`matching_step`), so the two walks agree on which
    calls configure a chain."""
    flagged = [step for step in words.steps if step.returns_receiver]
    terminals = words.terminals.returns_receiver
    if not flagged and not terminals:
        return frozenset()
    methods = {step.method for step in flagged} | {terminal.method for terminal in terminals}
    return frozenset(
        (str(site["owner"]), str(site["name"]), str(site.get("descriptor")))
        for site in sites
        if str(site["name"]) in methods
        and (
            matching_step(dict(site), flagged) is not None
            or matching_step(dict(site), terminals) is not None
        )
    )


def _void_calls(index: ValueIndex) -> frozenset[tuple[str, str, str]]:
    """Every call of the module that returns nothing (D00 §5: `result` null), as `(owner, name,
    descriptor)`: inside a body the chain's value is handed to, such a call on it configures it,
    as a void call in the chain's own method does (`walk`). A construction is not one: it makes
    its value."""
    return frozenset(
        (str(site["owner"]), str(site["name"]), str(site.get("descriptor")))
        for site in index.calls.sites.values()
        if site.get("result") is None and site["name"] != "<init>"
    )


def _receiver_of(site: dict[str, Any], extension_steps: dict[str, list[Step]]) -> Any:
    """The value id `site` joins a chain through (spec 2026-10-26 §3c): its own `receiver`,
    or — where it matches a step declaring `receiver_arg: N` — argument N's value id. An
    extension function compiles to a STATIC method, so `HttpRequestKt.url(builder, "…")`
    has a null `receiver` and the builder it extends is argument 0, an `instance`
    whose `source` is the builder's id. The step's owner and descriptor still decide the
    match, so a same-named call anywhere else joins as it always did. An argument carrying
    no `source` joins nothing, as a null `receiver` does.

    The FORWARD walk's join: a step is reached from the chain it extends. The backward
    prefix walk (`prefix_captures`) still reads each producer's own `receiver`, so it
    stops at an extension call, as it stops at any static call."""
    candidates = extension_steps.get(str(site["name"]))
    if candidates:
        step = matching_step(site, candidates)
        if step is not None:
            argument = arg_at(site["arguments"], step.receiver_arg)
            return None if argument is None else argument.get("source")
    return site["receiver"]
