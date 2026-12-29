"""Reads the `url` capture as the addresses it may be."""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.value_index import (
    ABSENT,
    EXPRESSION,
    LITERAL,
    STRING,
    SYMBOL,
    Answer,
)
from sextant.application.resolve.engines.fluent.class_views import is_below
from sextant.application.resolve.engines.fluent.context import DeriveContext
from sextant.application.resolve.shapes.arguments import (
    CAPTURED_AT,
    address_read,
    carries_expression,
    string_value,
    walked_channels,
    walked_with,
)
from sextant.application.resolve.shapes.call_urls import holes
from sextant.application.resolve.shapes.chain_capture_rules import class_field
from sextant.application.resolve.shapes.chain_words import CLASS_PATH, UNRESOLVED_ARGUMENT
from sextant.application.resolve.shapes.class_paths import class_path
from sextant.application.resolve.values import (
    CLASS_BODY,
    NO_WRITER,
    PRODUCER_CALL,
    producer_paths,
    resolve_positions_on_paths,
)
from sextant.domain.closed_sets import Resolution
from sextant.domain.symbols import field_type, names_a_type

# D00 §5's kind for an address the code ASSEMBLES. Spelled here because `url_arguments_of`
# treats it as the catalog's own declared position rather than as a hop - see there.
_CONCAT = "concat"
# D00 §5's kind for a value the method was HANDED: by a caller, or by the site that created
# the lambda whose captured value it is. Read in `url_arguments_of` by the same no-identity walk.
_PARAMETER = "parameter"
# D00 §5's kind for a value with several producers; one whose candidates carry the Python tests
# they are chosen under (`candidates[].guards`) is read by the same walk, per candidate.
_MERGE = "merge"


def _one_assembled(
    assembled: "Sequence[tuple[str | None, str | None, str]]",
) -> dict[str, Any] | None:
    """The one address the assembled answers agree on, as an argument `url_of` reads — or
    None where there is none or several."""
    whole = {
        literal for _, literal, resolution in assembled if resolution == "resolved" and literal
    }
    # An inexact LITERAL is a whole text too: a different one from the exact text is a second
    # address (the SAME text stays resolved: the exact path proves it).
    inexact_texts = {
        literal
        for _, literal, resolution in assembled
        if resolution == "partial" and literal and not holes(literal)
    }
    if len(whole) == 1 and not inexact_texts - whole:
        return {"kind": "string", "value": whole.pop()}
    # A partly-known address, published as the EXPRESSION kind `url_of` reads: the
    # text is the template with its holes, and `url_of` decides peer and path from
    # it exactly as it does for `single_call`. Only where there is one — several
    # answers are several rows, which this engine's one-argument return cannot carry
    # (`OI-134`'s shape), so it leaves the capture as it was rather than choosing.
    partly = {
        literal
        for _, literal, resolution in assembled
        if resolution in ("partial", _INEXACT_TEMPLATE) and literal
    }
    if not whole and len(partly) == 1:
        text = partly.pop()
        # The SAME template read exactly on another path stays exact: that path proves it.
        read_exactly = any(
            literal == text and resolution == "partial" for _, literal, resolution in assembled
        )
        return _partly_read(text, inexact=not read_exactly)
    return None


# `_assembled_text`'s word for a TEMPLATE the walk read inexactly (rule 9, OI-498). Never
# published: the reader's tuple gives every template `partial`, which cannot say "and this
# one was read on routes not told apart", so this arm tells it apart the way it tells
# `NARROWED` apart, and `_partly_read` writes it onto the argument as the `inexact` flag
# `url_of` reads.
_INEXACT_TEMPLATE = "inexact-template"


def _partly_read(text: str, inexact: bool = False) -> dict[str, Any]:
    """A `partial` text as the argument `url_of` reads: a template with holes is an expression
    (`inexact` where the walk read it so, and no exact path read the same text); a text with
    none is a whole text read inexactly, which `url_of` reads off the flag."""
    if holes(text):
        return {"kind": EXPRESSION, "value": text, **({"inexact": True} if inexact else {})}
    return {"kind": "string", "value": text, "inexact": True}


def _assembled_text(answer: "Answer | None") -> tuple[str | None, str | None, str]:
    """One walk answer for an assembled ADDRESS, as `(None, text, resolution)` where the text
    is the template VERBATIM.

    **Not `url_of_answer`, and the difference is one of layer rather than of rule.** That
    function answers a finished ROW — peer and path, split, with an unread host already
    written `<host>` — and this arm has to hand `url_of` an ARGUMENT, which it then splits
    once. Passing the finished row back in split it twice: `<host>/owners` carries no hole,
    so the second pass read it as not-an-address and published nothing. Measured, and the
    reason this reader exists rather than reusing that one.

    The classification is `url_of`'s own, with no address knowledge of its own: a whole
    string literal is `resolved`, and so is a text whose open parts are all keys the deployment
    sets (`${svc.url}/orders`: no part went unread); a template with a hole is `partial`,
    everything else is `unresolved`.
    """
    if answer is None:
        return None, None, str(Resolution.UNRESOLVED)
    # A NARROWED answer is one branch of several (ruling 7) and is never the one address
    # this arm hands on — whole or partly read, so it is told apart from both here.
    if answer.narrowed and (
        answer.kind == EXPRESSION or (answer.kind == LITERAL and answer.literal_kind == STRING)
    ):
        return None, str(answer.value), str(Resolution.NARROWED)
    if (answer.kind == LITERAL and answer.literal_kind == STRING) or (
        answer.kind == EXPRESSION
        and carries_expression(str(answer.value))
        and not holes(str(answer.value))
    ):
        # An INEXACT one (rule 9) is a whole text read on routes not
        # told apart: `partial`, the word `url_of_answer` gives it.
        resolution = Resolution.PARTIAL if answer.inexact else Resolution.RESOLVED
        return None, str(answer.value), str(resolution)
    if answer.kind == EXPRESSION:
        # A template read inexactly is told apart from one read exactly (`_INEXACT_TEMPLATE`).
        return (
            None,
            str(answer.value),
            _INEXACT_TEMPLATE if answer.inexact else str(Resolution.PARTIAL),
        )
    return None, None, str(Resolution.UNRESOLVED)


def url_arguments_of(
    captures: dict[str, Any], context: DeriveContext
) -> list[dict[str, Any] | None]:
    """The `url` capture as the address readers should see it (A2 Task 8, spec §12), one per
    address it may be (a parameter handed several values, below; one everywhere else):
    the captured argument itself, or — where that argument is not a string literal and
    the entry declared `url_via` — the string the linked call it names was handed, as a
    `string` argument, so `url_of` and the `base` composition read it exactly as a
    literal written at the capture.

    `url_via` is `channel_via`'s ladder applied to the `url` capture, verbatim: the JDK
    client's `uri(URI.create("https://…"))` reaches the step as `unresolved`+`source`,
    and the address lives on `URI.create`'s own argument, exactly as a JMS destination
    lives on `session.createQueue("q")`'s. Same order too — the literal argument first,
    the ladder only when the literal did not resolve — and the same `linked_channels`
    call, which follows `source` to a call site whose owner AND method a declared form
    names, and nothing else. A `field`-fed address is already a string expression by the
    time it gets here (`address_read`), so the ladder never runs for it.

    A ladder that answers nothing — no `source`, a linked call no form names, a linked
    call whose own argument is not a literal (a `concat`) — leaves the captured argument
    as it was, so the row derives with `path` NULL at `unresolved` exactly as a direct
    read of that argument would: the ladder can only add an answer, never take one away.
    `arg` is one position (`validate_channel_via_entries` refuses `all_strings` here):
    a URL is one string, where a topic list is several."""
    argument = address_read(captures.get("url"), context)
    forms = captures.get("url_via") or []
    if string_value(argument) is not None:
        return [argument]
    # **An ASSEMBLED address is not a hop, so it needs no `url_via`** (ruling 1,
    # 2026-10-17). `url_via` declares that the address lives on some OTHER call's
    # argument - `URI.create("...")` - and a catalog has to say so because following a
    # `source` to an undeclared producer is how a row publishes a destination its own
    # form never reached. A concat is neither: the catalog already pointed at THIS
    # position, and the operands are the concat site's own arguments in the same method
    # body. So the walk is asked with NO identity entries, which is what holds it to
    # plain value edges - it can join literals and it cannot conclude that a producer
    # means the destination.
    #
    # Same rule as the ladder below: one resolved answer is taken, anything else leaves
    # the capture as it was. The walk may ADD an answer and never take one away.
    #
    # **AND THE EMPTY LIST IS LOAD-BEARING FOR A SECOND REASON, found 2026-10-17.** An
    # `identified_by` entry says what a value STANDS FOR; a join publishes text as an
    # ADDRESS. Those are different claims, and they part company exactly where it matters:
    # `String.valueOf(x)` is `x.toString()` (read off the JDK's own bytecode), so for a
    # `URI` the identity and the text coincide while for a messaging destination whose
    # identity is `"orders"` the text is some vendor debug string. Joining an
    # identity-derived answer would therefore publish an address that never existed.
    # Consulting NO identity keeps this arm to text the code literally states, which is the
    # only thing a join may render. `OI-142` carries the finding and what it blocks.
    #
    # **A PARAMETER is the same position, one value edge further** (`OI-265`): the catalog
    # pointed at this slot and the method was handed the value, by a caller or by the site
    # that created the lambda that captured it. The same no-identity walk crosses that edge
    # and can only reach what the code states. Before this, `get(path)` in a helper, or on
    # a path local a lambda captured, published `path` NULL beside a handler that resolved
    # the same way. A parameter the walk does not read falls on to the `url_via` ladder.
    if isinstance(argument, dict) and (
        argument.get("kind") in (_CONCAT, _PARAMETER)
        # **A merge a test chose between** (design 2026-12-03 §4c.1), as `single_call` reads
        # one: each candidate is a value of its own path, read where its test holds.
        or (
            argument.get("kind") == _MERGE
            and any(
                candidate.get("guards") is not None
                for candidate in argument.get("candidates") or ()
            )
        )
    ):
        # **Read with the URL reader, which is the whole of `OI-144`.** This arm asked
        # `channel_of_answer` until 2026-10-19, and that reader refuses a template ON
        # PURPOSE: a broker resolves a destination it is GIVEN, and half of one is not a
        # destination. An HTTP address is the other case — `single_call` has published the
        # half it read since `OI-143` — and `url_of_answer` exists for exactly it.
        #
        # Measured, one address written once each way: `single_call` published
        # `<host>/owners` at `partial` while this arm published `path` NULL at `unresolved`.
        # Two engines, two answers about one piece of evidence, which is the disease the
        # shared walk was built to end (spec 2026-09-22 §0a).
        assembled = walked_with(
            argument, context.values, (), reader=_assembled_text, within=context.path
        )
        # **An inbound row states the test an arm was chosen under** (ruling R18 (b)): where the
        # module's conditions are read, a text read through a test not decided is served under
        # that test (`url_writes_of` names it, `existence_of` records it), so it is that arm's
        # text exactly, not one of several (ruling R17's `narrowed`, for a row with no
        # condition).
        if (
            assembled is not None
            and context.conditions is not None
            and any(resolution == str(Resolution.NARROWED) for _, _, resolution in assembled)
        ):
            assembled = _stated_texts(captures, context) or assembled
        # **Every caller's value is part of the set** (final review I2, enumerable is exact):
        # a parameter handed `"/a"` by one caller and a value nobody reads by another is two
        # addresses, `"/a"` at `resolved` and one whose path is unread. Taking the literal
        # alone would publish it as the whole answer. A joined text over a name with two
        # writes is the same set (ruled 2026-11-28, OI-499).
        if assembled is not None:
            several = _each_callers_url(assembled, argument)
            if several is not None:
                return several
            address = _one_assembled(assembled)
            # **Several branch literals are several rows, and this engine carries ONE**
            # (`OI-134`). The walk may never take an answer away: before ruling 7 a branch
            # between literals was an unfilled hole, and the template it left — `/x{}` at
            # `partial` — is what this arm published. Read that again rather than nothing.
            if address is None and any(
                resolution == str(Resolution.NARROWED) for _, _, resolution in assembled
            ):
                unbranched = walked_with(
                    argument,
                    context.values,
                    (),
                    reader=_assembled_text,
                    branches=False,
                    within=context.path,
                )
                address = None if unbranched is None else _one_assembled(unbranched)
            if address is not None:
                return [address]
        if argument.get("kind") == _CONCAT:
            return [argument]
    if not forms:
        return [argument]
    # **The backward walk, in place of the one-hop follow** (spec §2b, Task 9), reached
    # through the same `captured_at` provenance the channel half uses. The order above is
    # untouched: a literal at the capture answers first, and a field-fed address is already
    # a string by the time it arrives (`address_read`), so neither ever reaches here.
    walked = walked_channels(argument, context, forms, context.path)
    if walked is None:
        return [argument]
    # **A URL is ONE string**, which is why `validate_channel_via_entries` refuses
    # `all_strings` on `url_via` where `channel_via` allows it. The walk can legitimately
    # find SEVERAL — two callers handing different addresses into one chain is several
    # bindings by design (§1c) — where `linked_channels` could only ever answer one. Those
    # are not an address between them, and choosing one would fabricate the row's identity,
    # so the capture travels on unchanged and the row derives `path` NULL at `unresolved`.
    # That is the ladder's own rule stated in this function's docstring: it may ADD an
    # answer and never take one away.
    resolved = [
        literal for _, literal, resolution in walked if resolution == "resolved" and literal
    ]
    if len(resolved) != 1:
        return [argument]
    return [{"kind": "string", "value": resolved[0]}]


def chooses_under_tests(sites: "Iterable[Mapping[str, Any]]") -> bool:
    """Whether a call argument of `sites` holds a value a Python test chose
    (D00 §5 `candidates[].guards`): a test its rows are named under (`Path.written_under`)."""

    def chosen(value: object) -> bool:
        if isinstance(value, list):
            return any(chosen(each) for each in value)
        if not isinstance(value, dict):
            return False
        if value.get("kind") == _MERGE and any(
            isinstance(candidate, dict) and candidate.get("guards") is not None
            for candidate in value.get("candidates") or ()
        ):
            return True
        return any(chosen(each) for each in value.values() if isinstance(each, (dict, list)))

    return any(chosen(site.get("arguments")) for site in sites)


def _stated_texts(
    captures: dict[str, Any], context: DeriveContext
) -> list[tuple[str | None, str | None, str]] | None:
    """The `url` capture's texts as `_assembled_text` gives them, each answer read on a path
    that names the test it was chosen under (`Path.written_under`) taken as that arm's value
    exactly, not `narrowed` (ruling R18 (b): the row states the test as its condition). None
    where the capture names no site."""
    argument = address_read(captures.get("url"), context)
    at = argument.get(CAPTURED_AT) if isinstance(argument, dict) else None
    site = (
        None
        if at is None or context.values is None
        else context.values.calls.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or at is None or context.values is None:
        return None
    return list(
        dict.fromkeys(
            _assembled_text(
                replace(answers["url"], narrowed=False)
                if answers["url"].narrowed and read.written_under()
                else answers["url"]
            )
            for read, answers in resolve_positions_on_paths(
                context.values, {"url": (site, at[2])}, within=context.path
            )
        )
    )


def url_writes_of(
    captures: dict[str, Any], context: DeriveContext
) -> dict[str, tuple[tuple[tuple[str, str], ...], ...]]:
    """The writes under a test each text of the `url` capture was read through, one entry per
    path that read it (`Path.written_under`), keyed by the text `_assembled_text` gives:
    `walked_verbs`' record, for an address that is one of several."""
    argument = address_read(captures.get("url"), context)
    at = argument.get(CAPTURED_AT) if isinstance(argument, dict) else None
    site = (
        None
        if at is None or context.values is None
        else context.values.calls.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or at is None or context.values is None:
        return {}
    under: dict[str, list[tuple[tuple[str, str], ...]]] = {}
    for read, answers in resolve_positions_on_paths(
        context.values, {"url": (site, at[2])}, within=context.path
    ):
        text = _assembled_text(answers["url"])[1]
        if text is not None:
            under.setdefault(text, []).append(read.written_under())
    return {text: tuple(dict.fromkeys(writes)) for text, writes in under.items()}


def _each_callers_url(
    assembled: "Sequence[tuple[str | None, str | None, str]]", argument: dict[str, Any]
) -> list[dict[str, Any] | None] | None:
    """A url parameter's addresses, one per value its callers hand it: each literal as a
    string, each template as the expression `url_of` reads, and the parameter itself, which
    `url_of` reads as unread, where some caller's value is not read. None where the callers
    agree on one address (`_one_assembled` answers then) or a value is one branch of several
    (`NARROWED`, which the caller below reads again unbranched)."""
    if any(resolution == str(Resolution.NARROWED) for _, _, resolution in assembled):
        return None
    found: list[dict[str, Any] | None] = []
    for _, literal, resolution in assembled:
        if resolution == str(Resolution.RESOLVED) and literal:
            found.append({"kind": "string", "value": literal})
        elif resolution in (str(Resolution.PARTIAL), _INEXACT_TEMPLATE) and literal:
            found.append(_partly_read(literal, inexact=resolution == _INEXACT_TEMPLATE))
        else:
            found.append(argument)
    distinct = list(
        {json.dumps(each, sort_keys=True, default=str): each for each in found}.values()
    )
    return distinct if len(distinct) > 1 else None


def class_paths(
    captures: dict[str, Any], context: "DeriveContext"
) -> list[tuple[dict[str, Any], bool]]:
    """The captures of a root whose `url` argument is a class (`CLASS_PATH`), once per class
    the value walk reads there, the `url` the text the class stands for
    (`class_paths.class_path`); and whether that reading is exact: not where the label was not
    read (the path holds the hole) or another path of the value names no class. One reading
    with the `url` not read where no path names a class."""
    templates, case = captures[CLASS_PATH]
    base = {key: value for key, value in captures.items() if key != CLASS_PATH}
    argument = captures.get("url")
    at = argument.get(CAPTURED_AT) if isinstance(argument, dict) else None
    index = context.values
    site = (
        None
        if at is None or index is None
        else index.calls.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or index is None:
        return [({**base, "url": UNRESOLVED_ARGUMENT}, True)]
    assert isinstance(argument, dict) and at is not None
    dispatch = context.resolve.workspace.once(dispatch_of)
    rules = context.words.chain.class_labels
    owners = [owner for rule in rules for owner in rule.owners]
    below = {
        owner: [type_ for type_ in dispatch.ancestors if is_below(type_, [owner], dispatch)]
        for owner in owners
    }
    types: dict[str, bool] = {}
    other, unwritten = False, True
    for producer, path in producer_paths(index, site, int(at[2]), PRODUCER_CALL):
        if context.path is not None and path.joined(context.path) is None:
            continue
        held = producer.ended_at
        if (
            held is not None
            # An object stands for its class, as for a handler (`_view_class`).
            and (held.class_object or not held.declared)
            and held.kind == LITERAL
            and held.literal_kind == SYMBOL
            and names_a_type(str(held.value))
        ):
            types[str(held.value)] = types.get(str(held.value), False) or held.inexact
        else:
            other = True
            unwritten = unwritten and held is None and producer.reason == NO_WRITER
    # A name of a module that was not read (`from lib.models import User`: no write of it is
    # in the facts) is the class of that name in that module.
    named = field_type(str(argument.get("symbol"))) if argument.get("kind") == "field" else None
    if not types and unwritten and named is not None:
        types[named] = False
        other = False
    if not types:
        return [({**base, "url": UNRESOLVED_ARGUMENT}, True)]
    read = []
    for template, type_, inexact in (
        (template, type_, inexact) for template in templates for type_, inexact in types.items()
    ):
        field = class_field(template)
        text, labelled = class_path(type_, template, case, rules, index.writes.constants, below)
        labelled = labelled or "{label}" not in template
        if field is not None:
            # The path is a field of the class (`url = "/api/"`): one reading per value the
            # walk reads for it.
            for value, exact in _class_field_values(type_, field, site, context):
                read.append(
                    (
                        {
                            **base,
                            "url": UNRESOLVED_ARGUMENT
                            if value is None
                            else {
                                "kind": "string",
                                "value": text.replace(f"{{field:{field}}}", value),
                                CAPTURED_AT: at,
                            },
                        },
                        exact and labelled and not other and not inexact,
                    )
                )
            continue
        read.append(
            (
                # The place stays on the reading: a handler that is not written is read at
                # the call the `url` was captured at (`class_view`).
                {**base, "url": {"kind": "string", "value": text, CAPTURED_AT: at}},
                labelled and not other and not inexact,
            )
        )
    return read


def _class_field_values(
    type_: str, field: str, site: Mapping[str, Any], context: "DeriveContext"
) -> list[tuple[str | None, bool]]:
    """The values of the field `field` of the class `type_`, each a text or None where it is
    not read, and whether it is exact. The first class in the lookup order that writes the
    field answers, by the writes of its own class body alone: a subclass's or a parent's write
    is another class's value. Each written value is resolved where it was written (a name
    that holds a text, `url = URL_API`, is followed). A write in a method (`self.url = ...` in
    `__init__`, a value per object) is not read here: one value not read. No value where every class was read and none writes the field, or the value is
    absent (`extra_urls = []`); one not read where a class not read may write it; every value
    no surer than `partial` where the order meets a type not read first."""
    assert context.values is not None
    index = context.values
    order, unread = context.resolve.workspace.once(dispatch_of).order_through_headers(type_)
    for owner in order:
        symbol = f"{owner}{field}."
        # A value in the fact, or a call's result resolved in the frame that wrote it.
        written = (*index.writes.constants.get(symbol, ()), *index.writes.produced.get(symbol, ()))
        if not written and symbol not in index.edges.writers:
            continue
        body = f"{owner}{CLASS_BODY}"
        if symbol in index.edges.writers or any(
            writer is None or body not in str(writer) for writer, _ in written
        ):
            return [(None, False)]
        found: dict[str | None, bool] = {}
        for writer, entry in written:
            read = {"caller": str(writer), "ordinal": -1, "arguments": [dict(entry)]}
            for _, answers in resolve_positions_on_paths(index, {"value": (read, 0)}):
                answer = answers["value"]
                if answer.kind == ABSENT or answer.null:
                    # No value (`extra_urls = []`, `url = None`): no path from this field.
                    continue
                # A text is exact; a text with a hole (an f-string) is kept with its hole.
                text = (
                    str(answer.value)
                    if answer.kind == EXPRESSION
                    or (answer.kind == LITERAL and answer.literal_kind == STRING)
                    else None
                )
                exact = (
                    answer.kind == LITERAL
                    and text is not None
                    and not answer.inexact
                    and unread is None
                )
                found[text] = found.get(text, True) and exact
        return list(found.items())
    # Every class read and none writes the field: the view has no path from it. A class not
    # read may write it.
    return [] if unread is None else [(None, False)]
