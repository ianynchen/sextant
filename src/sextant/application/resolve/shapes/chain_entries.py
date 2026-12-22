"""Reads what a catalog says about a chain into one checked record, `ChainWords`.

What `matches`' `roots`, `steps`, `terminal` and `url_via` mean: `chains.py`'s docstring, the
paragraph "No single call carries the declaration here".
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.beans import named_bean_model
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.shapes.chain_capture_rules import (
    VIA_KEYS,
    HandlerAnnotation,
    When,
    handler_annotations,
    merged_captures,
    validate_captures,
    validate_channel_via_entries,
    validated_compose,
    validated_method_annotation,
    validated_when,
    with_class_path,
    with_handler_through,
    with_narrowing,
)
from sextant.application.resolve.shapes.chain_words import (
    ARG_REFERENCE,
    CLASS_PATH,
    HANDLER_THROUGH,
    NARROWED_BY,
    valid_bean_via,
)
from sextant.application.resolve.shapes.class_paths import ClassLabel, class_label_rules
from sextant.application.resolve.shapes.inbound_routes import (
    WordFallback,
    validated_word_fallback,
)
from sextant.application.resolve.shapes.rooting import (
    RouterObject,
    catalog_symbols,
    check_type_names,
    router_object_of,
)
from sextant.domain.symbols import parameter_types


@dataclass(frozen=True)
class JoinFilter:
    """The execute-join a `terminal_via_argument` mapping narrows to: the built value must
    be consumed by a call to one of `methods` on one of `owners`. Several owners because one
    library routinely reaches a wire through more than one client — `SendMessageRequest`
    goes to `SqsClient` or `SqsAsyncClient` — and a scalar stays valid (§3.1). Several
    methods for the same reason one step over (A2 Task 8): the JDK client issues a built
    request through `send` OR `sendAsync`, one builder chain, one address, two executing
    calls — and two `build` entries in `terminal` would silently overwrite each other in
    `Terminals.via_argument`, which is the defect the owners widening already closed."""

    owners: tuple[str, ...]
    methods: tuple[str, ...]
    # Spec 2026-09-21 §5's `continue: true`: the join does not END the chain, it
    # hands the built value to the consumer, whose own result chain the walk
    # then continues with the same captures (`_continue`). False is the
    # execute-join as it always was — the consumer executes, the chain derives.
    continues: bool = False


# No field of `Root` or `Step` has a default, so that a word one of them gains cannot be left
# out where it is read: `collects` once was, and loaded, read as valid, and derived nothing.
@dataclass(frozen=True)
class Root:
    """One `roots` (or `beans`) entry as the walk reads it."""

    # A LIST or a scalar (§3.1): one library reachable under its class name
    # and under the interface a codebase more often declares its field as.
    owners: tuple[str, ...]
    method: str
    # §5: an optional `descriptor` narrows the root to one overload — the ten
    # `messageDrivenChannelAdapter` overloads carry their topics at different
    # slots (CP-27 row 6), and one name matching all ten would read one slot
    # for each; None for the root that matches by owner and name alone.
    descriptor: str | None
    captures: Mapping[str, Any]
    # Spec 2026-09-21 §4: a root's own direction, overriding the
    # catalog's for the chains it starts (the outbound handler bean
    # declared in an inbound catalog); None keeps the catalog's. Carried
    # unread: the walk only rides it with the chain (`DIRECTION`), and the
    # chain's consumer validates and reads it.
    direction: str | None
    # §4's `compose:` — one field joined from two captured halves at
    # derive time; None for the root that declares none.
    compose: tuple[str, tuple[str, ...], str] | None
    # §4's `method_annotation:` — a capture read off the constructing
    # method's own annotation; None for the root that declares none.
    method_annotation: tuple[str, str, str] | None
    # §5's `via_argument_of: {owner, method}, continue: true` — the
    # consumer whose own chain continues this one; None for the root
    # that ends where its chain ends.
    continue_via: JoinFilter | None
    # `path_fallback`: how a command's word is made from its handler's name, which only a
    # `root_kind: entry_point` catalog reads (`fluent`); None for the root that declares none.
    path_fallback: WordFallback | None = None
    # `metadata: [{keyword, kind}]` (design 2026-12-21 D3): each written keyword is one
    # `endpoint_metadata` entry beside the row.
    metadata: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Collects:
    """A step's `collects` (F5 §6.2, W29): what the metadata entry is, the `argN` position its
    value is at, and its name, an `argN` position too or the name itself."""

    kind: str
    value: str
    name: str | None


@dataclass(frozen=True)
class Step:
    """One `steps` entry as the walk reads it."""

    method: str
    # Steps stay owner-free by default (D02 §4) — `owner` is an
    # optional filter, needed only where a library reuses one method
    # name for two different roles on two different types (a
    # RestClient's `body(Object)` request-setter and its
    # `body(Class)` response-extractor). None matches every owner.
    owners: tuple[str, ...] | None
    # Spec 2026-09-21 §5 (Task 6): an optional `descriptor` narrows a step
    # to ONE overload of its name — `handle(Class, GenericHandler)` carries
    # the handler at slot 1, `handle(GenericHandler)` at slot 0, and a name
    # alone would read one slot for both. None for the ordinary step.
    descriptor: str | None
    # Spec 2026-10-26 §3c: the argument a step's receiver arrives as, for an
    # extension function compiled to a static method (its argument 0 is the
    # receiver, its own `receiver` null). None for the ordinary step, which joins
    # the chain through its own `receiver`.
    receiver_arg: int | None
    captures: Mapping[str, Any]
    # Vert.x spec §3g item 1: the captured fields this step ACCUMULATES instead of
    # overwriting (`fold_captures`).
    repeats: tuple[str, ...]
    # F5 §6.2 (W29): the repeatable half. A step declaring `collects` accumulates
    # an entry per visit instead of overwriting, because a request may carry any
    # number of headers and last-wins would keep the final one and claim it was
    # the only one.
    collects: Collects | None
    # D02 §2's `fluent` style: a step may declare a value guard on
    # another argument — None for the (default) unguarded step, read
    # by `walk` (`step_captures`) where `matching_step` finds this
    # row.
    when: When | None
    # Spec 2026-09-21 §4: the fields this step makes unreadable from
    # here to the chain's end (`step_captures`) — empty for the
    # ordinary step, checked by `_validate_poisons`.
    poisons: tuple[str, ...]
    # §5: a step whose result is handed to a consumer that continues
    # the walk — the same word a root may carry; None otherwise.
    continue_via: JoinFilter | None
    # Ruling 4 (spec 2026-10-30): the step returns the object it was called on, so
    # it configures that object as a void setter does (`configures`) — False for
    # the ordinary step, whose result is a value of its own and forks.
    returns_receiver: bool


@dataclass(frozen=True)
class ReceiverTerminal:
    """A terminal declared `returns_receiver: true` (ruling 4, spec 2026-10-30): it returns the
    object it was called on. It keeps its optional `owner` and `descriptor`, and is matched on
    them as a step is (`matching_step`), so a flag on one type's `send` says nothing of
    another's."""

    method: str
    owners: tuple[str, ...] | None
    descriptor: str | None


@dataclass(frozen=True)
class Terminals:
    """`matches.terminal`: the method names that end a chain on their own, and the ones that
    only do so through the execute-join (checkpoint ruling: the catalog marks it
    `terminal_via_argument: true` on the terminal entry) — the OkHttp shape, where `build`'s
    own row carries no link to `newCall` except through a *different* row's argument
    `source`."""

    names: frozenset[str]
    # Those of `names` the catalog writes as the name alone: what a consumer that pairs the
    # built value itself gives a join of its own (`scheduled_chain.words._walks`).
    bare: tuple[str, ...]
    # A bare `true` (None here) joins to any row carrying the argument link; an
    # `{owner, method}` mapping instead narrows the join to that one declared
    # call, closing the fabrication a bare join leaves open — `Request r =
    # builder.build(); log.debug("…", r)` consumes `build`'s own result too,
    # and without a filter that non-executing use would complete the chain.
    via_argument: Mapping[str, JoinFilter | None]
    returns_receiver: tuple[ReceiverTerminal, ...]


@dataclass(frozen=True)
class Undeclared:
    """`matches.undeclared_steps` (spec 2026-09-21 §5: an undeclared member of a flow definition
    is a `divert`): the owners whose members it speaks of, and the fields a call on one of them
    that no step names poisons. Both empty for a catalog declaring none."""

    owners: tuple[str, ...]
    poisons: tuple[str, ...]


@dataclass(frozen=True)
class ChainWords:
    """What one catalog says about its chains, every word of it checked."""

    roots: tuple[Root, ...]
    # Spec 2026-09-21 §4's `beans:` — root-shaped entries reachable only through a
    # `bean_via` capture: the chain a referenced bean's own factory method
    # builds, walked for its captures and never for a row of its own
    # (`_bean_chain_capture`). The same shape as `roots`, validated the same
    # way, kept apart so a container's constructor never starts a chain of
    # this catalog's on its own.
    bean_roots: tuple[Root, ...]
    # In the file's order, as the roots are: the first that matches a call is the one read.
    steps: tuple[Step, ...]
    terminals: Terminals
    undeclared: Undeclared
    # The decorators that state the methods of the handler they are on, and the class a class
    # handler is below. Each holds for the chains that carry its key (`NARROWED_BY`,
    # `HANDLER_THROUGH`), and is empty where no entry captures a handler: nothing reads the
    # word there, and another style spells it its own way.
    annotations: tuple[HandlerAnnotation, ...]
    supertype: tuple[str, ...]
    # How the `{label}` of a `class_path` is read (`CLASS_PATH`), in the file's order: the
    # first entry that answers is the label. Empty where no root holds such a path.
    class_labels: tuple[ClassLabel, ...]
    router_object: RouterObject | None

    @property
    def entries(self) -> tuple[Root | Step, ...]:
        """Every entry that captures, in the file's order of each word."""
        return (*self.roots, *self.bean_roots, *self.steps)

    @property
    def walked(self) -> tuple[Root | Step, ...]:
        """`entries` without `bean_roots`, which start no chain of their own."""
        return (*self.roots, *self.steps)


# A catalog that says nothing of a chain. A consumer whose chain is no chain of the catalog's
# `roots` (`made_by`, the job chain of `scheduled_chain`) gives it the entries it walks.
NO_CHAIN = ChainWords(
    roots=(),
    bean_roots=(),
    steps=(),
    terminals=Terminals(frozenset(), (), MappingProxyType({}), ()),
    undeclared=Undeclared((), ()),
    annotations=(),
    supertype=(),
    class_labels=(),
    router_object=None,
)


def chain_words(catalog: Catalog, more_steps: Sequence[Mapping[str, Any]] = ()) -> ChainWords:
    """The chain's words of `catalog`, each entry's shape checked as it is read, or the refusal
    of a broken one. It reads the catalog alone, and a catalog that declares no `roots` too: a
    dispatch catalog whose registrations are no part of a chain has none.

    `more_steps` is for a catalog that spells some steps of the same chain under a word of its
    own (`scheduled_chain`'s `for_job`): they are steps after its `steps`, and the rules between
    two steps hold over all of them."""
    matches = catalog.matches
    declared = declared_of(catalog)
    roots = roots_of(matches.get("roots", []), catalog, declared)
    bean_roots = roots_of(matches.get("beans", []), catalog, declared, "beans")
    steps = (
        *steps_of(matches.get("steps", []), catalog, declared),
        *steps_of(more_steps, catalog, declared),
    )
    entries: tuple[Root | Step, ...] = (*roots, *bean_roots, *steps)
    carried = {key for entry in entries for key in entry.captures}
    return checked(
        ChainWords(
            roots=roots,
            bean_roots=bean_roots,
            steps=steps,
            terminals=terminals_of(matches.get("terminal", []), catalog),
            undeclared=_undeclared_steps(matches.get("undeclared_steps"), catalog),
            annotations=handler_annotations(catalog) if NARROWED_BY in carried else (),
            supertype=(
                catalog_symbols(matches["supertype"], f"{catalog.source}: supertype")
                if HANDLER_THROUGH in carried
                else ()
            ),
            class_labels=(
                class_label_rules(matches.get("class_label", []), catalog.source)
                if CLASS_PATH in carried
                else ()
            ),
            router_object=router_object_of(matches, catalog.source),
        ),
        catalog,
    )


def check_chain_names(catalog: Catalog) -> None:
    """Refuses a type name of the chain's words that is none, by its place in the file, also one
    the chain does not use. For a catalog an engine runs: `chain_words` is asked of a catalog of
    registrations too, and refuses a broken owner there by its word."""
    for path in (("roots", "owner"), ("steps", "owner"), ("supertype",)):
        check_type_names(catalog.matches, path, f"{catalog.source}: matches")


def checked(words: ChainWords, catalog: Catalog) -> ChainWords:
    """`words`, or the refusal of what no entry shows alone: two steps nothing tells apart, a
    poison of a field nobody captures, and a bean reference in a catalog that names no bean
    model to read it by."""
    _validate_steps(words.steps, catalog)
    _validate_poisons(words, catalog)
    if spells_bean_via(words):
        named_bean_model(catalog)
    return words


@dataclass(frozen=True)
class Declared:
    """What an entry's captures need to know of the catalog's other words, read once by
    `chain_words`: whether it declares `class_label` and `supertype`."""

    labelled: bool
    through: bool


def declared_of(catalog: Catalog) -> Declared:
    return Declared("class_label" in catalog.matches, catalog.matches.get("supertype") is not None)


def roots_of(
    entries: Iterable[Any],
    catalog: Catalog,
    declared: Declared | None = None,
    where: str = "roots",
) -> tuple[Root, ...]:
    """The entries of `roots`, or of `beans` (`where`), each checked."""
    declared = declared or declared_of(catalog)
    return tuple(_root(entry, catalog, declared, where) for entry in entries)


def steps_of(
    entries: Iterable[Any], catalog: Catalog, declared: Declared | None = None
) -> tuple[Step, ...]:
    """The entries of `steps`, or of another word that holds steps, each checked."""
    declared = declared or declared_of(catalog)
    return tuple(_step(entry, catalog, declared) for entry in entries)


def with_heirs(words: ChainWords, dispatch: Dispatch) -> ChainWords:
    """`words` with each root's owners widened by every type a call through which runs the
    root's own method (`Dispatch.heirs`, JVMS 5.4.3.3), declared owners first: javac writes the
    class a call is made through, so a builder method inherited by the module's class and called
    on `this` names that class. Asked of the catalog's own words, never of widened ones: an heir
    of an heir may run a method of another type between it and the owner."""
    return replace(words, roots=tuple(_with_heirs(root, dispatch) for root in words.roots))


def _with_heirs(root: Root, dispatch: Dispatch) -> Root:
    heirs = [heir for owner in root.owners for heir in dispatch.heirs(owner, root.method)]
    return replace(root, owners=tuple(dict.fromkeys((*root.owners, *heirs)))) if heirs else root


def spells_bean_via(words: ChainWords) -> bool:
    """Whether any entry spells a `bean_via` capture (spec 2026-09-21 §3a)."""
    return any(
        valid_bean_via(value) for entry in words.entries for value in entry.captures.values()
    )


# The root words a `beans:` entry may not carry (fix round 1, Minor 2): a bean's
# chain is walked for its captures alone (`_bean_chain_capture` takes one field
# and nothing else), so a direction, a composition, an annotation capture or a
# continuation on it would be read by nothing — silently, which is the one
# thing a catalog key must never be. A command's `path_fallback` likewise.
_ROOT_ONLY_WORDS = (
    "direction",
    "compose",
    "method_annotation",
    "via_argument_of",
    "continue",
    "path_fallback",
    "metadata",
)


def _root(root: dict[str, Any], catalog: Catalog, declared: Declared, where: str) -> Root:
    """One `roots` (or `beans` — `where`) entry as the walk reads it."""
    # Validated on the RAW (pre-`catalog_symbol`) entry, before
    # `_channel_via_forms` ever dereferences an `owner` — the same two-phase
    # discipline `single_call.word_checks.validate_methods` keeps for its own
    # `channel_via` (shape first, symbol conversion only once shape is
    # known-good).
    validate_channel_via_entries(root, catalog)
    if where == "beans":
        carried = sorted(word for word in _ROOT_ONLY_WORDS if word in root)
        if carried:
            raise CatalogError(
                f"loading catalog {catalog.source}: a `beans` entry (`{root.get('method')}`) "
                f"declares `{'`, `'.join(carried)}` — a bean's chain is walked for its "
                f"captures alone, and nothing reads those there (spec 2026-09-21 §4)"
            )
    # `poisons:` is a step's word: a root starts the chain with nothing yet
    # captured to poison, so the word would load, read as valid, and do
    # nothing.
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
    method = _root_method(root, catalog, where)
    captures = with_handler_through(
        with_narrowing(
            with_class_path(merged_captures(root), catalog, where, declared.labelled), catalog
        ),
        catalog,
        where,
        declared.through,
    )
    validate_captures(method, captures, catalog)
    if root.get("when") is not None:
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{method}` declares "
            f"`when` — `when` guards steps only; a root has no prior chain to guard "
            f"(D02 §2's `fluent` style)"
        )
    return Root(
        owners=catalog_symbols(root.get("owner"), f"{catalog.source}: {where}[].owner"),
        method=method,
        descriptor=_validated_descriptor(root, catalog, where),
        captures=captures,
        direction=root.get("direction"),
        compose=validated_compose(root, catalog),
        method_annotation=validated_method_annotation(root, catalog),
        continue_via=_validated_continuation(root, catalog),
        path_fallback=validated_word_fallback(
            root.get("path_fallback"), f"loading catalog {catalog.source}"
        ),
        metadata=_root_metadata(root, catalog, method),
    )


def _root_metadata(
    root: dict[str, Any], catalog: Catalog, method: str
) -> tuple[tuple[str, str], ...]:
    """A root's `metadata` entries as `(keyword, kind)`, checked."""
    declared = root.get("metadata", [])
    if not isinstance(declared, list) or not all(
        isinstance(entry, dict)
        and set(entry) == {"keyword", "kind"}
        and all(isinstance(value, str) and value for value in entry.values())
        for entry in declared
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{method}`'s `metadata` is "
            f"`[{{keyword: name, kind: word}}]`, got {declared!r}"
        )
    return tuple((entry["keyword"], entry["kind"]) for entry in declared)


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


def _step(step: dict[str, Any], catalog: Catalog, declared: Declared) -> Step:
    """One `steps` entry as the walk reads it."""
    validate_channel_via_entries(step, catalog)
    method = step["method"]
    captures = with_handler_through(merged_captures(step), catalog, "steps", declared.through)
    validate_captures(method, captures, catalog)
    return Step(
        method=method,
        owners=_optional_owners(step, f"{catalog.source}: steps[].owner"),
        descriptor=_validated_descriptor(step, catalog, "steps"),
        receiver_arg=_validated_receiver_arg(step, catalog),
        captures=captures,
        repeats=_validated_repeats(step, catalog),
        collects=_validated_collects(step, catalog),
        when=validated_when(step, catalog),
        poisons=_validated_poisons(step, catalog),
        continue_via=_validated_continuation(step, catalog),
        returns_receiver=_validated_returns_receiver(step, catalog, "step"),
    )


def _optional_owners(entry: dict[str, Any], where: str) -> tuple[str, ...] | None:
    """The owners of an entry that may name none, which None says."""
    return catalog_symbols(entry["owner"], where) if "owner" in entry else None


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
    captures = merged_captures(step)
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
        if not ARG_REFERENCE.match(str(captures[name])):
            raise CatalogError(
                f"loading catalog {catalog.source}: step `{step.get('method')}` declares "
                f"`repeats: [{name}]` but captures `{name}: {captures[name]!r}`, which does "
                f"not read an argument — only an `argN` read has one value per call to add "
                f"up (spec 2026-10-30 §3g item 1)"
            )
    return tuple(declared)


def _validated_collects(step: dict[str, Any], catalog: Catalog) -> Collects | None:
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
        or not ARG_REFERENCE.match(str(declared.get("value")))
        or ("name" in declared and not (isinstance(name, str) and name))
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: step `{step.get('method')}` declares "
            f"`collects: {declared!r}`, which is not `{{kind, value: argN, name: argN or a "
            f"literal name}}` (F5 §6.2)"
        )
    return Collects(declared["kind"], declared["value"], name)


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


def _validated_poisons(step: dict[str, Any], catalog: Catalog) -> tuple[str, ...]:
    """A step's optional `poisons`, a list of capture field names. Which names are captured is
    asked over the whole catalog (`_validate_poisons`)."""
    declared = step.get("poisons")
    if declared is None:
        return ()
    if not isinstance(declared, list) or not all(isinstance(field, str) for field in declared):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{step['method']}` declares `poisons: "
            f"{declared!r}`, which must be a list of capture field names"
        )
    return tuple(declared)


def _validate_steps(steps: Sequence[Step], catalog: Catalog) -> None:
    """Refuses a catalog where two step entries share a method name with no
    `owner` telling them apart — silent last-wins would hide exactly the bug
    it is meant to catch (`ports/catalogs.py`'s own discipline: an unchecked
    value does not stay in the file). Two entries are distinguishable only
    when BOTH declare an `owner` and the owners differ — or, sharing an
    owner, when BOTH declare a `descriptor` and the parameter types differ
    (spec 2026-09-21 §5); an owner-less entry matches every owner, and a
    descriptor-less one every overload, so either collides with any sibling
    regardless of what that sibling declares."""
    by_method: dict[str, list[Step]] = {}
    for step in steps:
        by_method.setdefault(step.method, []).append(step)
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
            _overlapping_owners(first.owners, second.owners)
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


def _distinct_overloads(first: Step, second: Step) -> bool:
    return (
        first.descriptor is not None
        and second.descriptor is not None
        and parameter_types(first.descriptor) != parameter_types(second.descriptor)
    )


def _undeclared_steps(declared: Any, catalog: Catalog) -> Undeclared:
    """`matches.undeclared_steps`, checked. `owner` is one type or a list (§3.1), converted
    to SCIP form once here; `poisons` a non-empty list of field names,
    checked against the catalog's captures by `_validate_poisons`."""
    if declared is None:
        return Undeclared((), ())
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
    return Undeclared(owners, tuple(poisons))


def _validate_poisons(words: ChainWords, catalog: Catalog) -> None:
    """Refuses a poison naming a field no root, step or composition of this
    catalog captures (spec 2026-09-21 §4's `poisons:`, on a step or under
    `undeclared_steps`): a field nobody captures cannot be made unreadable,
    so such a name is a typo the walk would carry silently as a key nothing
    reads. The same check also keeps a poison off the ladder keys
    (`channel_via`, `url_via`), whose readers iterate a list and cannot read
    a poison — the case `step_captures`' guard-poisoning already had to
    step around."""
    captured: set[str] = set()
    for entry in words.entries:
        captured.update(field for field in entry.captures if field not in VIA_KEYS)
    for root in (*words.roots, *words.bean_roots):
        if root.compose is not None:
            captured.add(root.compose[0])
    declared = [(step.method, step.poisons) for step in words.steps]
    declared.append(("undeclared_steps", words.undeclared.poisons))
    for where, poisons in declared:
        unknown = sorted(set(poisons) - captured)
        if unknown:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{where}` declares `poisons` naming "
                f"`{'`, `'.join(unknown)}`, which no root or step of this catalog captures "
                f"(spec 2026-09-21 §4)"
            )


def terminals_of(entries: Iterable[Any], catalog: Catalog) -> Terminals:
    """The entries of `matches.terminal`, each checked: a name, or a mapping of `method` and
    what is true of it."""
    names: set[str] = set()
    bare: list[str] = []
    via_argument: dict[str, JoinFilter | None] = {}
    returns_receiver: list[ReceiverTerminal] = []
    for entry in entries:
        if isinstance(entry, str):
            names.add(entry)
            bare.append(entry)
            continue
        if _validated_returns_receiver(entry, catalog, "terminal"):
            returns_receiver.append(
                ReceiverTerminal(
                    method=entry["method"],
                    owners=_optional_owners(entry, f"{catalog.source}: terminal[].owner"),
                    descriptor=_validated_descriptor(entry, catalog, "terminal"),
                )
            )
        marker = entry.get("terminal_via_argument")
        if not marker:
            names.add(entry["method"])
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
            JoinFilter(
                owners=catalog_symbols(marker["owner"], "terminal_via_argument.owner"),
                methods=_method_names(marker["method"]),
                continues=continues,
            )
            if isinstance(marker, dict)
            else None
        )
    return Terminals(frozenset(names), tuple(bare), via_argument, tuple(returns_receiver))


def _validated_continuation(entry: dict[str, Any], catalog: Catalog) -> JoinFilter | None:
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
    return JoinFilter(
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
