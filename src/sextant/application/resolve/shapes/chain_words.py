"""Names the words a chain's captures are spelled in."""

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.values import argument_reference

# The capture fields whose declared value is an `argN` reference into
# the matched call site's own arguments, rather than a literal already known
# from the catalog (`http_method`, `response_is`). `channel` (Task 12,
# 2E-prep) is `url`'s destination-shaped counterpart, exactly as
# `single_call`'s own `channel_arg` is `url_arg`'s — never split into a peer
# (D02 §2's `fluent` style), and resolved through the SAME literal-first,
# `channel_via`-fallback ladder `single_call`/`interface_implementation`
# already use, rather than `url_of`'s CP-2 split. `base` (2F design §4) is
# the other half of ONE address: a builder's own base address, composed with
# the `url` capture at derive time rather than read as an address of its own.
# `host` and `port` (Vert.x spec 2026-10-30 §3d) are the authority's two parts where a call
# names them apart from its path (`client.get(8080, "inventory", "/stock")`), composed with
# `url` at derive time into one peer, `host` or `host:port`. `dependencies` (plan 2026-11-08 N6)
# is the recipes a route's framework runs before its handler, read for their parameters.
ARGUMENT_FIELDS = (
    "url",
    "base",
    "body",
    "response",
    "channel",
    "host",
    "port",
    "options",
    "dependencies",
)

# Every other capture field a catalog may spell EITHER as its own literal or
# as an `argN` reference, and the value itself says which (`reads_an_argument`).
# `http_method` was the first (`A-C2`, principles sweep §3.2), because the
# framework itself offers both spellings: OkHttp names the verb in the method
# (`.post(body)`) AND takes it as an argument (`.method(verb, body)`), so a
# grammar that could read only the first left the second as an unmatched step,
# passing through uncaptured while the root's own `http_method: GET` default
# stood at `resolved`/`compiler` — a verb no evidence supports. The
# registration words (spec 2026-09-21 §4) made it the rule rather than the
# exception: `handler` is `argN` or the literal `none`, and the halves a
# `compose:` joins are fields the catalog itself names (`exchange: arg0`), so
# no fixed list could hold them. Kept apart from `ARGUMENT_FIELDS` rather than
# folded into it because those five are argument positions ALWAYS, which is
# what `validate_captures` refuses a non-`argN` value for; a verb literal is
# the ordinary case elsewhere and must keep loading.
#
# The two consumer-side captures of a registration chain (spec 2026-09-21 §2,
# §4), each with the one literal spelling it admits beside `argN`: `handler`
# takes `none` — a `discard` step's TRUE answer, a registration that hands its
# messages to nobody (§5) — and `channel_link` takes `{bean_via: argN}`, the
# channel named through a bean reference rather than a string, which the bean
# fold (§3a) reads. Neither is an address field: `validate_captures` checks
# each against exactly these two shapes.
HANDLER_NONE = "none"
BEAN_VIA = "bean_via"
# The two consumer-side channel captures that name a channel rather than an
# address: `channel_link` — the channel this registration FEEDS (§3b) — and
# `channel_source` — the channel a flow CONSUMES (`from("ch")`, §5; fix round
# 1, finding 4). Each reads `argN` or `{bean_via: argN}` (the bean's name).
CHANNEL_NAME_FIELDS = ("channel_link", "channel_source")
# Spec 2026-09-21 §4's `poisons:` — the value a poisoned capture holds from
# the poisoning step to the chain's end. The SAME shape as `UNRESOLVED_ARGUMENT`
# below, so every reader answers it the same way (path NULL, `unresolved`,
# no handler), but a DISTINCT object, because the two are overwritten
# differently: a guard's poison is a step's own read failure, and a later
# step that reads the field lifts it (`step_captures`' own docstring walks
# that case); a catalog poison is a statement about the CHAIN — a `divert`
# step means the message may leave the linear flow, so a `handle` after it is
# not certainly what receives it (§5, §0b A5) — and stays for the rest of the
# walk, which `fold_captures` enforces by identity.
POISONED = MappingProxyType({"kind": "unresolved", "reason": "poisoned"})

# Two more reserved keys inside `captures`, the `COLLECTED` precedent: a root's
# own `direction:` override and its `compose:` declaration ride with the chain
# they start, because `derive` reads them where it reads the captures and the
# walk already copies `captures` per branch.
DIRECTION = "\x00direction"
COMPOSE = "\x00compose"
# Two more (spec 2026-09-21 §5): the consumer a root's `via_argument_of …
# continue: true` names, riding with the chain so its end — wherever the
# value is handed on — can find that consumer (`continuations`); and the
# `channel_link` value the chain's `handler` was captured AFTER — present
# exactly when a link step of ANY readability preceded the handler, holding
# that link's value as it stood then — which is what makes that handler a
# READER of the linked channel rather than the wire's (or the source's) own
# consumer (`derive`'s `read_by` edge). The VALUE, not a flag, and never
# reset by a later link (residual fix, 2026-09-21): a link after the handler
# overwrites `channel_link` but not what the handler read, so
# `.channel("b").handle(h).channel("c")` keeps `b` here while `channel_link`
# holds `c`. An unreadable value here (a poisoned spec form, a read failure)
# says the handler reads a channel nobody can name — no edge, and never the
# source or the wire in its place.
CONTINUE = "\x00continue"
# A chain whose root captures a handler, in a catalog that states the methods a decorator on it
# gives (`matches.annotations`, `{fqn, method}` or `{fqn, method_from}`, the `spring-mvc.yml`
# words; D02 §2's `fluent` style): the key rides with the chain, and its readers take the
# entries from the catalog's `ChainWords.annotations`.
NARROWED_BY = "\x00narrowed_by"
# A chain whose handler, where it is a class below the framework class `matches.supertype` names
# (`ChainWords.supertype`), answers by the names of its methods (the `jakarta-servlet.yml` word;
# D02 §2's `fluent` style): the class the framework uses where the handler argument is not
# written (the capture's `absent_value`) rides with the chain under this key, None where the catalog
# states none.
HANDLER_THROUGH = "\x00handler_through"
# A root whose `url` capture names a class, not a text (`class_path`, approved 2026-11-30):
# `(template, case)`, the path the class stands for, read by the engine (`fluent.urls.class_paths`).
CLASS_PATH = "\x00class_path"
READS_LINK = "\x00reads_link"
# The handler a `channel_link` was captured AFTER (fix round 1, finding 3) —
# present exactly when the link sits after a handler step, holding that
# handler's argument: the link is then that handler's output channel
# (`sends_to`), and the row's handler is that handler, whatever a later
# `handle` after the link captured (a reader of the channel, `READS_LINK`).
LINK_SENDER = "\x00link_sender"
# F5 §6.2 (W29). Where a chain's collected metadata entries ride while it is walked.
# A reserved key inside `captures` rather than a second parameter threaded through
# `walk`: the walk already copies `captures` per branch, which is exactly the per-branch
# independence these need, and a parallel structure would have to reimplement it.
COLLECTED = "\x00collected"
# The call that executes the chain's built value (spec 2026-10-26 §3c): the one consumer of a
# `terminal_via_argument` terminal's result, held by `hold_executing_call` on a chain that
# reached its terminal through an argument join with exactly one executing call. Read by the
# chain's consumer, which knows what that call's arguments mean.
EXECUTED_BY = "\x00executed_by"
# Rule 9 in the forward walk (spec 2026-11-02 rule 9, review 3 re-review: the walk was blind to
# branches). The calls folded into the chain in place since its last fork — and the hand-offs of
# its value, with the paths the value walk reads each to take (review 3 re-review 2, C-2) — each
# with the call whose result it was made on (or None) and the captures as they stood before it,
# so a fork can rebuild the captures on each path (`_forked`); the choices this path made
# (`paths.Path`'s trail, read by the value walk's own rules); whether a part on it was not read
# (a hand-off into code we do not have, the cap); and how many paths the chain has split into so
# far, which the cap bounds. None of the four reaches a row.
FOLDS = "\x00folds"
TRAIL = "\x00trail"
UNPROVEN = "\x00unproven"
WIDTH = "\x00width"
RULE_9 = (FOLDS, TRAIL, UNPROVEN, WIDTH)
# The part a `collects` step sets (headers, query parameters), as a reader names it among the
# parts its rows show (`chain_ends`' `published`).
COLLECTED_PART = "collected"
ARG_REFERENCE = re.compile(r"^arg(\d+)$")

# A `when` guard's own two keys (D02 §2's `fluent` style): `{arg: int,
# equals: str}` exactly.
WHEN_KEYS = {"arg", "equals"}

# The D00 §5 compiler's own "unresolved" argument kind — what a `when` guard
# poisons a step's declared captures to when the guard's own argument cannot
# be read as a string literal. Every downstream reader already treats this
# kind as an honest read failure, never an omission: `url_of` falls through
# to its own unresolved answer, and `capture_resolved` (Task 4's unified
# helper) reads a `kind != "unresolved"` argument as failed to resolve.
# Immutable (GUIDELINES §8): every downstream reader only ever reads it —
# never a template a caller mutates in place — so a plain `dict` invites a
# shared-mutable-state bug this constant should not have to defend against.
UNRESOLVED_ARGUMENT = MappingProxyType({"kind": "unresolved"})

# A verb read from a LIST the call writes (D02 §2's `fluent` style; plan
# 2026-11-08-python-fastapi-inbound N8): `http_method: {keyword: methods, absent_value: GET, case:
# upper}` reads the argument at the reference as a list of verbs, one row each. `absent_value` is the
# verb where nothing is written there or the code writes `None` (the framework's default); `case`
# respells each written verb as the framework does before it serves it. The two keys beside the
# reference are what makes the mapping a list read rather than a plain argument reference.
_VERB_LIST_KEYS = frozenset({"absent_value", "case"})
REFERENCE_KEYS = frozenset({"arg", "keyword"})
# The respellings `case` names.
VERB_CASES = {"upper": str.upper}
# A reserved key a list-form capture's argument carries where the call does not write its
# verbs as literals (a module constant, a parameter element): the engine reads it through the
# value walk, with the `case` and `absent_value` it was declared with, `(case, absent)`.
VERBS_TO_READ = "\x00verbs_to_read"


def valid_bean_via(value: Any) -> bool:
    """Whether a capture value is exactly `{bean_via: argN}` (spec 2026-09-21
    §4) — the shape `resolve_captures` holds as a bean reference and
    `fold_bean_captures` resolves."""
    return (
        isinstance(value, dict)
        and set(value) == {BEAN_VIA}
        and ARG_REFERENCE.match(str(value[BEAN_VIA])) is not None
    )


def is_verb_list(value: Any) -> bool:
    """Whether an `http_method` capture is the list form (`_VERB_LIST_KEYS`)."""
    return isinstance(value, Mapping) and bool(_VERB_LIST_KEYS & set(value))


def respell_verb(verb: str, case: Any) -> str:
    """`verb` as a verb list's `case` respells it (`VERB_CASES`); as written where it names
    none."""
    respell = VERB_CASES.get(str(case))
    return verb if respell is None else respell(verb)


def valid_verb_list(value: Mapping[str, Any]) -> bool:
    """Whether a list-form `http_method` capture is well formed: an argument reference beside
    `absent_value` (a verb) and `case` (one of `VERB_CASES`), and nothing else."""
    reference = {key: value[key] for key in REFERENCE_KEYS if key in value}
    return (
        set(value) <= REFERENCE_KEYS | _VERB_LIST_KEYS
        and "keyword" in reference
        and argument_reference(reference, spelled=True) is not None
        and (
            "absent_value" not in value
            or (isinstance(value["absent_value"], str) and value["absent_value"] != "")
        )
        and ("case" not in value or value["case"] in VERB_CASES)
    )


def reads_an_argument(field: str, value: Any) -> bool:
    """Whether one declared capture addresses a call-site position rather than
    stating a value. Spelled once because `resolve_captures` and
    `step_captures`'s guard-poisoning must agree exactly: a field poisoned in
    one and read as a literal in the other would write the poison mapping
    itself into the `method` column.

    An address field always does; any other field does exactly when its
    value is spelled `argN` (the comment above `HANDLER_NONE` has the
    history) — no literal a catalog states on those fields is spelled that
    way, and a list (`channel_via`'s forms) or a mapping (`{bean_via: …}`)
    never matches the pattern."""
    return field in ARGUMENT_FIELDS or capture_reference(value) is not None


def arg_index(value: Any) -> int | None:
    match = ARG_REFERENCE.match(str(value))
    return int(match.group(1)) if match else None


def capture_reference(value: Any) -> Any:
    """A capture's argument reference: `argN`, or a keyword form `{keyword: name}` /
    `{arg: N, keyword: name}` (design 2026-11-06-reading-decorators §3a); None for anything
    else, `{bean_via: argN}` among them."""
    return argument_reference(value, spelled=True)


def root_method(root: dict[str, Any], catalog: Catalog, where: str) -> str:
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


def validated_root_metadata(
    root: dict[str, Any], catalog: Catalog, method: str
) -> tuple[tuple[str, str], ...]:
    """A root's `metadata_from` entries as `(keyword, kind)`, checked."""
    declared = root.get("metadata_from", [])
    if not isinstance(declared, list) or not all(
        isinstance(entry, dict)
        and set(entry) == {"keyword", "kind"}
        and all(isinstance(value, str) and value for value in entry.values())
        for entry in declared
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{method}`'s `metadata_from` is "
            f"`[{{keyword: name, kind: word}}]`, got {declared!r}"
        )
    return tuple((entry["keyword"], entry["kind"]) for entry in declared)
