"""Builds the trace sections of the document."""

import json
from collections.abc import Mapping, Sequence

from sextant.application.query.trace import Step, Trace

# The root a trace ran from, for the addresses it carries (2Q close, defect 1).
# Imported for its TYPE and read field by field: the join from a root to the
# addresses that reach it was made in `resolve/passes/roots.py`, and re-making it here
# is the derivation "Egress is read-only" exists to forbid.
from sextant.application.resolve.passes.roots import Root
from sextant.domain.closed_sets import ANY_METHOD, PATH_KIND_PATTERN
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor
from sextant.egress.render.diagrams import sequence_diagram
from sextant.egress.render.document_model import (
    NONE_RECORDED,
    DetailEntry,
    MachineDetail,
    MachineDiagram,
    MachineList,
    MachineParagraph,
    MachineTable,
    Run,
    Section,
    code_run,
    runs_of,
    text_run,
)
from sextant.egress.render.trace_candidates import candidate_entries
from sextant.egress.render.trace_sequence import sequence_view, trace_elision
from sextant.egress.render.wire_cells import short_handler, wire_address

# --------------------------------------------------------------------------
# `## Traces` (2Q `G4`/`I3`, FR-6/FR-7) — the walk, rendered.
#
# **This section renders; it does not decide.** Every column below is a field
# `application/query/trace.py` already carries, spelled out rather than
# summarised, and the four places a reader could be misled are stated in the
# section's own preamble rather than fixed here by a rule this file invented:
#
# - **`revisited`.** A method is expanded once per trace, so a path through
#   the table is not always followable to a terminal. The step is still a ROW
#   — dropping it would delete the call — and its `Stop` says `revisited`,
#   which means "this callee's own calls are drawn at its first appearance
#   above". The renderer neither copies that subtree here (exponential on an
#   ordinary diamond, D01's own reason for not storing traces) nor hides the
#   call.
# - **Reachability, never execution.** Said in the preamble, said again in
#   every diagram's `Elides:`, and built into the diagram: there are no return
#   arrows, because the walk records what a callee HANDS BACK and never when
#   control comes back.
# - **`Reaches` is read, not decided here** (W30). `terminal_kind` gained a
#   producer — `resolve/passes/terminals.py`, over catalog data — so this column
#   renders what that pass wrote and classifies nothing itself. Inventing the
#   classification here would be derivation hiding in presentation, which the
#   import-linter contract exists to forbid; the note that used to stand here
#   said `terminal_kind` had no producer at all, which stopped being true in
#   the same commit that added this column.
# - **Cross-module stops read as `boundary` too**, because no body was read in
#   THIS workspace — which is the truth about what was measured and an
#   under-report of what exists. Stated where the reader meets it. `Reaches`
#   does NOT separate them either: a sibling-module call and a third-party
#   call both read `unresolved` unless a catalog names the type, so the `Call`
#   column's full descriptor is still what a reader tells them apart by.
# --------------------------------------------------------------------------

_TRACE_HEADERS = (
    "Reached by",
    "Root",
    "Starts as",
    "Depth",
    "Steps",
    "Terminals",
    "Detail",
)

_TRACE_STEP_HEADERS = (
    "Depth",
    "Caller",
    "Call",
    "Dispatch",
    "Resolution",
    "Value",
    "Returns",
    "Stop",
    # F7 §8.2 (W30). What the call REACHES, beside why the walk stopped — the two answer
    # different questions and a step carries both.
    "Reaches",
)

# What a reader has to know before the first table, in the machine's own
# words. Every line is a property of the WALK rather than of this rendering —
# which is why they are stated once here and not repeated per trace, and why
# the wording matches `application/query/trace.py`'s own docstring rather than
# paraphrasing it.
_TRACE_PREAMBLE = (
    (
        "`Reached by` is the wire address a request arrives at, spelled exactly as the "
        "inbound endpoint table above spells it, so a trace can be found by the URL a "
        "reader knows. A handler serving several addresses is ONE trace listing all of "
        "them — the walk is the same walk whichever address invoked it — and `no wire "
        "address` is a root nothing on the wire reaches, a scheduled job above all. "
        "That is an absence, not an unread value; `(unresolved)` is how this document "
        "says a half of an address was not read."
    ),
    (
        "A trace is REACHABILITY, never execution: every step is a call the compiler "
        "recorded, branches are not distinguished, and two `return` statements are two "
        "possible answers rather than the one that runs. No path below is asserted to "
        "have happened."
    ),
    (
        "Steps are in the walk's own depth-first order, and `Depth` counts edges from "
        "the root — so a step's caller is named on its own row rather than left to be "
        "inferred from indentation."
    ),
    (
        "`Stop` says why a step was not expanded. `boundary` means this workspace read "
        "no body for the callee: a third-party library, the JDK, a MyBatis mapper and a "
        "SIBLING BUILD MODULE all read alike there, because each is a body that is not "
        "here. **`Reaches` is the other half of that question** (W30) — what the call "
        "reaches rather than why the walk stopped — so a data-access call now says "
        "`persistence (database)` or `persistence (cache)` where a JDK call says "
        "`unresolved`. `unresolved` means the terminal was examined and no catalog "
        "claimed it, which on real repositories is most of them — 94-96% across the three "
        "measured. It does NOT separate a sibling build module from a third-party "
        "library: both read `unresolved` unless a catalog names the type, so the `Call` "
        "column's full descriptor is still what tells them apart. A gRPC call to a service "
        "this module serves is not stopped at the client-call library: it continues to "
        "the module's own handler, and `Reaches` reads `via` and the wire path."
    ),
    (
        "`revisited` means the callee was expanded ELSEWHERE in this same trace and its "
        "own calls are shown at that first appearance: a method is expanded once per "
        "trace, not once per route to it, so a path through one of these tables is not "
        "always followable to a terminal. `cycle` means the callee is already on the "
        "path from the root. There is no third reason a walk stops short of the "
        "evidence: the depth bound retired with W31, so a trace ends where the code "
        "does."
    ),
    (
        "`Value` is the value id the call site produced and `Returns` what the callee "
        "hands back — both LOCAL to the method on that row, so an id in a step's "
        "`Returns` is a value inside the callee and matches its own rows, never the "
        "caller's. `Response` is what the root method itself returns."
    ),
    (
        "`Detail` says whether this trace's steps and diagram are drawn below. Every "
        "trace is drawn, every trace is listed with its depth and its step count, and "
        "the sentence under the table says how many were drawn. A trace is never drawn "
        "in part: half a trace is the under-report this section exists not to be."
    ),
)


def _traces_drawn_sentence(traces: Sequence[Trace]) -> str:
    """What this section drew, in the machine's own words.

    **Never absent, and never a silence.** M07: *"every reduced output states
    that it was reduced"* — a reader who is not told how much of the section is
    drawn cannot tell a complete one from a reduced one, and the sentence is
    where they meet that boundary. This section reduces nothing, so it says the
    count it drew and the count it walked, and they are the same count.

    **The count is stated rather than implied by the blocks below it.** A
    reader — or an agent — counting diagrams to check the table is doing the
    document's work for it, and would find nothing to compare the answer
    against.
    """
    return (
        f"Every trace is rendered in full below: {len(traces)} of {len(traces)}, "
        f"{sum(len(trace.steps) for trace in traces)} steps."
    )


def trace_sections(
    traces: Sequence[Trace],
    redactor: Redactor,
    candidates: Mapping[tuple[str, int], Sequence[Mapping[str, object]]] | None = None,
) -> list[Section]:
    """`## Traces`' whole body: the preamble, one summary row per root, the
    sentence saying how much of it is drawn, then one detail block and one
    sequence diagram per root, in `roots`' own fixed order (NFR-1).

    The summary table then one block per row, in table order, is the inbound
    endpoint section's shape reused deliberately (§13.5) — correlating a block
    back to its row needs no identity shared between them, only the order.

    **Every trace is in the summary and every trace is drawn.** A `Detail`
    column says so per row, and no trace is ever dropped: the second cardinal
    sin is under-reporting, and a root that vanished from this table would be a
    walk the document denies. `render --brief` once drew a prefix of this
    section and was deleted rather than repaired (GUIDELINES §8.4's audit list),
    because taking the first N traces in table order is an arbitrary cut
    presented as a reduced document, and which traces are worth keeping is not
    a judgement this renderer can make.
    """
    if not traces:
        return [MachineParagraph(runs_of("None found."))]
    sections: list[Section] = [MachineList(tuple(runs_of(line) for line in _TRACE_PREAMBLE))]
    summary = tuple(
        (
            _root_addresses(trace.root, redactor),
            code_run(bare_descriptor(trace.root.handler)),
            text_run(str(trace.root.kind)),
            text_run(str(trace.depth)),
            text_run(str(len(trace.steps))),
            text_run(str(len(trace.terminals))),
            text_run("below"),
        )
        for trace in traces
    )
    sections.append(MachineTable(_TRACE_HEADERS, summary))
    sections.append(MachineParagraph(runs_of(_traces_drawn_sentence(traces))))
    for trace in traces:
        sections.append(_trace_detail(trace, redactor, candidates or {}))
        participants, messages = sequence_view(trace, redactor)
        sections.append(
            MachineDiagram(
                sequence_diagram(participants, messages).rstrip("\n"),
                elides=trace_elision(trace),
            )
        )
    return sections


_NO_WIRE_ADDRESS = "no wire address"


def _root_addresses(root: Root, redactor: Redactor) -> tuple[Run, ...]:
    """Every wire address that reaches `root`, as one cell — joined, because
    several addresses are several ways to the SAME walk and printing the first
    would publish a coin toss (`_returns_cell`'s rule, one table on).

    **Read off the root, never joined here.** `roots` carries the address on
    its own row (2Q close, defect 1) precisely so this file does not have to
    re-make a join against `endpoints`: `egress` reads and renders, and a join
    performed in presentation is a derivation hiding in it, which the
    "Egress is read-only" contract exists to forbid.

    A root with no address renders the absence in words rather than an em
    dash. The dash means "nothing recorded" everywhere else in this document,
    and a scheduled job's missing address is not a value that went unread.
    """
    if not root.identities:
        return text_run(_NO_WIRE_ADDRESS)
    return code_run(
        "; ".join(
            wire_address(
                identity.protocol,
                identity.method,
                identity.path,
                redactor,
                any_method=identity.method_kind == ANY_METHOD,
                pattern=identity.path_kind == PATH_KIND_PATTERN,
            )
            for identity in root.identities
        )
    )


def _trace_detail(
    trace: Trace,
    redactor: Redactor,
    candidates: Mapping[tuple[str, int], Sequence[Mapping[str, object]]],
) -> MachineDetail:
    """One root's block: its own header, the step table, which candidates of a
    narrowed call exist in each environment (where any candidate is a
    conditional bean), and what the root method returns.

    The header names the root by its HANDLER, its kind and every address that
    reaches it — the last so that a reader who knows only a URL can find the
    block, which is the whole reason `roots` carries the address. A root is
    still a METHOD: a handler serving three paths is one root, one walk and one
    block listing three addresses, never three copies of one answer.
    """
    header = DetailEntry(
        code_run(bare_descriptor(trace.root.handler))
        + text_run(f" — {trace.root.kind}, reached by ")
        + _root_addresses(trace.root, redactor),
        None,
        None,
    )
    entries = [header]
    if trace.steps:
        entries.append(DetailEntry(text_run("Steps"), None, _trace_step_table(trace, redactor)))
    else:
        # A root whose body calls nothing is an answer, not an omission —
        # `/admin/refreshToken` on `mall-admin` is pure string work — so it
        # says so rather than showing an empty table.
        entries.append(
            DetailEntry(text_run("Steps"), text_run("None — this root calls nothing."), None)
        )
    entries.extend(candidate_entries(trace, candidates))
    entries.append(
        DetailEntry(text_run("Response"), text_run(_returns_cell(trace.response, redactor)), None)
    )
    return MachineDetail(tuple(entries))


def _reaches_cell(step: Step, redactor: Redactor) -> str:
    """What one step's call REACHES (D00 §4's `terminal_kind`, F7 §8.2, W30).

    `persistence (database)` where the sub-field says which store, `persistence` alone
    where a rule named a kind and no target. A step that is not a terminal shows nothing —
    the walk expanded it, so there is nothing to reach — and one no catalog claimed shows
    `unresolved`, which says it was examined.

    Composed here rather than derived here: both values arrive on the row (D01 §3), and
    inventing the classification in the renderer would be derivation hiding in
    presentation, which the import-linter contract forbids.

    A step with `via` reads `via <protocol> <path>` (spec 2026-10-25 §3d): what that call
    reaches is the wire path to this module's own handler, not the client-call library its
    `terminal_kind` classifies. The path is the inbound path the endpoint table masks in
    `wire_address`, so it passes the redactor here too (2K design §1).
    """
    if step.via is not None:
        return f"via {redactor.redact_text(step.via)}"
    if step.terminal_kind is None:
        return NONE_RECORDED
    if step.target_kind is None:
        return step.terminal_kind
    return f"{step.terminal_kind} ({step.target_kind})"


def _trace_step_table(trace: Trace, redactor: Redactor) -> MachineTable:
    """Every step of one trace, one row each, in the walk's order — never a
    filtered or collapsed subset. A step the renderer dropped would be a call
    the document denies, which is the under-report FR-17 exists to prevent."""
    rows = tuple(
        (
            text_run(str(step.depth)),
            code_run(short_handler(bare_descriptor(step.caller))),
            _call_cell(step),
            text_run(step.invoke_kind),
            text_run(str(step.resolution)),
            text_run(NONE_RECORDED if step.result is None else str(step.result)),
            text_run(_returns_cell(step.returns, redactor)),
            text_run(NONE_RECORDED if step.stop is None else str(step.stop)),
            text_run(_reaches_cell(step, redactor)),
        )
        for step in trace.steps
    )
    return MachineTable(_TRACE_STEP_HEADERS, rows)


def _call_cell(step: Step) -> tuple[Run, ...]:
    """The `Call` column: what the compiler WROTE at that line, and — where
    dispatch resolved it into a different body — that body after an arrow.

    Both, never one. The bare `target` is the declaration a reader finds in
    the source; the `callee` is what the walk went on to expand, and an
    interface call showing only the implementation would hide that the source
    names an interface (`OmsOrderService#list → OmsOrderServiceImpl#list` is
    the shape). Where the two are the same descriptor, or where the callee is
    NULL because no body was read, the target alone IS the whole answer.

    Full descriptors, not `short_handler`'s spelling: this column is where a
    reader tells `com/macro/mall/dao/OmsOrderDao#getList` from a runtime
    library's own unboxing call, and a sibling build module's
    `com/macro/mall/common/api/CommonResult#success` from either. The package
    IS the entire distinction — nothing here classifies a terminal — so
    shortening this column would delete the only evidence a reader has. The
    `Caller` column shortens because a caller is always a method in this
    module, already named elsewhere in the document."""
    # `G-52`: a throw whose type the extractor could not read has NO target — there is
    # no method, and the thrown type lives in a try-catch table nothing reads yet. Said
    # in words rather than rendered as a symbol: `code_run(None)` would put the string
    # `None` into the document, a method nobody wrote and a name that matches nothing.
    if step.target is None:
        return text_run("throws (type unread)")
    if step.callee is None:
        return code_run(step.target)
    callee = bare_descriptor(step.callee)
    if callee == step.target:
        return code_run(step.target)
    return code_run(step.target) + text_run(" → ") + code_run(callee)


def _returns_cell(returns: Sequence[tuple[int, str]], redactor: Redactor) -> str:
    """What a method hands back, as one cell: every recorded return, joined —
    because several returns are several POSSIBLE answers and no single one,
    and printing the first would publish a coin toss.

    An empty tuple is the em dash, which here means one of three things the
    walk deliberately does not tell apart: the callee returns nothing, its body
    was not read, or the site is a `dynamic` one whose `result` is the lambda
    instance rather than anything a body returned. All three are "nothing was
    recorded", which is what `NONE_RECORDED` says everywhere else in this
    document."""
    if not returns:
        return NONE_RECORDED
    return "; ".join(_returned_value(json.loads(value), redactor) for _ordinal, value in returns)


def _returned_value(value: object, redactor: Redactor) -> str:
    """One entry of D00 §5's argument grammar as one short string.

    **Presentation of a closed grammar, not interpretation of it.** Every key
    the grammar defines is printed if the entry carries it — the kind, the
    symbol it names, the literal it is, the value id it came from, the
    elements of an array — and an entry whose kind this function has never
    heard of still prints that kind rather than vanishing. There is no branch
    here that decides an entry means something other than what it says.

    A JSON `null` (as opposed to `{"kind": "null"}`) is the VOID return, which
    is the one distinction `method_returns` keeps deliberately: a method that
    returns nothing said something, and a method whose return value could not
    be named said something else (`{"kind": "unresolved"}`).

    A string literal passes the redactor. Nothing else in this document
    renders a value rather than a name, and a hard-coded credential returned
    from a method is exactly the exposure `wire_identity` already masks in a
    path."""
    if value is None:
        return "void"
    if not isinstance(value, dict):
        # Not a shape the grammar can produce. Printed rather than dropped:
        # a fact this renderer cannot read is a gap a reader must see.
        return f"unreadable {json.dumps(value)}"
    parts = [str(value.get("kind", "unreadable"))]
    symbol = value.get("symbol")
    if symbol is not None:
        parts.append(f"`{symbol}`")
    literal = value.get("value")
    if literal is not None:
        rendered = json.dumps(literal)
        parts.append(redactor.redact_text(rendered) if isinstance(literal, str) else rendered)
    elements = value.get("elements")
    if elements is not None:
        # An empty list is a ZERO-LENGTH varargs call, which is a real call
        # rather than a failure to read one (capability 9.15) — so `[]` is
        # printed, not skipped.
        inner = ", ".join(_returned_value(element, redactor) for element in elements)
        parts.append(f"[{inner}]")
    source = value.get("source")
    if source is not None:
        parts.append(f"value {source}")
    return " ".join(parts)
