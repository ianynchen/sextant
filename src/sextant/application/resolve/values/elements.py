"""Reads the parts of a compound argument entry."""

from collections.abc import Mapping
from dataclasses import replace
from itertools import product
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SEQUENCE
from sextant.application.resolve.base.value_index import (
    ABSENT,
    ADDRESS,
    AUTHORITY,
    EXPRESSION,
    LITERAL,
    STRING,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Code,
    Reached,
    Step,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.paths import (
    combine,
    only,
    through_element,
    unresolved,
)
from sextant.application.resolve.values.rows import called_function, nested_entries
from sextant.application.resolve.values.terms import (
    CALL,
    ELEMENT_OF,
    ENTRY,
    HOLE,
    NON_ENUMERABLE,
    NOT_READABLE,
    PARAMETER,
    RUNS_THROUGH,
    SLOT,
    Frames,
    Position,
)
from sextant.application.resolve.values.walking import Walking
from sextant.application.resolve.values.windows import Windows
from sextant.domain.config_keys import carries_expression
from sextant.domain.symbols import with_descriptor


def _hands_on(code: Code) -> dict[str, tuple[tuple[int, int, bool, tuple[int, int] | None], ...]]:
    """Each body's parameters that it CALLS with the first value it received itself
    (`f(request, ...)`, or what a call on it gives: `log(f)(request)`), and whether the body
    returns what the call gives: calling the body runs what that parameter holds
    (`Elements.runs_captured`).

    Per method, `(called, handed, returned, through)` for each of its parameters it calls
    with another of its parameters as the first argument, written or unpacked first
    (`f(request, *a)`, `f(*args)`); `returned` where what that call gives goes into a value
    the method returns, as it is (`return f(request)`) or inside what it returns
    (`return JsonResponse(f(request))`: the result of a call that took it), against one whose
    result it only tests (`if allowed(request):`) or does not use (`log(request)`). `through`
    is `(value, ordinal)` where the value called is what a call on the parameter gives
    (`log(f)(request)`), read at that call: None where the parameter itself is called."""
    sites, returned = code.calls.sites, code.returned.values
    found: dict[str, list[tuple[int, int, bool, tuple[int, int] | None]]] = {}
    results: dict[str, set[Any]] = {}
    for method, entries in returned.items():
        for _, entry in entries:
            for inner in (entry, *nested_entries(entry)):
                if inner.get("source") is not None:
                    results.setdefault(method, set()).add(int(str(inner["source"])))
    # What goes into a returned value: the arguments of each call whose result does.
    made: dict[tuple[str, int], list[int]] = {}
    for (method, _), site in sites.items():
        if method in results and site.get("result") is not None:
            taken = [
                int(str(inner["source"]))
                for argument in site.get("arguments") or []
                for inner in (argument, *nested_entries(argument))
                if inner.get("source") is not None
            ]
            made.setdefault((method, int(str(site["result"]))), []).extend(taken)
    for method, within in results.items():
        pending = list(within)
        while pending:
            for taken_in in made.get((method, pending.pop()), ()):
                if taken_in not in within:
                    within.add(taken_in)
                    pending.append(taken_in)
    # The parameters each call takes, by the value it gives: `log(view)(request)` calls what
    # a call on `view` gives.
    taking: dict[tuple[str, int], list[int]] = {}
    for (method, _), site in sites.items():
        if site.get("result") is not None:
            taking[(method, int(str(site["result"])))] = [
                int(str(argument["value"]))
                for argument in site.get("arguments") or []
                if argument.get("kind") == "parameter" and argument.get("value") is not None
            ]
    for (method, ordinal), site in sites.items():
        held = site.get("receiver_parameter")
        arguments = site.get("arguments") or []
        if site["name"] != CALL or not arguments:
            continue
        through = None
        if held is None and site.get("receiver") is not None:
            through = (int(str(site["receiver"])), ordinal)
        if through is not None:
            called = tuple(taking.get((method, through[0]), ()))
        else:
            called = () if held is None else (int(str(held)),)
        if not called:
            continue
        given = site.get("result") is not None and int(str(site["result"])) in results.get(
            method, ()
        )
        first = arguments[0]
        if (
            first.get("kind") == "parameter"
            and first.get("value") is not None
            and first.get("keyword") in (None, UNPACKED_SEQUENCE)
        ):
            found.setdefault(method, []).extend(
                (position, int(str(first["value"])), given, through) for position in called
            )
    return {method: tuple(dict.fromkeys(held)) for method, held in found.items()}


class Elements:
    """Reads the parts of a compound argument entry.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `Windows`."""

    def __init__(self, walk: Walking, windows: Windows) -> None:
        self._walk = walk
        self._windows = windows
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._hands_on = walk.index.code.fold(_hands_on)
        # The hole spellings of the template `joined` is assembling, one per operand. Held
        # on the walk rather than threaded through `product` because the text is built in a
        # comprehension whose shape the coherence rule owns.
        self._holes: tuple[str, ...] = ()

    def runs_captured(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """The functions a call of the function value `argument` runs in its place: where its
        body calls a value it captured, handing on the first value it received
        (`_hands_on`), calling it runs what was captured, read where the function
        was made, on this path — what a value model states of a library wrapper with
        `result_calls`, read here from the code. Each path notes the body it ran through.
        It stands for each captured value whose call gives a value that goes into what the
        body returns (`return view(request)`, `return JsonResponse(f(request))`), or for what
        a call on it gives where that is what is called (`return log(view)(request)`); a call
        whose result it only tests or does not use (`if test(request):`, `log(request)`) is
        no hand-over. None where no call of a captured value goes into what it returns: the
        function is itself what runs. Where one does and no path reads a function there,
        which function runs is `not_readable`: never the wrapper, which does not answer."""
        count, source = int(argument.get("captures") or 0), argument.get("source")
        body = with_descriptor(method, str(argument["symbol"]))
        # Where the captured values sit, and which parameter is the first the body is GIVEN
        # (D00 §5 `captures`): after the written ones in a body called by its signature,
        # before the given ones in a JVM lambda body.
        first = (
            len(self._index.declared.parameters.get(body, ()))
            if self._index.rules.captures_follow_parameters
            else 0
        )
        given = 0 if self._index.rules.captures_follow_parameters else count
        calls = [
            (position, returned, through)
            for position, passed, returned, through in self._hands_on.get(body, ())
            if first <= position < first + count and passed == given
        ]
        handed = tuple(dict.fromkeys(position for position, kept, through in calls if kept))
        if count <= 0 or source is None or not handed:
            return None
        step = Step((RUNS_THROUGH, method, int(str(source))), body)
        # The unread answer notes the body too, so a reader names the wrapper it ran through.
        unread = only(combine(trail, (step,)) or trail, unresolved(NOT_READABLE))
        runs: list[Reached] = []
        # What a call on the captured value gives is called (`log(f)(request)`): read in the
        # body, where each captured value crosses to where the function was made.
        merged = combine(trail, (step,))
        for value, ordinal in dict.fromkeys(
            through for _, kept, through in calls if kept and through is not None
        ):
            if merged is not None:
                runs.extend(
                    reached
                    for reached in self._windows.through(body, value, ordinal, merged, frames)
                    if called_function(reached[1]) is not None or reached[1].kind == UNRESOLVED
                )
        direct = tuple(
            dict.fromkeys(position for position, kept, through in calls if kept and through is None)
        )
        for maker in self._index.edges.producers.get((method, int(str(source))), ()):
            bound = (self._index.calls.sites.get((method, maker)) or {}).get("arguments") or []
            receiver = max(len(bound) - count, 0)
            for position in direct:
                at = position - first
                if not 0 <= at < min(count, len(bound)):
                    continue
                merged = combine(trail, (step,))
                if merged is None:
                    continue
                runs.extend(
                    reached
                    for reached in self._walk.entry(
                        bound[receiver + at], method, origin, merged, frames
                    )
                    if called_function(reached[1]) is not None or reached[1].kind == UNRESOLVED
                )
        return tuple(runs) or unread

    def elements(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """§1c's rule at an array, which is where D00 states it: every index a distinct
        written constant yields ELEMENTS, each its own path; anything else yields one
        `non_enumerable` with no element list at all.

        **An EMPTY list is `absent`, not `non_enumerable`** (ruled 2026-09-23). D00 §5
        draws the line itself — "the empty list is the FACT, and it is the one place in
        this grammar where an empty value says something an absent key would not, because
        'called with no values' is a different statement from 'the array could not be
        read'" — so calling a known-empty call ambiguous would contradict the facts it was
        read from. A MISSING list is the other half of that sentence and stays a reason.
        """
        elements = argument.get("elements")
        if not isinstance(elements, list):
            return only(trail, unresolved(NON_ENUMERABLE))
        if not elements:
            return only(trail, Answer(kind=ABSENT))
        return enumerated(
            [
                (
                    index,
                    self._unpacked(
                        element,
                        method,
                        # A member that is itself a written list is its own aggregate: with
                        # the outer origin its members' steps would be the outer members'.
                        (*origin, index) if isinstance(element.get("elements"), list) else origin,
                        trail,
                        frames,
                    ),
                )
                for index, element in enumerate(elements)
            ],
            origin,
            trail,
            "element",
        )

    def entries(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """Every entry of a dict, each answer with the step naming its key (`Path.place`). An
        entry not read keeps its own reason: its key names it. An empty dict is `absent`, as
        an empty list is."""
        reached: list[Reached] = []
        for entry in argument["elements"]:
            step = Step((ELEMENT_OF, *origin), f"{ENTRY}{entry['keyword']}")
            for path, answer in self._walk.entry(
                entry, method, (*origin, str(entry["keyword"])), trail, frames
            ):
                merged = combine(path, (step,))
                if merged is not None:
                    reached.append((merged, answer))
        return tuple(reached) or only(trail, Answer(kind=ABSENT))

    def _unpacked(
        self,
        element: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """One element's answers. An unpacked one (`[*x]`, D00 §5 `keyword: "*"`) stands for
        the members of what it unpacks: an answer reached through an element of a list or a
        tuple is one. A value reached as it is (a string, `list("abc")`) is no member, and
        the members it gives (its characters) no fact names: `not_readable` (OI-520)."""
        reached = self._walk.entry(element, method, origin, trail, frames)
        if element.get("keyword") != UNPACKED_SEQUENCE:
            return reached
        return tuple(
            (path, unresolved(NOT_READABLE))
            if answer.kind in (LITERAL, EXPRESSION) and not through_element(path, trail)
            else (path, answer)
            for path, answer in reached
        )

    def joined(
        self,
        template: str,
        argument: Mapping[str, Any],
        method: str,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """The template with every hole filled from a source literal, or None to leave the
        caller carrying it verbatim.

        **Returning None is not a failure**, and that is the shape of ruling 1: not
        joining leaves the behaviour §6 already had, so a template this cannot fill reads
        exactly as it did before.

        The refusals, each because the alternative is a string nobody wrote:

        * **no producing site for `source`** — the concat's own arguments are where the
          operands live, and without that site there is nothing to fill from;
        * **a hole count that disagrees with the operand count** — the template's `{}`
          come from the recipe's `\u0001` markers, one per runtime argument, so a
          mismatch means one of the two was misread and guessing an alignment would
          publish operands in the wrong places;
        * **an operand that is not a `string` literal** — a parameter, a `${...}`
          expression, a symbol, an `absent`, an `unresolved` — contributes NO candidate,
          and its hole stays a hole (§3). Where every hole is like that the answer is
          None and the caller carries the template, which is what this arm did before it
          filled holes at all.

        **Two refusals became behaviours on 2026-10-18** (spec 2026-10-18, `OI-143`), and
        both were wrong in the same direction — discarding what WAS read:

        * *several answers for one hole* was a refusal, on the reason "nothing in the 27
          measured corpora reaches it". `apolloconfig/apollo` reaches it 64 times at one
          call site, and the corpora could not have contained the shape — all three field
          pins are inbound-only. It is now the product, which is ruling 1's multiplicity
          unchanged and already the rule for a single position;
        * *one unresolvable operand* discarded the whole template. It now fills what it
          can: `{}apps/{appId}` says "something, then `apps/{appId}`", which is true and
          strictly more than `{}{}` says.

        **Paths that do not cohere are still dropped** — `combine`'s rule, unchanged: two
        holes that crossed the same context differently did not happen together, so the
        string they would make was never assembled by any single run.
        """
        source = argument.get("source")
        if source is None:
            return None
        producers = self._index.edges.producers.get((method, int(str(source))), ())
        if not producers:
            return None
        site = self._index.calls.sites.get((method, min(producers)))
        if site is None:
            return None
        operands = site["arguments"] or []
        pieces = template.split(HOLE)
        if len(pieces) != len(operands) + 1:
            return None

        # **One candidate list per hole: every `string` literal the walk reached there, or
        # the hole itself where it reached none** (spec 2026-10-18 §3, §4). The second half
        # is what makes a partly-known address possible — an unresolvable hole no longer
        # discards the holes beside it that ARE known.
        per_hole: list[tuple[tuple[Trail, str | None, str, bool, bool, bool], ...]] = []
        # **A hole nobody filled is NAMED after the value that fills it at runtime**, where
        # the facts name that value (ruled by the user 2026-10-18, one position over from
        # `<host>`). `"/owners/" + ownerId + "/pets"` is the most ordinary outbound address
        # there is, and `{}` said "something here" about a parameter the signature names:
        # `/owners/{ownerId}/pets` is both readable and the SERVER's own spelling of the
        # same route, so the two sides of one call can finally be compared.
        #
        # Only a PARAMETER is named. A hole filled by a call's result — `"?petId=" +
        # join(petIds)` — has no name to take, and naming it after the method would be
        # inventing a variable the code does not have.
        unfilled = [
            # **A LEADING hole is never named, and that is the user's `<host>` ruling held
            # one layer down** (`OI-152`). Where the template begins with a hole, that hole
            # is the authority — `parseHost(service) + "/health"`,
            # `metaServerAddress + "/services/admin"` — and a reader of an address needs to
            # know WHO is called, which the local name of the value does not say. Measured
            # on `apollo-portal`: naming it turned four rows into
            # `{metaServerAddress}/services/admin`, which reads like a route variable and
            # answers nothing. The address layer prints `<host>` there instead.
            HOLE
            if at == 0 and template.startswith(HOLE)
            else _named_hole(self._index, operand, method)
            for at, operand in enumerate(operands)
        ]
        for at, (operand, hole) in enumerate(zip(operands, unfilled, strict=True)):
            # Read where the concat USES it (spec 2026-11-02 rule 1): the concat site is the
            # call that consumes the operand, so the `escapes` window ends there, and its own
            # hand-off of the operand is that use rather than a call that might change it.
            used = (SLOT, method, int(str(site["ordinal"])), at)
            reached = self._walk.entry(operand, method, used, trail, frames)
            # An INEXACT literal fills its hole like an exact one — the text is the value the
            # code states, read through a merge whose root it is — and taints the result
            # below: a template filled from one is never `literal`, because part of what
            # was sent (what the call on the root did to it) was not read. A NARROWED literal
            # fills its hole the same way and marks the result `narrowed` (ruling 7): one
            # template per candidate, of which one is sent.
            #
            # **A path this hole cannot fill is REPLACED, never dropped** (ruling 6, the
            # rule `value` applies to `preserves`). Every path the operand reached is one
            # calling context of this helper, and each gives its own template: the text
            # where it read one (a string literal, or an expression that already carries
            # a `${…}`), the hole's spelling where it read none. Dropping the unreadable
            # ones whenever another path read text published ONE address for a helper
            # that is called with two — and a consumer asking "who is called" then saw a
            # single answer where the code gives two.
            settled = tuple(
                (
                    crossed,
                    str(answer.value) if _fills(answer) else None,
                    answer.yields,
                    answer.inexact,
                    answer.narrowed,
                    answer.kind == EXPRESSION,
                )
                for crossed, answer in reached
            )
            per_hole.append(settled or ((trail, None, ADDRESS, False, False, False),))
        self._holes = tuple(unfilled)

        # Nothing anywhere: the caller carries the template unchanged, which is what it
        # did before this arm resolved holes at all.
        #
        # **"Nothing" now includes being unable to NAME a hole.** A template whose every
        # hole is anonymous says exactly what the extractor's own `value` says, so handing
        # it back changes nothing and the caller's existing path is shorter. But where a
        # hole takes a name, the answer is strictly better than the fact —
        # `/owners/{ownerId}/pets` against `/owners/{}/pets` — and the caller must be given
        # it even though no hole was FILLED. That is why this is two tests rather than one.
        filled = any(value is not None for hole in per_hole for _, value, _, _, _, _ in hole)
        if not filled and all(hole == HOLE for hole in unfilled):
            return None

        reached_out: list[Reached] = []
        for combination in product(*per_hole):
            # §4: paths merged by `combine`'s coherence rule, and an incoherent
            # combination DROPPED rather than answered. Two holes that crossed the same
            # context differently did not happen together, so the string they would make
            # was never assembled by any single run.
            merged: Trail = trail
            coherent = True
            for crossed, _, _, _, _, _ in combination:
                joined = combine(merged, crossed)
                if joined is None:
                    coherent = False
                    break
                merged = joined
            if not coherent:
                continue
            text = pieces[0] + "".join(
                (value if value is not None else hole) + piece
                for (_, value, _, _, _, _), hole, piece in zip(
                    combination, self._holes, pieces[1:], strict=True
                )
            )
            # A hole a placeholder EXPRESSION filled is read text, but not a value the code
            # states: `${key}` is a deployment's to set, so the result is never `literal`.
            whole = all(value is not None for _, value, _, _, _, _ in combination) and not any(
                keyed for _, _, _, _, _, keyed in combination
            )
            inexact = any(inexact for _, _, _, inexact, _, _ in combination)
            narrowed = any(narrowed for _, _, _, _, narrowed, _ in combination)
            # **An AUTHORITY joined to a path is written scheme-relative** (`OI-142`,
            # ruling 2). `//customers-service/owners` is RFC 3986 §4.2's scheme-relative
            # reference — a real URI form, not an invention — and the `//` says exactly
            # where the authority ends, so `split_url` separates the two columns with no
            # second shape for any consumer to learn. Only where the result carries no
            # scheme of its own: `"http://" + host + "/x"` already says where the
            # authority starts and prefixing that would be wrong.
            if any(kind == AUTHORITY for _, _, kind, _, _, _ in combination) and "://" not in text:
                text = f"//{text}"
            # **`literal` only when EVERY hole was read from a string literal; otherwise
            # `expression`** (a hole a `${key}` expression filled counts as not read), and that
            # is the whole safety of a partial fill (§3). A half-filled template is not a
            # value the code states, it is a statement about part of one — and
            # `channel_of_answer` refuses an expression, so no messaging catalog can read
            # one as a destination. A broker resolves a destination it is GIVEN and half of
            # one is not a destination.
            reached_out.append(
                (
                    merged,
                    Answer(
                        kind=LITERAL,
                        value=text,
                        literal_kind=STRING,
                        inexact=inexact,
                        narrowed=narrowed,
                    )
                    if whole
                    else Answer(kind=EXPRESSION, value=text, inexact=inexact, narrowed=narrowed),
                )
            )
        # Deduplicated on (path, answer): several combinations routinely agree, and two
        # identical answers are one answer (§1c's own rule for distinct destinations).
        return tuple(dict.fromkeys(reached_out)) or None

    def tuple_element(
        self,
        written: Mapping[str, Any],
        element: int,
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """Element `element` of the written tuple `written`; `not_readable` where the tuple is
        too short or an unpacked member lies at or before it."""
        members = written.get("elements") or []
        if element >= len(members) or any(m.get("keyword") for m in members[: element + 1]):
            return only(trail, unresolved(NOT_READABLE))
        return self._walk.entry(members[element], method, origin, trail, frames)

    def aggregate(
        self, argument: Mapping[str, Any], method: str, trail: Trail
    ) -> tuple[Reached, ...]:
        """For the receiver's type reader, a written list or tuple is ONE object, of its own
        class (`builtins/tuple#`), with its element type where every element is of one class
        (`argument_type`): `s = one(k); s.index(k)` over `return k, attempt` runs
        `tuple.index`, never a method of `attempt`'s class (fix round 5). Its elements are
        values of it for the value readers alone (`elements`)."""
        typed = self._types.argument_type(method, argument)
        written = (
            typed.model_dump(exclude_none=True)
            if typed is not None
            else {"symbol": argument.get("symbol")}
        )
        answers = tuple(
            (
                trail,
                Answer(
                    kind=LITERAL,
                    value=member,
                    literal_kind=SYMBOL,
                    class_object=of_class,
                    arguments=given,
                ),
            )
            for member, of_class, given in self._types.declared_classes_of(written)
        )
        return answers or only(trail, unresolved(NOT_READABLE))


def _fills(answer: Answer) -> bool:
    """Whether a concatenation hole takes this answer's text: a string literal, or an
    expression that carries a `${…}` placeholder (a nested concat built one)."""
    if answer.kind == LITERAL:
        return answer.literal_kind == STRING
    return answer.kind == EXPRESSION and carries_expression(str(answer.value))


def enumerated(
    members: list[tuple[int, tuple[Reached, ...]]],
    origin: Position,
    trail: Trail,
    label: str,
) -> tuple[Reached, ...]:
    """§1c's enumeration over an aggregate whose MEMBERSHIP is known, shared by the two
    that have it — an array the scanner read, and a producing call's argument list.

    **One `ELEMENT_OF` step per member**, so several answers are several PATHS and the
    memo cannot collapse them (§1c, ruling M-1).

    **A member the walk cannot name costs ONE trailing unresolved, not the whole
    aggregate** (ruled 2026-10-16). The line `non_enumerable` draws is about MEMBERSHIP,
    not readability: where the scanner could not read an array's construction at all it
    reports no `elements` and the caller above answers `non_enumerable`, and a
    loop-built or branch-merged value never arrives as an aggregate in the first place —
    the facts carry no "this was a loop" claim, so it is an unread argument and answers
    `not_readable`. What reaches here is a known membership with a member that has no
    name, and discarding its readable siblings would exclude destinations on inference,
    which §8 forbids ("exclude only on proof") in the direction it says is hardest to
    notice: an omission leaves no wrong row and a reader cannot tell it was ever there.

    This is also what the consuming engines already do, so it makes the migration SAFER
    rather than riskier: `shapes/arguments.channels_of` reads an array through
    `all_string_channels`, whose own contract is "one tuple per readable element, plus
    one trailing unresolved tuple where any element could not be read, never one per
    failure". The walk now says the same thing in the same cases.

    The trailing answer carries the FIRST failing member's own reason in member order —
    `no_writer` for a binding no writer edge reaches, `external` for an unscanned
    producer — because `value_resolutions` has a reason column and "one more member,
    and here is why it has no name" is the §8.1 rule 3 escape a reader can act on.
    Taking the first in order keeps the answer stable rather than dependent on which
    member the walk finished last.
    """
    reached: list[Reached] = []
    unread: str | None = None
    made_by: tuple[str, int] | None = None
    for index, answers in members:
        step = Step((ELEMENT_OF, *origin), f"{label} {index}")
        for path, answer in answers:
            if answer.kind == UNRESOLVED:
                if unread is None:
                    # The library call the first unread member ended at, for the producer
                    # reader (`Answer.made_by`, OI-550).
                    made_by = answer.made_by
                unread = unread or answer.reason or NOT_READABLE
                continue
            merged = combine(path, (step,))
            if merged is not None:
                reached.append((merged, answer))
    if unread is not None:
        trailing = Step((ELEMENT_OF, *origin), f"unread {label}")
        merged = combine(trail, (trailing,))
        reached.append(
            (
                merged if merged is not None else trail,
                replace(unresolved(unread), made_by=made_by),
            )
        )
    return tuple(reached)


def _named_hole(index: ValueIndex, operand: Mapping[str, Any], method: str) -> str:
    """What an unfilled hole PRINTS: `{name}` where the operand is a parameter the
    facts name, `{}` otherwise.

    The name is the declaration's, read off the signature the compiler recorded — never
    synthesised. A jar built without parameter names, and an operand that is not a
    parameter at all, both fall to the anonymous hole, which says exactly as much as it
    did before: a runtime value belongs here.
    """
    if operand.get("kind") != PARAMETER or operand.get("value") is None:
        return HOLE
    declared = index.declared.parameters.get(method, ())
    position = int(str(operand["value"]))
    if position >= len(declared) or declared[position] is None:
        return HOLE
    return "{" + str(declared[position]) + "}"
