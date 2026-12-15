"""`## Traces` (2Q `G4`/`I3`, FR-6/FR-7) — the walk, rendered.

**The change that puts a trace in front of a reader**, which is what makes
every under-report in this section a wrong answer rather than a silence. The
tests below are grouped by what could be silently wrong:

- a step, or a whole trace, that the renderer drops;
- an arrow that lands on a lifeline the walk never entered, or that merges two
  types into one;
- a diagram that leaves something out and does not say so;
- a marker — `dynamic`, a stop reason, a `declared` type — that would let a
  reader read reachability as execution.

Built from hand-written `Trace` values rather than from a walked workspace, the
`test_diagrams.py` precedent: this file tests what the renderer does with a
trace, and a compiled fixture would make that answer depend on having one.
"""

import re

import pytest

from sextant.application.query.trace import Step, Trace
from sextant.application.resolve.roots import Root, RootIdentity
from sextant.domain.closed_sets import Resolution, RootKind, TraceStop
from sextant.domain.redaction import RedactionRules, Redactor
from sextant.egress.render.document_model import MachineDiagram, MachineTable, Run
from sextant.egress.render.trace_sequence import _sequence_view
from sextant.egress.render.trace_tables import _returned_value, _trace_sections

REDACTOR = Redactor.from_rules()


def _step(
    *,
    depth: int = 1,
    caller: str = "s maven c 1 a/Api#list().",
    ordinal: int = 0,
    invoke_kind: str = "virtual",
    target: str | None = "a/Service#run().",
    callee: str | None = "s maven c 1 a/Service#run().",
    result: int | None = None,
    stop: TraceStop | None = None,
    returns: tuple[tuple[int, str], ...] = (),
    resolution: Resolution = Resolution.RESOLVED,
    via: str | None = None,
) -> Step:
    return Step(
        depth=depth,
        caller=caller,
        ordinal=ordinal,
        invoke_kind=invoke_kind,
        target=target,
        callee=callee,
        result=result,
        resolution=resolution,
        stop=stop,
        returns=returns,
        via=via,
    )


def _address(method: str = "GET", path: str = "/order/list") -> RootIdentity:
    return RootIdentity(protocol="http", method=method, path=path)


def _trace(
    *steps: Step,
    response: tuple[tuple[int, str], ...] = (),
    kind: RootKind = RootKind.INBOUND_ENDPOINT,
    identities: tuple[RootIdentity, ...] = (),
) -> Trace:
    return Trace(
        root=Root(handler="s maven c 1 a/Api#list().", kind=kind, identities=identities),
        steps=steps,
        response=response,
    )


def _diagram(trace: Trace) -> MachineDiagram:
    diagrams = [s for s in _trace_sections([trace], REDACTOR) if isinstance(s, MachineDiagram)]
    assert len(diagrams) == 1, diagrams
    return diagrams[0]


def _step_table(trace: Trace) -> MachineTable:
    tables = [
        entry.table
        for section in _trace_sections([trace], REDACTOR)
        if hasattr(section, "entries")
        for entry in section.entries
        if entry.table is not None
    ]
    assert len(tables) == 1, tables
    return tables[0]


# --- nothing is dropped ---------------------------------------------------


def test_every_step_of_the_walk_becomes_a_row():
    """The second cardinal sin in one test. A renderer that filtered — the
    JDK calls, say, or the `revisited` steps that lead nowhere — would produce
    a shorter, tidier trace that is not the trace: a call the document does
    not show is a call the document denies, and nothing in the output would
    say a filter ran."""
    trace = _trace(
        _step(
            ordinal=0, target="java/lang/Integer#intValue().", callee=None, stop=TraceStop.BOUNDARY
        ),
        _step(ordinal=1),
        _step(ordinal=2, stop=TraceStop.REVISITED),
        _step(ordinal=3, stop=TraceStop.CYCLE),
        # Four stop reasons, not five: `depth_limit` retired with the bound it reported
        # (W31). An expanded step with no stop is the fourth shape and is already here.
        _step(ordinal=4),
    )
    assert len(_step_table(trace).rows) == 5
    # `sequenceDiagram`, three lifelines (Api, Integer, Service), five arrows.
    assert len(_diagram(trace).mermaid.splitlines()) == 1 + 3 + 5


def test_a_root_that_calls_nothing_still_gets_a_block_and_a_lifeline():
    """`/admin/refreshToken` on `mall-admin` is pure string work and reaches
    no terminal at all. That is an ANSWER — the roadmap names it as one of the
    two correct zeroes — so the block says so in words rather than showing an
    empty table, and the diagram draws the root's own lifeline rather than
    nothing."""
    sections = _trace_sections([_trace()], REDACTOR)
    detail = next(s for s in sections if hasattr(s, "entries"))
    assert any(
        entry.body is not None and "calls nothing" in entry.body[0][1] for entry in detail.entries
    )
    assert "participant a0 as Api" in _diagram(_trace()).mermaid


def test_a_module_with_no_roots_says_so_rather_than_dropping_the_section():
    """The `Scheduled work`/`Error handling` rule, not the `Open questions`
    one: "nothing in this module starts any work" is a finding, and a section
    that simply disappears leaves a reader unable to tell that from a Sextant
    that never walked (FR-17)."""
    sections = _trace_sections([], REDACTOR)
    assert len(sections) == 1
    assert sections[0].runs == (("text", "None found."),)


# --- a reader can find their endpoint (2Q close, defect 1) ----------------


def _summary_row(trace: Trace) -> tuple[tuple[Run, ...], ...]:
    tables = [s for s in _trace_sections([trace], REDACTOR) if isinstance(s, MachineTable)]
    assert len(tables) == 1, tables
    assert len(tables[0].rows) == 1
    return tables[0].rows[0]


def _header_text(trace: Trace) -> str:
    detail = next(s for s in _trace_sections([trace], REDACTOR) if hasattr(s, "entries"))
    return "".join(content for _kind, content in detail.entries[0].title)


@pytest.mark.pins("render_trace.a-trace-is-named-by-the-address-that-reaches-it")
def test_a_trace_carries_the_address_a_reader_searches_for():
    """**The defect this pins shipped, and an hour later was the reason 2Q was
    not usable.** A trace named by its handler descriptor and its kind alone
    puts `GET /order/list` nowhere in the section: to find the trace for an
    endpoint you had to already know the handler descriptor, which is the one
    thing a reader looking up a URL does not have.

    Both places a reader lands are asserted — the summary row they scan and
    the block header they land on — because either alone leaves half the
    section unsearchable."""
    trace = _trace(_step(), identities=(_address(),))
    assert (("code", "GET /order/list"),) in _summary_row(trace)
    assert "GET /order/list" in _header_text(trace)


def test_a_root_no_address_reaches_says_so_in_words_not_with_a_dash():
    """A scheduled job is started by a clock: it HAS no wire address, which is
    an absence rather than a value that went unread. The em dash means
    "nothing recorded" everywhere else in this document, so using it here
    would report a gap that does not exist — and inventing a label for the
    clock would be the fabrication `roots` refuses to make upstream."""
    trace = _trace(_step(), kind=RootKind.SCHEDULED)
    assert (("text", "no wire address"),) in _summary_row(trace)
    assert "—" not in _header_text(trace).replace(" — scheduled", "")


def test_a_handler_serving_several_addresses_is_one_trace_naming_all_of_them():
    """One root, one walk, one block — and every address that reaches it, in
    the roots table's own order. Printing the first would publish a coin toss;
    printing three blocks would publish one answer three times."""
    trace = _trace(_step(), identities=(_address(), _address(method="POST", path="/order/add")))
    assert (("code", "GET /order/list; POST /order/add"),) in _summary_row(trace)
    assert (
        len([s for s in _trace_sections([trace], REDACTOR) if isinstance(s, MachineDiagram)]) == 1
    )


@pytest.mark.pins("render_trace.an-ANY-METHOD-root-says-any")
def test_a_root_serving_every_verb_is_named_any_never_an_unread_verb():
    """Vert.x spec §3a, final review C1: a root reached by a row with `method_kind = any`
    carries the marker, and its heading says `any /x` as the endpoint table does. Without it
    the NULL method prints `(unresolved)`, a verb reported unread that serves every verb."""
    trace = _trace(_step(), identities=(RootIdentity("http", None, "/x", method_kind="any"),))
    assert (("code", "any /x"),) in _summary_row(trace)
    assert "(unresolved)" not in _header_text(trace)


@pytest.mark.pins("render_trace.a-PATTERN-root-is-marked-a-pattern")
def test_a_root_reached_by_a_pattern_path_is_marked_a_pattern():
    """`path_kind = pattern` on the root (Vert.x spec §3a): the regex is not an address, and
    the heading says so as the endpoint table does."""
    trace = _trace(
        _step(), identities=(RootIdentity("http", "GET", "\\/f\\/.+", path_kind="pattern"),)
    )
    assert (("code", "GET \\/f\\/.+ (pattern)"),) in _summary_row(trace)


def test_a_roots_path_passes_the_redactor_exactly_as_an_endpoints_does():
    """`path` is one of the two columns that can carry a whole address, so a
    credential in one is an exposure at the render exit (2K design §1). The
    trace section reaches the same `_wire_address` the endpoint table does, so
    it inherits that masking rather than re-implementing it — and this is the
    test that fails if it ever stops doing so."""
    redactor = Redactor.from_rules(RedactionRules(value_patterns=("s3cret",)))
    trace = _trace(_step(), identities=(RootIdentity("http", "GET", "/x?token=s3cret"),))
    tables = [s for s in _trace_sections([trace], redactor) if isinstance(s, MachineTable)]
    assert "s3cret" not in "".join(content for _kind, content in tables[0].rows[0][0])


# --- the document at scale (GUIDELINES §8.4) ------------------------------


def _many(count: int, steps_each: int = 10) -> list[Trace]:
    """`count` traces of `steps_each` steps, each rooted at its own address —
    the shape `mall-admin` has 160 of, in miniature."""
    return [
        Trace(
            root=Root(
                handler=f"s maven c 1 a/Api{index}#list().",
                kind=RootKind.INBOUND_ENDPOINT,
                identities=(_address(path=f"/order/{index}"),),
            ),
            steps=tuple(_step(ordinal=ordinal) for ordinal in range(steps_each)),
        )
        for index in range(count)
    ]


def _paragraphs(sections: list[object]) -> list[str]:
    return [
        "".join(content for _kind, content in section.runs)
        for section in sections
        if type(section).__name__ == "MachineParagraph"
    ]


def test_every_trace_carries_a_diagram_however_many_there_are():
    """**Completeness is the deliverable** (GUIDELINES §8.4, ruled 2026-09-06:
    *"we should be focused on telling the truth, not the amount of
    information"*). This section shipped for one commit with a step budget as
    its DEFAULT, so a module with 160 roots documented 37 of them. The budget
    survived one more day as `render --brief` and was deleted with it —
    *"deleting that --brief if it only cuts the first N. that's same as
    lying"* — because a prefix of the summary table in table order is an
    arbitrary cut, not a summary.

    Sixty traces of ten steps, deliberately: 600 steps is past the 500 the old
    bound spent, so a renderer that started counting again drops ten traces and
    ten diagrams here.
    """
    sections = _trace_sections(_many(60), REDACTOR)
    assert len([s for s in sections if isinstance(s, MachineDiagram)]) == 60
    assert "Every trace is rendered in full" in " ".join(_paragraphs(sections))


# --- the arrow lands where the walk went ----------------------------------


@pytest.mark.pins("render_trace.an-arrow-ends-at-the-body-that-was-expanded")
def test_an_arrow_ends_at_the_expanded_body_not_at_the_declared_interface():
    """The defect this pins was in the first rendering of `/order/list`: the
    arrow for `orderService.list(...)` landed on `OmsOrderService`, and then
    `OmsOrderServiceImpl` sent four messages nobody had ever sent IT — a
    lifeline appearing from nowhere, in a diagram a reader cannot follow.

    An arrow ends at the body the walk expanded, because that is the lifeline
    whose own calls come next. Nothing is lost by it: the declared type is
    named on the message, and the step table carries both descriptors."""
    trace = _trace(
        _step(
            invoke_kind="interface",
            target="a/OrderService#list().",
            callee="s maven c 1 a/OrderServiceImpl#list().",
        ),
        _step(
            depth=2,
            caller="s maven c 1 a/OrderServiceImpl#list().",
            target="a/OrderMapper#selectAll().",
            callee=None,
            stop=TraceStop.BOUNDARY,
        ),
    )
    mermaid = _diagram(trace).mermaid

    assert "participant a1 as OrderServiceImpl" in mermaid
    assert "OrderService\n" not in mermaid  # the interface is no lifeline
    assert "a0->>a1: list (declared OrderService)" in mermaid
    # …and the impl's own call leaves the lifeline the first arrow arrived at,
    # which is the whole property a dangling lifeline breaks.
    assert "a1->>a2: selectAll [boundary]" in mermaid


def test_the_step_table_keeps_both_descriptors_where_dispatch_resolved_one():
    """The mirror of the test above: what the diagram compresses into
    `(declared X)`, the table spells out in full. A reader looking for
    `orderService.list(...)` in the source finds the interface here, and the
    body the walk expanded beside it."""
    trace = _trace(
        _step(
            invoke_kind="interface",
            target="a/OrderService#list().",
            callee="s maven c 1 a/OrderServiceImpl#list().",
        )
    )
    call = _step_table(trace).rows[0][2]
    assert call == (
        ("code", "a/OrderService#list()."),
        ("text", " → "),
        ("code", "a/OrderServiceImpl#list()."),
    )


def test_an_ordinary_call_names_one_descriptor_not_the_same_one_twice():
    """The near-miss for the pair above. Where dispatch resolved to the very
    method the compiler named — every static, special and same-class virtual
    call, which is most of them — there is no second answer to give, and
    `X#m → X#m` would be noise a reader has to learn to ignore."""
    call = _step_table(_trace(_step())).rows[0][2]
    assert call == (("code", "a/Service#run()."),)


def test_a_boundary_step_names_the_target_the_compiler_wrote():
    """A terminal's whole identity is its descriptor, and the `Reaches` column beside it
    does not replace that. W30 gave `terminal_kind` a producer — `com/macro/mall/dao/
    OmsOrderDao` now reads `persistence (database)`, through `@MapperScan`'s package list —
    but only where a catalog claims the type: `java/lang/Integer` reads `unresolved`, and
    so does every sibling-module and third-party call no rule names. The package is what
    lets a reader tell THOSE apart, which is why this column is never shortened."""
    trace = _trace(
        _step(target="java/lang/Integer#intValue().", callee=None, stop=TraceStop.BOUNDARY)
    )
    assert _step_table(trace).rows[0][2] == (("code", "java/lang/Integer#intValue()."),)


# --- two types are never one lifeline -------------------------------------


@pytest.mark.pins("render_trace.two-types-one-simple-name-are-two-lifelines")
def test_two_types_sharing_a_simple_name_are_two_distinguishable_lifelines():
    """`_disambiguated_shape_names`' rule, applied per diagram. Two lifelines
    both labelled `Order` do not merely read badly — a reader takes them for
    one type, and the diagram then asserts a call between things that never
    touched."""
    trace = _trace(
        _step(target="a/one/Order#save().", callee=None, stop=TraceStop.BOUNDARY),
        _step(ordinal=1, target="a/two/Order#save().", callee=None, stop=TraceStop.BOUNDARY),
    )
    mermaid = _diagram(trace).mermaid

    assert "participant a1 as a/one/Order" in mermaid
    assert "participant a2 as a/two/Order" in mermaid
    assert " as Order\n" not in mermaid


def test_a_simple_name_nothing_collides_with_stays_short():
    """The near-miss beside it: the fallback fires on a COLLISION and on
    nothing else. A diagram that spelled every lifeline as a full package path
    would be unreadable, and a rule that could never decline would look
    identical to one that always fires."""
    trace = _trace(_step(target="a/one/Order#save().", callee=None, stop=TraceStop.BOUNDARY))
    assert "participant a1 as Order" in _diagram(trace).mermaid


def test_one_type_reached_twice_is_one_lifeline():
    """A participant is keyed by its owning TYPE, so the same class called
    three times is one lifeline with three arrows — not three lifelines a
    reader would read as three collaborators."""
    trace = _trace(
        _step(ordinal=0, target="a/Service#run().", callee=None, stop=TraceStop.BOUNDARY),
        _step(ordinal=1, target="a/Service#stop().", callee=None, stop=TraceStop.BOUNDARY),
    )
    assert _diagram(trace).mermaid.count("participant ") == 2


# --- the diagram says what it leaves out ----------------------------------


@pytest.mark.pins("render_trace.every-sequence-diagram-states-its-elision")
def test_every_sequence_diagram_states_its_elision():
    """`DiagramClaim.elides`' own rule, applied to the machine half: *a
    simplified diagram that does not say it is simplified is a diagram that
    lies about the system's size*. A trace diagram is simplified by
    construction — it draws no lifeline for a body the walk never entered —
    so the statement is not optional on any of them."""
    trace = _trace(_step(callee=None, stop=TraceStop.BOUNDARY))
    elides = _diagram(trace).elides
    assert elides is not None
    assert "Reachability, not execution" in elides


def test_the_elision_counts_each_kind_of_stop_the_walk_recorded():
    """The counts are the honest part. "This diagram is complete" and "this
    diagram is complete as far as we looked" are the same picture, and only a
    number separates them."""
    trace = _trace(
        _step(ordinal=0, callee=None, stop=TraceStop.BOUNDARY),
        _step(ordinal=1, callee=None, stop=TraceStop.BOUNDARY),
        _step(ordinal=2, stop=TraceStop.REVISITED),
        _step(ordinal=3, stop=TraceStop.CYCLE),
        _step(ordinal=4),
    )
    elides = _diagram(trace).elides or ""

    assert "which the walk did not enter: 2." in elides
    assert "not repeated here: 1." in elides
    assert "stated and not followed: 1." in elides
    # There is no fourth clause since W31: `depth_limit` was the one that counted arrows
    # a LIMIT removed rather than the code, and the bound it reported is gone.
    assert "absent from this diagram" not in elides


def test_a_stop_the_walk_did_not_record_is_not_mentioned_at_all():
    """The near-miss for the counts: a clause per stop kind whether or not it
    happened would put `0 recursive arrows` on every diagram in the estate,
    and a reader learns to skip a sentence that is always there. Absence of a
    clause means absence of the thing."""
    elides = _diagram(_trace(_step(callee=None, stop=TraceStop.BOUNDARY))).elides or ""

    assert "which the walk did not enter: 1." in elides
    assert "recursion" not in elides
    assert "depth bound" not in elides


# --- markers a reader would be misled without -----------------------------


@pytest.mark.pins("render_trace.a-dynamic-step-says-the-body-is-created-not-called")
def test_a_dynamic_step_says_the_body_is_created_not_called_there():
    """An `invokedynamic` site names the body it CREATES; the lambda runs
    later, elsewhere, if at all. An arrow reading like an ordinary call there
    is the one place this diagram could assert something the graph does not
    say — a `list.forEach(x -> mapper.insert(x))` drawn as an insert that
    happens at that line."""
    trace = _trace(
        _step(
            invoke_kind="dynamic",
            target="a/Api#lambda$list$0().",
            callee="s maven c 1 a/Api#lambda$list$0().",
        )
    )
    assert "a0->>a0: lambda$list$0 (dynamic)" in _diagram(trace).mermaid


@pytest.mark.pins(
    "render_trace.a-HOP-arrow-names-the-wire-path",
    "render_trace.a-HOP-step-reaches-its-wire-path",
)
def test_a_hop_arrow_names_the_wire_path():
    """Spec 2026-10-25 §3d: a stub's call into `ClientCalls` that lands on this module's own
    handler. The arrow ends at the handler, `(declared ClientCalls)` says what the code
    called, and the wire path says how it got there — the diagram and the step table say
    the same thing, one as a label and one in `Reaches`."""
    trace = _trace(
        _step(
            invoke_kind="static",
            target="io/grpc/stub/ClientCalls#blockingUnaryCall().",
            callee="s maven c 1 a/HelloWorldService#sayHello().",
            via="grpc helloworld.Greeter/SayHello",
        )
    )
    assert (
        "a0->>a1: blockingUnaryCall (declared ClientCalls) via grpc helloworld.Greeter/SayHello"
        in _diagram(trace).mermaid
    )
    assert _step_table(trace).rows[0][-1] == (("text", "via grpc helloworld.Greeter/SayHello"),)


@pytest.mark.pins(
    "render_trace.a-HOP-arrow-passes-the-redactor",
    "render_trace.a-HOP-reaches-cell-passes-the-redactor",
)
def test_a_hops_path_passes_the_redactor_exactly_as_an_endpoints_does():
    """The hop's path is the inbound path the endpoint table masks, so a credential in it
    is the same exposure at the render exit (2K design §1). The arrow label and the
    `Reaches` cell both mask it, and the protocol, which no pattern here names, stays."""
    redactor = Redactor.from_rules(RedactionRules(value_patterns=("s3cret",)))
    trace = _trace(
        _step(
            invoke_kind="static",
            target="io/grpc/stub/ClientCalls#blockingUnaryCall().",
            callee="s maven c 1 a/HelloWorldService#sayHello().",
            via="grpc s3cret.Greeter/SayHello",
        )
    )
    sections = _trace_sections([trace], redactor)
    [diagram] = [s for s in sections if isinstance(s, MachineDiagram)]
    [table] = [e.table for s in sections if hasattr(s, "entries") for e in s.entries if e.table]
    reaches = "".join(content for _kind, content in table.rows[0][-1])
    assert "s3cret" not in diagram.mermaid, diagram.mermaid
    assert "s3cret" not in reaches, reaches
    assert reaches.startswith("via grpc "), reaches


def test_an_ordinary_call_carries_no_dynamic_marker():
    """The near-miss: the marker means something only if most arrows do not
    carry it."""
    assert "(dynamic)" not in _diagram(_trace(_step())).mermaid


def test_a_throw_step_is_an_arrow_labelled_throw_into_the_thrown_type():
    """`G-52`. A throw step's target is the thrown TYPE and names no method, so the
    method-name rule every other arrow uses yields an empty label: measured on the
    fixture, `a2->>a7:  [boundary]` into `UninitializedMessageException`. The verb is
    `throw`, the lifeline is the type, and the stop marker still follows."""
    trace = _trace(
        _step(
            invoke_kind="throw",
            target="java/lang/IllegalStateException#",
            callee=None,
            stop=TraceStop.BOUNDARY,
        )
    )
    mermaid = _diagram(trace).mermaid
    assert "participant a1 as IllegalStateException" in mermaid
    assert "a0->>a1: throw [boundary]" in mermaid


def test_a_throw_whose_type_was_unread_is_a_self_arrow_said_in_words():
    """`G-52`. A rethrow's step has no target: the type lives in the try-catch table the
    extractor does not read. A lifeline is a type that holds state and receives calls,
    and a type nobody named is not one — so the arrow lands on the method that exits,
    the `(dynamic)` self-arrow's precedent, and says so in words. Before this the step
    reached the renderer as the string `None`: a participant named `None`, a call cell
    reading `` `None` ``."""
    trace = _trace(_step(invoke_kind="throw", target=None, callee=None, stop=TraceStop.BOUNDARY))
    mermaid = _diagram(trace).mermaid
    assert "None" not in mermaid
    assert "a0->>a0: throw (type unread) [boundary]" in mermaid
    table = _step_table(trace)
    assert "throws (type unread)" in str(table), table
    assert "None" not in str(table), table


@pytest.mark.pins("render_trace.an-arrow-says-where-the-walk-stopped")
def test_each_stop_is_marked_on_the_arrow_that_hit_it():
    """Where a trace ENDS is the single most important fact in its diagram,
    and an unmarked arrow into a lifeline nobody entered looks exactly like an
    arrow into one that was fully explored."""
    for stop in TraceStop:
        trace = _trace(
            _step(callee=None if stop is TraceStop.BOUNDARY else "s maven c 1 a/S#r().", stop=stop)
        )
        assert f"[{stop}]" in _diagram(trace).mermaid


def test_an_expanded_step_carries_no_stop_marker():
    """The near-miss beside it. A step with no stop was expanded and its own
    calls follow — marking it would say the trace ended where it continued."""
    mermaid = _diagram(_trace(_step())).mermaid
    assert "[" not in mermaid.split("\n")[-1]


def test_a_revisited_step_is_a_row_and_never_a_copied_subtree():
    """The modelling choice the walk's own report flagged for a renderer to
    settle. A method is expanded once per trace, so the second route to it has
    no subtree of its own here — and the two wrong answers are copying the
    subtree (exponential on an ordinary diamond, D01's stated reason for not
    storing traces) and dropping the call (a call the document denies). The
    row stays, and its `Stop` says where the subtree is."""
    trace = _trace(_step(ordinal=0), _step(ordinal=1, stop=TraceStop.REVISITED))
    rows = _step_table(trace).rows

    assert len(rows) == 2
    assert rows[0][7] == (("text", "—"),)
    assert rows[1][7] == (("text", "revisited"),)


def test_the_reachability_statement_is_in_the_prose_and_in_every_diagram():
    """Said twice on purpose. A reader who skims the preamble still meets it
    under the diagram, which is the artifact most likely to be screenshotted
    out of the document and read on its own — and a sequence diagram is
    exactly the shape that LOOKS like an execution."""
    sections = _trace_sections([_trace(_step())], REDACTOR)
    preamble = " ".join(run[1] for item in sections[0].items for run in item)

    assert "REACHABILITY, never execution" in preamble
    assert "Reachability, not execution" in (_diagram(_trace(_step())).elides or "")


# --- values are printed, never interpreted --------------------------------


def test_a_void_return_and_an_unnameable_one_are_different_answers():
    """`method_returns` keeps the distinction deliberately (D00 §5): a JSON
    `null` value is a method that returns NOTHING, while `{"kind":
    "unresolved"}` is a method whose answer this pass could not name. Reading
    them as one would report every void method as an analysis failure, or
    every analysis failure as a void."""
    assert _returned_value(None, REDACTOR) == "void"
    assert _returned_value({"kind": "unresolved", "source": 13}, REDACTOR) == "unresolved value 13"


def test_two_returns_are_printed_as_two_possible_answers():
    """A method with two `return` statements has two, and neither is the one
    that runs. Printing the first would publish a coin toss as the response —
    `/admin/refreshToken` returns `CommonResult#failed` OR `#success`, and a
    document naming one of them is wrong half the time."""
    trace = _trace(
        response=(
            (0, '{"kind":"unresolved","source":21}'),
            (1, '{"kind":"unresolved","source":47}'),
        )
    )
    detail = next(s for s in _trace_sections([trace], REDACTOR) if hasattr(s, "entries"))
    response = next(e for e in detail.entries if e.title == (("text", "Response"),))
    assert response.body == (("text", "unresolved value 21; unresolved value 47"),)


def test_an_array_argument_prints_its_elements_including_an_empty_one():
    """Capability 9.15's own rule: an EMPTY `elements` list is a zero-length
    varargs call, which is a real call rather than a failure to read one, so
    `[]` is printed rather than skipped."""
    assert _returned_value({"kind": "array", "elements": []}, REDACTOR) == "array []"
    assert (
        _returned_value({"kind": "array", "elements": [{"kind": "int", "value": 1}]}, REDACTOR)
        == "array [int 1]"
    )


def test_a_kind_this_renderer_has_never_heard_of_still_prints():
    """The grammar is closed today and this renderer does not enforce it. A
    kind added to `CallArgument` and not to this file must show up as itself,
    because the alternative is a return value that silently disappears from
    every document until somebody notices."""
    assert _returned_value({"kind": "quantum", "source": 4}, REDACTOR) == "quantum value 4"
    assert _returned_value(["not", "a", "shape"], REDACTOR).startswith("unreadable ")


def test_a_returned_string_literal_passes_the_redactor():
    """The one place this section renders a VALUE rather than a name. A
    hard-coded credential returned from a method is the same exposure
    `_wire_identity` already masks in a path, and redaction is default-on at
    this exit (2K design §1)."""
    redactor = Redactor.from_rules(RedactionRules(value_patterns=["sk-[a-z0-9]+"]))
    rendered = _returned_value({"kind": "string", "value": "sk-abc123"}, redactor)
    assert "sk-abc123" not in rendered


# --- ordering is the walk's, not this renderer's --------------------------


def test_participants_and_messages_follow_the_walk_and_nothing_re_sorts_them():
    """NFR-1 binds diagram node ordering as well as content. The walk's own
    depth-first order over `call_edges` IS the source order of the statements,
    so a renderer that sorted participants alphabetically would produce a
    diagram that reads in an order the code does not have — and, worse, a
    different one whenever a class is renamed."""
    trace = _trace(
        _step(ordinal=0, target="a/Zeta#one().", callee=None, stop=TraceStop.BOUNDARY),
        _step(ordinal=1, target="a/Alpha#two().", callee=None, stop=TraceStop.BOUNDARY),
    )
    participants, messages = _sequence_view(trace, REDACTOR)

    assert [p.label for p in participants] == ["Api", "Zeta", "Alpha"]
    assert [m.label for m in messages] == ["one [boundary]", "two [boundary]"]


def test_two_renders_of_one_trace_are_byte_identical():
    """NFR-1 stated as the property rather than as an ordering. Nothing here
    reads a clock, iterates an unordered set, or depends on a dict built from
    one."""
    trace = _trace(
        _step(ordinal=0, target="a/one/Order#save().", callee=None, stop=TraceStop.BOUNDARY),
        _step(ordinal=1, target="a/two/Order#save().", callee=None, stop=TraceStop.BOUNDARY),
        _step(ordinal=2, stop=TraceStop.REVISITED),
    )
    assert _diagram(trace).mermaid == _diagram(trace).mermaid
    assert _diagram(trace).elides == _diagram(trace).elides


# ---------------------------------------------------------------------------
# A `narrowed` call site: several bodies, none picked (F7 §8.3, W32).
#
# **Not a constructed-only shape.** W32's plan row said `narrowed` "has never fired on
# real code (four corpora, zero occurrences)"; measured, it fires 68 times across 34 call
# sites on `spring-petclinic-rest` — every repository interface narrows to a JDBC
# implementation AND a JPA one — and twice in this repo's own fixture. It was live in the
# rendered document: `ClinicServiceImpl#saveOwner` drew `save` to the JDBC repository and,
# eight arrows later, `save` to the JPA one, which reads as two saves in sequence when
# exactly one repository is active in any running application.
# ---------------------------------------------------------------------------


def _narrowed_trace() -> Trace:
    """One site narrowing to two bodies, each with a call of its own — the shape the walk
    produces, where a candidate is immediately followed by everything it leads to and then
    by the next candidate."""
    return _trace(
        _step(
            target="a/Repo#save().",
            callee="s maven c 1 a/JdbcRepo#save().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            depth=2,
            caller="s maven c 1 a/JdbcRepo#save().",
            target="a/Jdbc#update().",
            callee=None,
            stop=TraceStop.BOUNDARY,
        ),
        _step(
            target="a/Repo#save().",
            callee="s maven c 1 a/JpaRepo#save().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            depth=2,
            caller="s maven c 1 a/JpaRepo#save().",
            target="a/Em#persist().",
            callee=None,
            stop=TraceStop.BOUNDARY,
        ),
    )


def test_a_narrowed_call_site_draws_its_candidates_as_alternatives():
    """`alt`/`else`, which is the only notation mermaid has for "one of these, not all of
    these" — and the graph means exactly that.

    Each branch carries the candidate's own arrow AND everything below it, because the
    walk is depth-first and a candidate's subtree is contiguous behind it. Drawn flat, the
    subtree of the first candidate sat between the two arrows, so a reader could not even
    see that they were alternatives.
    """
    text = _diagram(_narrowed_trace()).mermaid

    assert "alt JdbcRepo" in text
    assert "else JpaRepo" in text
    # Counting `end` LINES, not the substring: a participant called `Backend` or
    # `AttendeeRepo` would make a substring count wrong the day one appears.
    assert [line.strip() for line in text.splitlines()].count("end") == 1
    # The JDBC call sits INSIDE the first branch and the JPA one inside the second —
    # nothing is reordered and nothing is dropped.
    before, after = text.split("else JpaRepo")
    assert "update" in before and "persist" not in before
    assert "persist" in after and "update" not in after


def test_the_caption_says_exactly_one_branch_runs():
    """The sentence used to read "nothing is filtered", which is true and useless here: a
    reader who takes the arrows for a sequence is not helped by being told none was
    dropped. It names the number of CHOICES instead — per site, not per candidate, because
    two candidates on one site is one choice."""
    elision = _diagram(_narrowed_trace()).elides

    assert "none is dropped" in elision
    assert "1 call site here dispatches to SEVERAL bodies with none picked" in elision
    assert "exactly one branch of each runs, never all of them" in elision


def test_an_ordinary_trace_says_nothing_about_alternatives():
    """The near-miss. A trace with no narrowed site gets no `alt` block and no clause
    about one — a caption that warned about choices on every diagram would teach a reader
    to stop reading it."""
    diagram = _diagram(_trace(_step()))

    assert "alt " not in diagram.mermaid
    assert "exactly one branch" not in diagram.elides
    assert "All 1 step of this trace is drawn, and none is dropped." in diagram.elides


def test_a_single_narrowed_candidate_is_not_drawn_as_a_choice():
    """A one-branch `alt` would tell a reader there is a choice where there is none, so
    the block needs two candidates on one site and not merely the `narrowed` word.

    **This input cannot come out of the producer**, and an earlier version of this
    docstring claimed it could — "dispatch found one body and could not commit to it".
    `resolve/call_edges.py` writes `NARROWED if len(callees) > 1 else RESOLVED`, so
    `narrowed` IS "two or more candidates" by definition, and zero lone rows exist on any
    of the four measured workspaces. What this pins is that the grouping does not lean on
    an invariant enforced in a different module: it decides from what it was handed.
    """
    diagram = _diagram(
        _trace(
            _step(
                target="a/Repo#save().",
                callee="s maven c 1 a/JdbcRepo#save().",
                resolution=Resolution.NARROWED,
            )
        )
    )

    assert "alt " not in diagram.mermaid
    assert "dispatch" not in diagram.elides


def _nested_trace() -> Trace:
    """A narrowed site INSIDE a narrowed candidate — 4 of the 62 `alt` blocks
    `spring-petclinic-rest` renders are this, so it is a live shape, not a construction."""
    return _trace(
        _step(
            target="a/Repo#save().",
            callee="s maven c 1 a/JdbcRepo#save().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            depth=2,
            caller="s maven c 1 a/JdbcRepo#save().",
            ordinal=0,
            target="a/Cache#put().",
            callee="s maven c 1 a/RedisCache#put().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            depth=2,
            caller="s maven c 1 a/JdbcRepo#save().",
            ordinal=0,
            target="a/Cache#put().",
            callee="s maven c 1 a/LocalCache#put().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            target="a/Repo#save().",
            callee="s maven c 1 a/JpaRepo#save().",
            resolution=Resolution.NARROWED,
        ),
    )


def test_a_narrowed_site_inside_a_candidate_is_grouped_too():
    """The recursion in `_grouped`, which nothing pinned. Without it a nested choice draws
    flat again — the exact defect this feature exists to fix, one level down — and four of
    the 62 `alt` blocks `spring-petclinic-rest` renders are nested."""
    text = _diagram(_nested_trace()).mermaid

    assert text.count("alt ") == 2, "the outer site AND the inner one"
    assert "alt RedisCache" in text and "else LocalCache" in text
    # The inner block is INSIDE the first branch, so it is indented deeper than the outer.
    inner = next(line for line in text.splitlines() if "alt RedisCache" in line)
    outer = next(line for line in text.splitlines() if "alt JdbcRepo" in line)
    assert len(inner) - len(inner.lstrip()) > len(outer) - len(outer.lstrip())


def test_a_nested_branch_label_is_a_name_not_a_participant_id():
    """The recursion in `_named`. Branch labels are participant IDS until that pass
    resolves them, so a non-recursive version renders `alt a3` / `else a25` — generated
    ids in the reader's face, which is what petclinic really produced under the mutation.
    """
    text = _diagram(_nested_trace()).mermaid

    for line in text.splitlines():
        if line.strip().startswith(("alt ", "else ")):
            label = line.strip().split(" ", 1)[1]
            assert not re.fullmatch(r"a\d+", label), f"branch label is a raw id: {label}"


def test_two_narrowed_sites_in_one_caller_are_two_blocks():
    """Sites are keyed on `(caller, ordinal)`, and dropping the ordinal from that key
    merges independent choices into one.

    `ClinicServiceImpl#findOwners` really has two narrowed sites at ordinals 0 and 1;
    merged, they would draw one four-branch `alt` claiming one-of-four where the truth is
    two separate one-of-two decisions — and the caption, which counts sites, would then
    contradict the single block beside it.
    """
    trace = _trace(
        _step(
            ordinal=0,
            target="a/Repo#find().",
            callee="s maven c 1 a/JdbcRepo#find().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            ordinal=0,
            target="a/Repo#find().",
            callee="s maven c 1 a/JpaRepo#find().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            ordinal=1,
            target="a/Vet#list().",
            callee="s maven c 1 a/JdbcVet#list().",
            resolution=Resolution.NARROWED,
        ),
        _step(
            ordinal=1,
            target="a/Vet#list().",
            callee="s maven c 1 a/JpaVet#list().",
            resolution=Resolution.NARROWED,
        ),
    )
    diagram = _diagram(trace)

    assert diagram.mermaid.count("alt ") == 2, "two sites are two blocks, not one of four"
    assert "2 call sites here dispatch to SEVERAL bodies" in diagram.elides
