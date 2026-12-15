"""Draws a trace as a sequence-diagram view."""

from collections.abc import Callable

from sextant.application.query.trace import Step, Trace
from sextant.domain.closed_sets import Resolution, TraceStop
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor, method_name, owner_of, without_type_marker
from sextant.egress.render.viewmodel import (
    SequenceAlternatives,
    SequenceBranch,
    SequenceMessage,
    SequenceParticipant,
    simple_name,
)


def _sequence_view(
    trace: Trace, redactor: Redactor
) -> tuple[list[SequenceParticipant], list[SequenceMessage | SequenceAlternatives]]:
    """One trace as participants and messages — the projection, where every
    decision about the diagram is made (M07 "The renderer adds nothing").

    A participant is the OWNING TYPE of a method, not the method: a sequence
    diagram's lifeline is the thing that holds state and receives calls, and a
    lifeline per method would draw `OmsOrderServiceImpl` four times over on
    `/order/list` alone. First-appearance order, root first, then each step's
    caller before its target — the walk's own order, so the diagram and the
    step table are the same sequence read two ways (NFR-1).

    **An arrow ends at the body the walk EXPANDED, not at the type the
    compiler named** — the `callee`, falling back to the `target` where no
    body was read. The two differ exactly where dispatch resolved an
    interface call into its implementation, and drawing the interface there
    breaks the diagram outright: on `/order/list` the arrow would land on
    `OmsOrderService`, and `OmsOrderServiceImpl` would then send four
    messages nobody ever sent it — a lifeline appearing from nowhere, which
    is a diagram a reader cannot follow. The declared type is not lost: the
    message label names it (`_message_label`), and the step table's `Call`
    column carries both descriptors in full.
    """
    participants: dict[str, str] = {}

    def _participant(descriptor: str) -> str:
        owner = owner_of(descriptor)
        # A descriptor with no owner is a free function — it has no type to
        # draw, so it is its own lifeline, keyed by the whole descriptor so
        # two of them can never merge.
        key = descriptor if owner is None else owner
        if key not in participants:
            participants[key] = f"a{len(participants)}"
        return participants[key]

    # The root's own lifeline first, before any step: a root whose body calls
    # nothing still draws as itself rather than as an empty diagram, and the
    # leftmost lifeline is always the thing that starts the work.
    _participant(bare_descriptor(trace.root.handler))

    def _message(step: Step) -> SequenceMessage:
        return SequenceMessage(
            source=_participant(bare_descriptor(step.caller)),
            target=_participant(_reached(step)),
            label=_message_label(step, redactor),
        )

    messages = _grouped(list(trace.steps), _message)
    labels = _sequence_labels(participants)
    messages = _named(messages, labels)
    drawn = [
        SequenceParticipant(identifier, labels[identifier]) for identifier in participants.values()
    ]
    return drawn, messages


def _named(
    messages: list["SequenceMessage | SequenceAlternatives"], labels: dict[str, str]
) -> list["SequenceMessage | SequenceAlternatives"]:
    """Every alternatives branch's participant ID replaced by that lifeline's display
    label — a second pass because the labels are not known until every participant has
    been seen (`_sequence_labels` disambiguates a colliding simple name against the whole
    set)."""
    return [
        message
        if isinstance(message, SequenceMessage)
        else SequenceAlternatives(
            branches=tuple(
                SequenceBranch(
                    label=labels[branch.label],
                    messages=tuple(_named(list(branch.messages), labels)),
                )
                for branch in message.branches
            )
        )
        for message in messages
    ]


def _grouped(
    steps: list[Step], message: Callable[[Step], SequenceMessage]
) -> list[SequenceMessage | SequenceAlternatives]:
    """`steps` as messages, with each NARROWED call site's candidates folded into one
    alternatives block (F7 §8.3, W32).

    **Why this is not cosmetic.** A `narrowed` site is several candidate bodies with none
    picked, and the walk records one step per candidate followed by that candidate's whole
    subtree. Drawn flat they read as a sequence — `spring-petclinic-rest`'s
    `ClinicServiceImpl#saveOwner` draws `save` to the JDBC repository and, eight arrows
    later, `save` to the JPA one, so the diagram says the service saves twice when at most
    one repository answers the call. 34 such sites in that corpus's `call_edges`, of which
    **31 are reached by a trace** and therefore appear in the document — the other three
    are in the graph and in no walk, and this sentence used to weld the two numbers
    together.

    **The ranges are already contiguous, which is what makes this possible.** The walk is
    depth-first, so a candidate is immediately followed by everything it leads to and then
    by the next candidate: a branch is the candidate's own step plus every following step
    DEEPER than it. Nothing is reordered and nothing is dropped — the same messages come
    out in the same order, inside a block that says what they are.

    A group is keyed on `(caller, ordinal)`, which is the call SITE (D00 §5), and only a
    site whose steps are `narrowed` groups: two steps sharing an ordinal is exactly the
    shape dispatch produces when it could not pick, and one step is an ordinary call
    however it resolved.
    """
    drawn: list[SequenceMessage | SequenceAlternatives] = []
    index = 0
    while index < len(steps):
        step = steps[index]
        span = _candidate_span(steps, index)
        if span is None:
            drawn.append(message(step))
            index += 1
            continue
        branches: list[SequenceBranch] = []
        for start, end in span:
            first = message(steps[start])
            branches.append(
                SequenceBranch(
                    # The participant ID this branch's own first arrow points at, resolved
                    # to a display name by `_named` once `_sequence_labels` has decided
                    # what every lifeline is called. Taken from the message rather than
                    # spelled again here: the branch names exactly the thing its arrow
                    # lands on, and two rules for one name would let a colliding simple
                    # name be disambiguated on the lifeline and stay ambiguous in the
                    # branch that names it.
                    label=first.target,
                    messages=(first, *_grouped(steps[start + 1 : end], message)),
                )
            )
        drawn.append(SequenceAlternatives(branches=tuple(branches)))
        index = span[-1][1]
    return drawn


def _candidate_span(steps: list[Step], index: int) -> list[tuple[int, int]] | None:
    """The `(start, end)` range of each candidate of the NARROWED site beginning at
    `index`, or None where that step is not one.

    A candidate's range runs to the next step at its own depth or shallower, which is
    where its subtree ends — the walk being depth-first is the whole of why that holds.

    **The `depth` equality below is defensive and currently unreachable**, stated rather
    than left as a clause a reader assumes is load-bearing: `_walk` expands a method once
    per trace (`expanded`), so every step naming one caller comes from that caller's
    single frame and shares its depth. Removing the check changes no output and fails no
    test. It stays for the reason the `len(spans) > 1` guard stays — the invariant is the
    walk's, not this function's — and it is the `caller`/`ordinal` equality that does the
    real work, which `test_two_narrowed_sites_in_one_caller_are_two_blocks` pins against a
    live shape.
    """
    first = steps[index]
    if first.resolution != Resolution.NARROWED:
        return None
    spans: list[tuple[int, int]] = []
    cursor = index
    while (
        cursor < len(steps)
        and steps[cursor].resolution == Resolution.NARROWED
        and (steps[cursor].caller, steps[cursor].ordinal) == (first.caller, first.ordinal)
        and steps[cursor].depth == first.depth
    ):
        end = cursor + 1
        while end < len(steps) and steps[end].depth > first.depth:
            end += 1
        spans.append((cursor, end))
        cursor = end
    # One candidate is not an alternative to anything: a `narrowed` row can stand alone
    # where dispatch found exactly one body but could not commit to it, and a one-branch
    # `alt` would tell a reader there is a choice where there is none.
    return spans if len(spans) > 1 else None


def _sequence_labels(participants: dict[str, str]) -> dict[str, str]:
    """Each participant id's display label: the owning type's simple name, or
    — for every member of a group whose simple names COLLIDE — the full
    descriptor with its type marker stripped.

    `_disambiguated_shape_names`' rule, applied per diagram (§13.5). Two
    distinct types reading as one lifeline label is not cosmetic: a diagram
    showing `Order` twice, or worse showing `com/a/Order` and `com/b/Order`
    under one name a reader assumes is one type, asserts a call between things
    that never touched. The fallback goes all the way to the key this dict is
    built on, which is unique by construction."""
    by_simple: dict[str, list[str]] = {}
    for key in participants:
        by_simple.setdefault(simple_name(key), []).append(key)
    labels: dict[str, str] = {}
    for name, colliding in by_simple.items():
        for key in colliding:
            labels[participants[key]] = name if len(colliding) == 1 else without_type_marker(key)
    return labels


def _reached(step: Step) -> str:
    """The BARE descriptor of the body this step reaches — the `callee` where
    the walk read one, the `target` the compiler wrote where it did not.

    One function, because the diagram's arrow and the diagram's participant
    list must agree about it: computed twice, a lifeline could be registered
    for one descriptor and addressed by another, and mermaid would silently
    draw an extra actor rather than fail.

    A `throw` whose type was unread (`G-52`) has neither: the arrow lands on the
    method that exits, drawn as a self-arrow — the `(dynamic)` precedent — because a
    lifeline is a type that holds state and receives calls, and a type nobody named
    is not one."""
    if step.target is None:
        return bare_descriptor(step.caller)
    return step.target if step.callee is None else bare_descriptor(step.callee)


def _message_label(step: Step, redactor: Redactor) -> str:
    """One arrow's whole text: the method called, where it was DECLARED if
    that is not where it landed, and then what the walk did about it.

    `(declared X)` is what keeps the arrow honest after it was redirected to
    the implementing body: the source says `orderService.list(...)` and a
    diagram silently naming `OmsOrderServiceImpl` would be a claim about
    dispatch presented as a claim about the code. Named by simple name only —
    the step table's `Call` column carries both descriptors in full, and a
    package path inside an arrow label is unreadable.

    `(dynamic)` is not decoration either. An `invokedynamic` step names the
    body the site CREATES, and the lambda runs later, elsewhere, if at all —
    an arrow reading like an ordinary call there is the one place this diagram
    could assert something the graph does not say.

    `via <protocol> <path>` is a call that left for the wire and lands on this
    module's own handler (spec 2026-10-25 §3d): the arrow ends at the handler,
    `(declared ClientCalls)` says what the code called, and this says how it
    got there. The path passes the redactor, as `_reaches_cell`'s does.

    `[stop]` marks a lifeline the walk did not enter, which is where the trace
    ends on that branch; a step with no stop was expanded, and its own calls
    follow.

    `throw` is the whole verb on a throw step (`G-52`). Its target is the thrown
    TYPE and names no method, so `method_name` of it is empty — measured, the arrow
    to `UninitializedMessageException` read `a2->>a7:  [boundary]`, a lifeline entered
    by nothing a reader could name. The lifeline is the exception type, which is right:
    the method leaves through it."""
    if step.invoke_kind == "throw":
        label = "throw" if step.target is not None else "throw (type unread)"
        return label if step.stop is None else f"{label} [{step.stop}]"
    # Only a throw step may lack a target (`query/trace.py`'s `Step`), and it returned.
    target = step.target or ""
    label = method_name(target)
    declared = owner_of(target)
    landed = owner_of(_reached(step))
    if declared is not None and landed != declared:
        label = f"{label} (declared {simple_name(declared)})"
    if step.invoke_kind == "dynamic":
        label = f"{label} (dynamic)"
    if step.via is not None:
        label = f"{label} via {redactor.redact_text(step.via)}"
    if step.stop is not None:
        label = f"{label} [{step.stop}]"
    return label


def _alternative_sites(trace: Trace) -> int:
    """How many call sites in this trace narrowed to SEVERAL bodies (F7 §8.3, W32).

    One per site, not per candidate: two candidates on one site is one choice a reader
    has to make, and counting the arrows would say two.
    """
    sites: set[tuple[str, int]] = set()
    counted: dict[tuple[str, int], int] = {}
    for step in trace.steps:
        if step.resolution != Resolution.NARROWED:
            continue
        key = (step.caller, step.ordinal)
        counted[key] = counted.get(key, 0) + 1
        if counted[key] > 1:
            sites.add(key)
    return len(sites)


def _trace_elision(trace: Trace) -> str:
    """What this trace's diagram leaves out, counted from the trace itself.

    Every step IS drawn — there is no cap and no filter, so the count is not
    the elision. What the diagram elides is what the WALK did not enter, and
    the counts say how much of each: a diagram whose arrows all end at
    lifelines nobody opened looks like a complete picture of a shallow system,
    and it is a complete picture of where we stopped looking.

    Zero-count clauses are omitted rather than printed as `0`, and the
    ordering is fixed, so the sentence is a function of the trace alone
    (NFR-1). Each count is phrased as a noun and a number rather than as a
    subject and a verb, so no clause has to agree with a count nobody can
    predict — the mistake `_stale_sentence` fixes with a plural `s` and this
    would need four of."""
    stops = {stop: 0 for stop in TraceStop}
    for step in trace.steps:
        if step.stop is not None:
            stops[step.stop] += 1
    # F7 §8.3 (W32). Counted from the steps rather than from the built diagram, so this
    # sentence and the arrows cannot disagree about how many choices there are.
    alternatives = _alternative_sites(trace)
    drawn = (
        "This root calls nothing, so the diagram is its own lifeline and no arrow at all."
        if not trace.steps
        else (
            f"All {len(trace.steps)} step{'' if len(trace.steps) == 1 else 's'} of this "
            f"trace {'is' if len(trace.steps) == 1 else 'are'} drawn, and none is dropped"
            + (
                "."
                if not alternatives
                else (
                    f" — but {alternatives} call site{'' if alternatives == 1 else 's'} "
                    f"here dispatch{'es' if alternatives == 1 else ''} to SEVERAL bodies "
                    "with none picked, and each is drawn as an `alt` block: exactly one "
                    "branch of each runs, never all of them, and which one is a runtime "
                    "question this analysis does not answer."
                )
            )
        )
    )
    parts = [
        (
            "Reachability, not execution: an arrow is a call the compiler recorded, not "
            "one observed to run, and branches are not distinguished — no order here is "
            "claimed to have happened."
        ),
        drawn,
    ]
    if stops[TraceStop.BOUNDARY]:
        parts.append(
            "Arrows ending at a lifeline this workspace read no body for — a library, the "
            "JDK, a mapper or a sibling build module alike — which the walk did not "
            f"enter: {stops[TraceStop.BOUNDARY]}."
        )
    if stops[TraceStop.REVISITED]:
        parts.append(
            "Arrows naming a method already expanded earlier in this trace, whose own "
            f"calls are drawn at that first arrow and not repeated here: "
            f"{stops[TraceStop.REVISITED]}."
        )
    if stops[TraceStop.CYCLE]:
        parts.append(
            "Arrows whose callee is already on the path from the root — recursion, stated "
            f"and not followed: {stops[TraceStop.CYCLE]}."
        )
    return " ".join(parts)
