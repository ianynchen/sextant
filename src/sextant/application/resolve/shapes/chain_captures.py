"""Folds the captures each reached site adds to a chain.

Why captures fold backward from each root too: `chains.py`'s docstring, the paragraph "The
same link is followed BACKWARD".
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.shapes.arguments import CAPTURED_AT, arg_at, string_value
from sextant.application.resolve.shapes.chain_context import ChainContext
from sextant.application.resolve.shapes.chain_entries import Root, Step
from sextant.application.resolve.shapes.chain_match import (
    chain_key_of,
    matching_root,
    matching_step,
)
from sextant.application.resolve.shapes.chain_words import (
    ARG_REFERENCE,
    BEAN_VIA,
    COLLECTED,
    COMPOSE,
    DIRECTION,
    POISONED,
    REFERENCE_KEYS,
    UNRESOLVED_ARGUMENT,
    VERBS_TO_READ,
    arg_index,
    capture_reference,
    is_verb_list,
    reads_an_argument,
    respell_verb,
    valid_bean_via,
)
from sextant.domain.symbols import bare_descriptor


def prefix_captures(
    root_site: dict[str, Any], context: ChainContext, roots: Sequence[Root] = ()
) -> dict[str, Any]:
    """The captures the chain already carried BEFORE its root — the same
    `result → receiver` link `walk` follows forward, followed backward from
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
                if site is not current and chain_key_of(site) == receiver
            ),
            None,
        )
        links.append((receiver, current, producer))
        if producer is None:
            break
        current = producer
    owned = [step for step in context.words.steps if step.owners is not None]
    configuring = [step for step in owned if step.returns_receiver]
    captures: dict[str, Any] = {}
    # `reversed`: `links` was collected from the root outward, so this
    # folds the outermost producer first — real chain order, which is what
    # makes last-wins mean the same thing on both sides of the root.
    for receiver, reader, producer in reversed(links):
        if producer is not None:
            root = matching_root(producer, roots)
            if root is not None:
                captures.update(root_captures(root, producer, context))
            else:
                step = matching_step(producer, owned)
                if step is not None:
                    _accumulate(captures, step_captures(step, producer), step.repeats)
        if configuring:
            for step, site in _configured_before(receiver, reader, configuring, context):
                _accumulate(captures, step_captures(step, site), step.repeats)
    return captures


def _configured_before(
    value: Any,
    reader: dict[str, Any],
    configuring: list[Step],
    context: ChainContext,
) -> list[tuple[Step, dict[str, Any]]]:
    """The calls on `value` before `reader` reads it that match a `returns_receiver` step
    in `configuring`, in ordinal order, each followed by the flagged calls made on its own
    result (which is `value` again) before `reader` — the backward half of `_fold_or_fork`'s
    in-place fold, for `prefix_captures`."""
    found: list[tuple[Step, dict[str, Any]]] = []
    for site in context.by_receiver.get(value, []):
        if site is reader or int(site["ordinal"]) >= int(reader["ordinal"]):
            continue
        step = matching_step(site, configuring)
        if step is None:
            continue
        found.append((step, site))
        same_object = chain_key_of(site)
        if same_object is not None:
            found.extend(_configured_before(same_object, reader, configuring, context))
    return found


def root_captures(root: Root, site: dict[str, Any], context: ChainContext) -> dict[str, Any]:
    """What one root contributes at its site: its captures (spec 2026-09-21
    §4's `method_annotation` among them) and its direction and composition
    under their reserved keys. Seeded by the root walk, and folded backward
    where the continuation's prefix reaches a root (`prefix_captures`) —
    less `CONTINUE`, which the root walk adds itself: it is the walk's own
    instruction, not a capture, and a root reached backward is not handing
    its value on."""
    captures = {
        **resolve_captures(root.captures, site),
        **_method_annotation_capture(root, context),
    }
    if root.direction is not None:
        captures[DIRECTION] = root.direction
    if root.compose is not None:
        captures[COMPOSE] = root.compose
    written = _root_metadata_entries(root, site)
    if written:
        captures[COLLECTED] = written
    return captures


def _root_metadata_entries(root: Root, site: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """The entries a root's `metadata_from` reads off its own call: each written keyword, its
    argument read by the value walk where the entry is made (`walk`)."""
    entries = []
    for keyword, kind in root.metadata:
        read = resolve_captures({"value": {"keyword": keyword}}, site)["value"]
        if read is not None:
            name = {"kind": "string", "value": keyword}
            entries.append({"kind": kind, "name": name, "value": read, "walk": True})
    return tuple(entries)


def fold_captures(
    captures: dict[str, Any], folded: dict[str, Any], repeats: Sequence[str] = ()
) -> None:
    """Last wins (D02 §4), except for a field a catalog poison already holds:
    `POISONED` stays to the chain's end, so the `handle` after a `divert`
    never becomes the row's handler (spec 2026-09-21 §5, §0b A5). A guard's
    own `UNRESOLVED_ARGUMENT` is not a poison and is overwritten as it always
    was. A field the step `repeats` is added to instead (`_appended`)."""
    for field, value in folded.items():
        if captures.get(field) is POISONED:
            continue
        captures[field] = _appended(captures.get(field), value) if field in repeats else value


def _accumulate(captures: dict[str, Any], folded: dict[str, Any], repeats: Sequence[str]) -> None:
    """`captures.update(folded)` for the walk back across a producer chain, with the fields
    the step `repeats` added to instead of overwritten."""
    for field, value in folded.items():
        captures[field] = _appended(captures.get(field), value) if field in repeats else value


def _appended(earlier: Any, value: Any) -> Any:
    """What a repeating field holds after one more call (spec 2026-10-30 §3g item 1): a
    tuple, oldest first, so each branch of a fork keeps its own by copy, as `COLLECTED`
    does. A catalog poison is the value itself, not an entry to add to, so it replaces the
    tuple and stays (`fold_captures`)."""
    if value is POISONED:
        return value
    if earlier is None:
        return (value,)
    return (*earlier, value) if isinstance(earlier, tuple) else (earlier, value)


def _method_annotation_capture(root: Root, context: ChainContext) -> dict[str, Any]:
    """The capture a root's `method_annotation` reads off the constructing
    method (spec 2026-09-21 §4): `{into: <string argument>}` where the method
    carries the annotation with that attribute as a string literal —
    `@ServiceActivator(inputChannel = "orders")` on the factory method that
    builds the outbound handler — and nothing at all otherwise. Absent is no
    claim: the chain then derives exactly as it would without the word."""
    if root.method_annotation is None:
        return {}
    annotation, arg, into = root.method_annotation
    for used, args in context.annotations.get(context.caller, []):
        if used == annotation and isinstance(args.get(arg), str):
            return {into: {"kind": "string", "value": args[arg]}}
    return {}


def step_captures(step: Step, site: dict[str, Any]) -> dict[str, Any]:
    """The captures one matched step contributes for `site` — plain
    `resolve_captures` where the step declares no `when`, and D02 §2's
    `fluent` style's three-way guard answer otherwise, read off `site`'s own
    arguments:

    - the guard argument is a string literal equal to the guard's `equals` —
      the step's own captures apply, exactly as an unguarded step's would;
    - the guard argument is a string literal, but a DIFFERENT one — the
      step still matched the chain (D02 §2's `fluent` style: "the step
      matches the chain either way"), only its captures do not apply, so nothing here
      overwrites whatever an earlier step already folded in;
    - anything else (no argument at that position, the wrong kind, or the
      compiler's own `unresolved`) poisons every ARGUMENT capture this step
      declares to `UNRESOLVED_ARGUMENT` — it might have been the guarded
      key, and an unreadable key must never let a chain preserve an
      earlier confident answer.

    Only the `ARGUMENT_FIELDS` are poisoned (final review, minor): every
    other declared field is a literal the catalog already knows, not a
    position read off the call site, and none of their readers has an
    `unresolved` form to fall through to. `channel_via` is the case that
    proved it — `merged_captures` folds a step's own ladder in under that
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
    poisoned = dict.fromkeys(step.poisons, POISONED)
    when = step.when
    if when is None:
        return {**poisoned, **resolve_captures(step.captures, site)}
    guard = arg_at(site["arguments"], when.arg)
    if guard is not None and guard.get("kind") == "string" and isinstance(guard.get("value"), str):
        if guard["value"] == when.equals:
            return {**poisoned, **resolve_captures(step.captures, site)}
        return poisoned
    return {
        **poisoned,
        **{
            field: UNRESOLVED_ARGUMENT
            for field, value in step.captures.items()
            if reads_an_argument(field, value)
        },
    }


def fold_lambda_captures(captures: dict[str, Any], context: "ChainContext") -> None:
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
    bounds `prefix_captures` bounds this too.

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
            captures[COLLECTED] = (*(captures.get(COLLECTED) or ()), *collected)


def _captures_of_body(
    symbol: str, context: "ChainContext"
) -> tuple[dict[str, Any], tuple[dict[str, Any], ...]]:
    """Everything the chain inside one lambda body captured and collected.

    Its sites are found by the lambda's own symbol — the fact stream records them under it
    as `caller`, exactly as it records any other method's — and linked by the same
    `result → receiver` key `walk` follows. The head is the site no other site in the body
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
    produced = {chain_key_of(site) for site in sites}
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
        step = matching_step(site, context.words.steps)
        if step is None:
            continue
        folded.update(step_captures(step, site))
        collected = (*collected, *step_collects(step, site))
    return folded, collected


def step_collects(step: Step, site: dict[str, Any]) -> tuple[dict[str, Any], ...]:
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
    collects = step.collects
    if collects is None:
        return ()
    arguments = site["arguments"]
    name = (
        None
        if collects.name is None
        else arg_at(arguments, arg_index(collects.name))
        if ARG_REFERENCE.match(collects.name)
        else {"kind": "string", "value": collects.name}
    )
    value = arg_at(arguments, arg_index(collects.value))
    return tuple(
        {"kind": collects.kind, "name": name, "value": held} for held in _held_values(value)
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


def resolve_captures(declared: Mapping[str, Any], site: dict[str, Any]) -> dict[str, Any]:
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
        if valid_bean_via(value):
            # Spec 2026-09-21 §4: the argument is a bean REFERENCE. Held with
            # the site's own caller until `fold_bean_captures` resolves it —
            # a `parameter` argument is an index into THAT method's signature,
            # and a marker folded up out of a lambda body would otherwise be
            # read against the enclosing method's.
            resolved[field] = {
                "kind": BEAN_VIA,
                "argument": arg_at(site["arguments"], arg_index(value[BEAN_VIA])),
                "caller": site["caller"],
            }
        elif field == "http_method" and is_verb_list(value):
            resolved[field] = listed_verbs(value, site)
        elif reads_an_argument(field, value):
            reference = capture_reference(value)
            read = own_method(arg_at(site["arguments"], reference), site)
            # The written argument the reference names, which is the position the walk reads.
            slot = None if reference is None else argument_slot(site["arguments"], reference)
            # No slot, nothing to name: a capture that is not a positional read, an argument
            # the call does not write, or one an unpacked value may be, is a position the walk
            # cannot be told and must not be asked about.
            resolved[field] = (
                read if slot is None or slot == UNPACKED_SLOT else captured_at(read, site, slot)
            )
        else:
            resolved[field] = value
    return resolved


def listed_verbs(declared: Mapping[str, Any], site: dict[str, Any]) -> Any:
    """The verbs a list-form `http_method` capture reads off `site` (N8): the `absent_value` verb
    where the argument is not written or is `None`; one string argument per element, each
    respelled by `case`, where it is a list or set the code writes (an empty one is an empty
    tuple: no verb at all, which the engine reads as a refusal); and the argument itself where
    it is anything else, which reads as no verb, the honest gap."""
    reference = {key: declared[key] for key in REFERENCE_KEYS if key in declared}
    argument = arg_at(site["arguments"], reference)
    case = declared.get("case")
    absent = declared.get("absent_value")
    if argument is None or argument.get("kind") == "null":
        return None if absent is None else respell_verb(str(absent), case)
    elements = argument.get("elements")
    if argument.get("kind") == "array" and all(
        string_value(element) is not None for element in elements or ()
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
        **(captured_at(argument, site, slot) or {}),
        VERBS_TO_READ: (case, None if absent is None else respell_verb(str(absent), case)),
    }


def captured_at(
    argument: dict[str, Any] | None, site: dict[str, Any], slot: int
) -> dict[str, Any] | None:
    """The site and slot a capture was READ AT, carried with the capture (Task 9).

    **The walk names a position by `(caller, ordinal, slot)`** — `Walk.of_site` builds
    exactly that origin — and the ordinal is not decoration: `core._used_at` reads it as
    "where a value is USED", which is what bounds the `escapes` window. A capture folds up
    out of a chain and loses the site it came from, so without this a hop could only be
    resolved with no ordinal at all, and `through` reads that as the whole tail of the
    method: every value's escape window widens and destinations that resolve today answer
    `escapes` instead.

    Carried ON the argument rather than beside it because a capture travels through
    `fold_captures`, `fold_lambda_captures` and `fold_bean_captures` as a single value; anything
    kept alongside would have to be folded in step with it, in four places, and the first
    one missed would be silent.

    Every reader of these arguments selects the keys it wants (`kind`, `value`, `source`,
    `elements`), so an extra key travels harmlessly — the same way `own_method`'s
    `caller` already does.
    """
    if argument is None:
        return None
    # An argument read through a hand-off already says where it was read (`read_through`).
    if CAPTURED_AT in argument:
        return argument
    return {**argument, CAPTURED_AT: (site["caller"], site["ordinal"], slot)}


def own_method(argument: dict[str, Any] | None, site: dict[str, Any]) -> dict[str, Any] | None:
    """The argument with the site's own caller stamped on it, of every kind and through
    every `elements` and `candidates` it holds (ruling 2 of the object-identity design).

    A value id (`source`) and a parameter index are both meaningful only inside the
    method that wrote them (D00 §5), and captures fold up out of lambda bodies into a
    chain whose own method is the enclosing one: read there, a lambda's `source: 20` is
    the enclosing method's call 20, and its `parameter 1` is the enclosing signature's.
    So each argument carries its method, and its readers (`sites_of`, `parameters_of`)
    look it up there rather than in the chain's. The same discipline as the `bean_via`
    marker `resolve_captures` builds above, for the same reason. The `parameter` rung of the
    field ladder (spec 2026-09-21 §3c) reads the same key."""
    if argument is None:
        return None
    # An argument read through a hand-off already carries its own method (`read_through`).
    if CAPTURED_AT in argument:
        return argument
    stamped = {**argument, "caller": site["caller"]}
    for key in ("elements", "candidates"):
        held = argument.get(key)
        if isinstance(held, list):
            stamped[key] = [
                own_method(member, site) if isinstance(member, dict) else member for member in held
            ]
    return stamped
