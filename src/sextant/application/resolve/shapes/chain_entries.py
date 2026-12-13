"""Turns a catalog's roots, steps and terminals into checked walk entries at load.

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
"""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.dispatch import Dispatch
from sextant.application.resolve.shapes.chain_capture_rules import (
    _VIA_KEYS,
    _merged_captures,
    _validate_channel_via_entries,
    _validated_compose,
    _validated_method_annotation,
    _with_class_path,
    _with_handler_through,
    _with_narrowing,
)
from sextant.application.resolve.shapes.chain_words import _ARG_REFERENCE, _valid_bean_via
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.domain.symbols import parameter_types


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
    # discipline `single_call.catalog_words.validate_methods` keeps for its own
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
