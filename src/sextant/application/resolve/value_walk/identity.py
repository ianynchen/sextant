"""Matches a call against the identities the reader stops at."""

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sextant.application.resolve.value_index import (
    _ADDRESS,
    _YIELDS,
    LITERAL,
    SYMBOL,
    Answer,
    _Reached,
    _Trail,
)
from sextant.application.resolve.value_walk.paths import _combine
from sextant.application.resolve.value_walk.terms import (
    _FROM_RECEIVER,
    _PRODUCED,
    _ROLE,
    _SLOT,
    Producer,
    _Frames,
)

if TYPE_CHECKING:
    from sextant.application.resolve.value_walk.core import _Walk


class CallIdentity:
    """Matches a call against the identities the reader stops at.

    One per walk: it reaches every other position through the `_Walk` it holds."""

    def __init__(self, walk: "_Walk") -> None:
        self._walk = walk
        self._index = walk._index

    def _declared_producer(self, site: tuple[str, int]) -> Answer | None:
        """The path's end where `site` is a call the producer reader declared, else None.

        Matched on the projected row's `owner` and `name`, exactly — the pair the caller
        declared, with no arity or descriptor, because the question is which call built the
        value and not which overload. The value walk declares nothing, so this answers None
        there before reading anything."""
        if not self._walk._declared and not self._walk._declared_sites:
            return None
        row = self._index.sites.get(site)
        if row is None:
            return None
        identity = (row.get("owner"), row["name"])
        if identity not in self._walk._declared and site not in self._walk._declared_sites:
            return None
        return Answer(
            kind=_PRODUCED,
            value=Producer(
                caller=site[0], ordinal=site[1], identity=(str(identity[0]), str(identity[1]))
            ),
        )

    def _identity_matches(self, site: tuple[str, int]) -> tuple[Mapping[str, Any], ...]:
        """Every identity entry that claims `site`'s result, in the table's own order.

        **ONE matching predicate, read by both readers below**, because the alternative is
        a second copy of it that answers the day the first one changes — §0a's disease, and
        the same no-copied-fact rule this module's closing comment states.

        Matched on what the engines already match a call on — the method name, the `owner`
        where the entry declares one, and the `arity` or JVM `descriptor` where it declares
        either. **`owner` is OPTIONAL and its absence matches every owner** (§5a): Go's
        `nats.Connect(url)` and Python's `boto3.client("sqs")` are free functions, and
        requiring one would bake OO into a model the fact grammar does not have.

        A ROLED entry is passed over, and that is not an oversight: the reason is `_ROLE`'s.

        Order is the table's — `value-models/` first, then the catalogs
        (`yaml_source.value_model`), which is stated there to be a reading convenience
        rather than a safety property because `arity` and `descriptor` are part of what an
        entry matches on, so a discriminated entry and a bare one coexist and a site the
        first turns away still meets the second. **Every match is returned rather than the
        first**, so each reader can take the first entry in a form IT can resolve and leave
        the others standing — which is what keeps that coexistence working now that two
        `arg` forms are read: a site carrying an `all_strings` entry and an `arg: int` one
        answers from whichever the asking reader understands, exactly as it did when the
        single reader skipped the form it could not use.
        """
        row = self._index.sites.get(site)
        if row is None:
            return ()
        arguments = row["arguments"] or []
        matched: list[Mapping[str, Any]] = []
        for entry in self._walk._identities:
            owner, arity = entry.get("owner"), entry.get("arity")
            descriptor = entry.get("descriptor")
            if entry.get(_ROLE) is not None:
                continue
            if entry.get("method") != row["name"]:
                continue
            # The call match's rule (spec 2026-12-02 §4a): the owner the facts write, else the
            # one the binding gives, is the entry's owner or a type that inherits its method.
            called = row["owner"] or self._index.bound_owners.get(site)
            if (
                owner is not None
                and called != owner
                and called not in self._index.heirs(owner, row["name"])
            ):
                continue
            if arity is not None and len(arguments) != arity:
                continue
            if descriptor is not None and row.get("descriptor") != descriptor:
                continue
            matched.append(entry)
        return tuple(matched)

    def _identified(self, site: tuple[str, int]) -> int | None:
        """Which SINGLE one of the producing call's own arguments IS the value it handed
        back, or None where no matching entry names one (§2, `Identities` above).

        A non-integer `arg` is a RULE, and the two that exist are not alike:

        * `all_strings` names SEVERAL of the producer's arguments, and `_all_arguments`
          resolves it — §1c's multiplicity is paths, so several is a shape this walk has.
          A slot is what THIS reader returns, which is why the plural form answers there
          and not here.
        * `last` picks one argument by COUNTING the overload that was called. It is
          `record_wrappers`' descriptor discrimination, no walk arm reads it, and the
          engines read that spelling as they always have.
        """
        for entry in self._identity_matches(site):
            slot = entry.get("arg")
            if isinstance(slot, int):
                return slot
        return None

    def _identified_class(self, site: tuple[str, int], slot: int) -> int | None:
        """Which argument of the producing call holds the class literal of what its value
        addresses, or None: the `class_arg` of a matching entry whose `arg` is the slot
        `_identified` picked (spec 2026-11-05 §2). Any such entry, not only the first: one
        producer may be hoisted twice, from a row that reads its class and a row that does
        not, and both spell the same value."""
        for entry in self._identity_matches(site):
            class_arg = entry.get("class_arg")
            if entry.get("arg") == slot and isinstance(class_arg, int):
                return class_arg
        return None

    def _with_class(
        self,
        site: tuple[str, int],
        slot: int,
        identified: tuple[_Reached, ...],
        trail: _Trail,
        frames: "_Frames",
    ) -> tuple[_Reached, ...]:
        """`identified`, each answer carrying the class literal the same producing call names
        at its entry's `class_arg` (`Answer.carried_class`), read IN THE SAME CALLING CONTEXT
        (`trail`, `frames`) and paired only where the two paths agree (`_combine`): a helper
        building two keys from its callers' arguments gives each the class its own caller
        passed. An answer no class path agrees with carries none. Unchanged where no entry
        names a class."""
        class_slot = self._identified_class(site, slot)
        if class_slot is None:
            return identified
        classes = self._walk._resolve((_SLOT, site[0], site[1], class_slot), trail, frames)
        carried: list[_Reached] = []
        for crossed, answer in identified:
            agreeing = [
                (merged, class_answer)
                for class_crossed, class_answer in classes
                if (merged := _combine(crossed, class_crossed)) is not None
            ]
            if not agreeing:
                carried.append((crossed, answer))
            for merged, class_answer in agreeing:
                named = (
                    str(class_answer.value)
                    if class_answer.kind == LITERAL and class_answer.literal_kind == SYMBOL
                    else None
                )
                carried.append((merged, replace(answer, carried_class=named)))
        return tuple(dict.fromkeys(carried))

    def _identified_yields(self, site: tuple[str, int]) -> str:
        """What KIND of thing the entry that answered for `site` yields — `address` unless
        it says `authority`.

        Read beside `_identified` rather than returned with it, so the slot reader keeps
        the one-line contract every caller already has. The two always agree: both walk
        `_identity_matches` in the table's order and take the first entry in a form they
        understand.
        """
        for entry in self._identity_matches(site):
            if isinstance(entry.get("arg"), int):
                return str(entry.get(_YIELDS, _ADDRESS))
        return _ADDRESS

    def _preserved_kind(self, site: tuple[str, int]) -> str | None:
        """The `preserves` word of the entry that answers for `site`, or None.

        Read off the SAME entry `_identified` picks — the first in the table's order with an
        integer `arg` — so the two cannot disagree about which entry is in force. An entry
        declaring `preserves` propagates an identity of that kind and mints none, which is
        what makes a rendering call safe to cross (`_value`, CP-39 Q3).
        """
        for entry in self._identity_matches(site):
            if isinstance(entry.get("arg"), int):
                preserved = entry.get("preserves")
                return None if preserved is None else str(preserved)
        return None

    def _preserves_receiver(self, site: tuple[str, int]) -> bool:
        """Whether a matching entry says this call's result stands for whatever its
        RECEIVER stands for.

        The third form `arg` cannot express, and the one a discovery chain needs
        (`OI-142`). `discoveryClient.getInstances("customers-service")` names its service
        at argument 0, but the two calls after it name it nowhere: `.get(0)`'s argument is
        an int index and `.getUri()` has no arguments at all. What both say is "I hand back
        something that is still about the same service", and an identity model built only
        out of positions has no way to say it.

        **The caller gates this on the receiver resolving to exactly ONE answer, and that
        gate is the whole safety argument** — see `_through_receiver`.
        """
        return any(entry.get(_FROM_RECEIVER) is True for entry in self._identity_matches(site))

    def _identified_rule(self, site: tuple[str, int]) -> str | None:
        """The RULE a matching entry names in place of a slot, or None — the plural half of
        `_identified`'s contract, kept apart from it because the two answer different
        questions and a caller wanting one must not silently get the other."""
        for entry in self._identity_matches(site):
            rule = entry.get("arg")
            if isinstance(rule, str):
                return rule
        return None

    def _distinct(self, reached: list[_Reached]) -> tuple[_Reached, ...]:
        """`reached` with repeats removed, keeping the first of each. For the producer reader
        two `external` answers at two parameters are two ends — the parameter is outside the
        answer's equality (`Answer.parameter`), so it is keyed here too: two field writers
        nothing calls, `m1(p)` and `m2(q)`, name both. So is the library call an `external`
        answer ended at (`Answer.made_by`): one writer writing a field from `a()` on one branch
        and `b()` on the other, both library calls, has two ends (plan 2026-11-08 Task 4). Every other
        reader dedupes on the answer alone, as before, since `resolve_site` does not dedupe
        again and two equal `external` answers would be two bindings saying one thing."""
        if not self._walk._parameters_apart:
            return tuple(dict.fromkeys(reached))
        return tuple(
            {
                (path, answer, answer.parameter, answer.made_by): (path, answer)
                for path, answer in reached
            }.values()
        )
