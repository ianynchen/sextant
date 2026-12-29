"""Reads the producer identities a catalog declares."""

from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError
from sextant.domain.symbols import type_descriptor

# Spec 2026-09-22 §2a step 1. The keys a catalog already spells a producer's identity
# with, each hoisted into the shared table. `channel_via` and `url_via` name the producing
# call outright; the two WRAPPER keys name a TYPE and an argument of its constructor, so
# the method is `<init>` — the same three fields, one spelling along. Named here rather
# than inline because Task 10 deletes these keys and refuses them, and the deletion has to
# be able to find every one of them from the list that read them.
#
# **`record_wrappers` is the fourth, and the spec's §2a enumeration omitted it** (ruled
# 2026-09-23; the spec's own §0 row is amended). It is `{type, <name>_ctor_arg}`, the same
# shape as `call_wrappers`, and its three shipped occurrences are byte-identical entries
# for one producer — which is the duplication "declared once per producer" exists to end,
# so leaving it out would have skipped the hoist's clearest case. The undercount was
# already visible elsewhere in the spec: the migration table's "13 catalogs" for
# `single_call` only reaches 13 because it counts the three that declare this key.
_HOP_KEYS = ("channel_via", "url_via", "call_wrappers", "record_wrappers")


# The two of them whose entry names a type rather than a call.
_WRAPPER_KEYS = ("call_wrappers", "record_wrappers")


# A wrapper entry's position: `payload_ctor_arg: 0`, `channel_ctor_arg: 0` — the suffix is
# what distinguishes a constructor slot from an index into a type reference's own type
# arguments, which is what a bare `payload_arg` beside a `type` is everywhere else in the
# catalogs (`resolve/passes/shadow.py` measures both populations and says which is which).
_CTOR_ARG = "_ctor_arg"


def declared_method(declared: object, where: str) -> dict[str, Any]:
    """A `{type, method}` pair as a projected call site's own two columns: `{"owners": (…),
    "name": …}`.

    `type` may name one type, several, or none at all, and the three mean different things:

    * ONE — the ordinary case, and an exact match on the site's owner.
    * SEVERAL — one API reachable under two names. The servlet and reactive
      `RequestMappingHandlerMapping` are two unrelated classes carrying the same
      `setPathPrefixes`, and a reader that named one would silently skip the other stack
      (`catalog_symbols` takes scalar-or-list for the same reason, in the catalogs proper).
    * NONE — the owner is deliberately unconstrained, because the author's choice of static
      type is not what identifies the call. `Map#put` against `LinkedHashMap#put` is the
      case: javac emits whichever the variable was declared as, and what identifies a prefix
      entry is the MAP it writes into, not how the variable was spelled.

    The catalog writes types DOTTED, as every catalog does, and the conversion happens here:
    `type_descriptor` is the seam, and a `#` written into a catalog by hand is that seam
    skipped rather than applied
    (`tests/architecture/test_source_rules.py::test_catalogs_use_one_fqn_notation`).
    """
    if not isinstance(declared, dict) or not isinstance(declared.get("method"), str):
        raise CatalogError(
            f"loading server model {where} names a method as `{{type, method}}` with the type "
            f"dotted, got {declared!r}"
        )

    types = declared.get("type")
    named = [types] if isinstance(types, str) else types if isinstance(types, list) else []
    if types is not None and not (named and all(isinstance(one, str) for one in named)):
        raise CatalogError(
            f"loading server model {where} names `type` as one dotted type or a list of "
            f"them, got {types!r}"
        )
    return {
        "owners": tuple(type_descriptor(str(one)) for one in named),
        "name": str(declared["method"]),
    }


def identities_of(raw: dict[str, Any], path: Path) -> list[dict[str, Any]]:
    """One `value-models/` file's `identified_by` entries, shape-checked here (D02 §1f).

    `owner` is OPTIONAL (spec §5a): Go's `nats.Connect(url)` and Python's
    `boto3.client("sqs")` are free functions, and `domain/symbols.owner_of` already
    documents that an ownerless symbol is an answer here, never an exception. Requiring one
    would bake OO into a model the fact grammar does not have.

    `by` is REQUIRED, and it is the rule §7b names: `value-models/` becomes a dumping
    ground otherwise — entries accumulate because adding one is easy, and nobody measures
    whether the framework really identifies that value that way. Refused at the edge, as a
    SHAPE, the way every other catalog value is; that the path names a committed probe
    which states what it measured against is checked where it can be — over the SHIPPED
    files, in `tests/architecture/test_value_model_probe_rows.py`, exactly as a `measured:`
    row's `by` is. A repository's own catalog set (D02 §6) cites its own probes, which are
    not in this tree, so this layer checks that one is cited and never where it lives.
    """
    declared = raw.get("identified_by")
    if declared is None:
        return []
    if not isinstance(declared, list) or not declared:
        raise CatalogError(
            f"loading value model {path}: `identified_by` must be a non-empty list — a "
            f"value model that identifies nothing is not a model (D02 §1f)"
        )
    entries: list[dict[str, Any]] = []
    for entry in declared:
        if not isinstance(entry, dict):
            raise CatalogError(
                f"loading value model {path}: each `identified_by` entry is a mapping"
            )
        # `arg` OR `from_receiver`, never neither and never both. The second form says the
        # result stands for whatever the RECEIVER stands for, which is what a chain like
        # `getInstances(name).get(0).getUri()` needs and what a model built only out of
        # positions cannot say (`OI-142`). Refusing BOTH is not pedantry: an entry carrying
        # each would be two different claims about one call, and nothing downstream could
        # say which the author meant.
        has_arg, from_receiver = "arg" in entry, entry.get("from_receiver")
        if has_arg and from_receiver is not None:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares BOTH "
                f"`arg` and `from_receiver` — one says which of this call's own positions "
                f"carries the value, the other says it carries whatever its receiver does, "
                f"and an entry claiming each is two claims about one call"
            )
        if from_receiver is not None and from_receiver is not True:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares "
                f"`from_receiver: {from_receiver!r}` — the only value is `true`, because the "
                f"key is a claim and not a setting"
            )
        required = ("method", "by") if from_receiver else ("method", "arg", "by")
        missing = [key for key in required if key not in entry]
        if missing:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares no "
                f"{', '.join(missing)} — `owner` is optional (spec §5a: a free function is an "
                f"answer, not an error), `method` with either `arg` or `from_receiver` says "
                f"where the value comes from, and `by` is the probe row behind the claim (§7b)"
            )
        # WHAT KIND of thing the identity yields — a closed pair, so a typo is a refusal
        # rather than a silent `address`. Almost every entry yields a whole address and
        # says nothing; a service-discovery lookup yields only the AUTHORITY (who is being
        # called, with no scheme and no path), and nothing about the resolved STRING could
        # tell the two apart: `customers-service` and `/api/v1` both lack a scheme, and
        # reading either as the other publishes a wrong column at `resolved` (`OI-142`).
        yields = entry.get("yields")
        if yields is not None and yields not in ("address", "authority"):
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares "
                f"`yields: {yields!r}` — the only values are `address` (the default, a whole "
                f"URL) and `authority` (who is being called, with no scheme and no path)"
            )
        if not isinstance(entry["by"], str) or not entry["by"]:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares a `by` "
                f"that is not a probe document's path"
            )
        entries.append(_identity(entry, entry.get("owner")))
    return entries


def matching_keys(entry: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    """What makes one identity entry the same claim as another: everything it matches on.

    `by` is left out, and that is the whole point of the helper. It is PROVENANCE — where
    the claim was measured — not part of the claim, so a declared entry and the hoisted
    catalog spelling of the same producer are one entry and not two. Deduplicated the other
    way round, the shipped table would list that producer twice — once with its probe and
    once without — and a reader counting producers would count it twice.
    """
    return tuple(
        sorted(
            (key, tuple(sorted(value.items())) if isinstance(value, dict) else value)
            for key, value in entry.items()
            if key != "by"
        )
    )


def _identity(entry: dict[str, Any], owner: Any) -> dict[str, Any]:
    """One entry with its `owner` converted to the SCIP symbol form the facts carry
    (`domain/symbols.type_descriptor`), and every other key verbatim.

    Converted HERE rather than where the walk reads it for the reason the engines already
    convert a catalog's owners once at run start: the catalogs stay readable in their own
    dotted notation, the facts stay one grammar, and the comparison happens against a
    string that was built once. An entry with no `owner` keeps none.
    """
    if owner is None:
        return dict(entry)
    return {**entry, "owner": type_descriptor(owner)}


def hoisted(node: Any, path: Path, into: list[dict[str, Any]]) -> None:
    """Every hop declaration anywhere in one catalog document, as identity entries.

    Anywhere, because the three keys are not at one depth: `url_via` sits on a `fluent`
    root, a step and a terminal; `channel_via` on a `single_call` method row and on an
    `interface_implementation` entry; `call_wrappers` is a block of `matches`. A walk of the
    whole document reads all of them without this layer learning any style's shape — which
    is also what keeps it reading them after Task 10 has deleted the ones it can.
    """
    if isinstance(node, list):
        for entry in node:
            hoisted(entry, path, into)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key not in _HOP_KEYS:
            hoisted(value, path, into)
            continue
        if not isinstance(value, list):
            raise CatalogError(f"loading catalog {path}: `{key}` must be a list of entries")
        for entry in value:
            if not isinstance(entry, dict):
                raise CatalogError(f"loading catalog {path}: each `{key}` entry is a mapping")
            if key in _WRAPPER_KEYS:
                into.extend(_constructor_identities(entry, key, path))
            else:
                _check_class_arg(entry, key, path)
                into.append(_identity(entry, entry.get("owner")))


def _check_class_arg(entry: dict[str, Any], key: str, path: Path) -> None:
    """A `channel_via` entry's optional `class_arg` (spec 2026-11-05 §2): the argument of the
    same producing call holding the class literal of what the value (a key) addresses, read
    by the walk beside the value (`value_index.Answer.carried_class`). An argument index, and only
    on `channel_via`, the one hop key whose value a key is."""
    if "class_arg" not in entry:
        return
    class_arg = entry["class_arg"]
    if key != "channel_via" or not isinstance(class_arg, int) or isinstance(class_arg, bool):
        raise CatalogError(
            f"loading catalog {path}: a `{key}` entry declares `class_arg: {class_arg!r}`; "
            f"`class_arg` is an argument index, on a `channel_via` entry only"
        )
    if class_arg == entry.get("arg"):
        raise CatalogError(
            f"loading catalog {path}: a `{key}` entry reads argument {class_arg} as both the "
            f"value and its class"
        )


# `made_by`'s keys (D02 §2's `annotation_driven`, Android outbound spec M8). This load check is
# the one rule for the word and its keys; only the steps' own shape is checked where the word is
# read (`resolve/shapes/made_by.py`).
_MADE_BY_KEYS = frozenset({"owner", "method", "class_arg", "steps"})


def check_made_by(raw: dict[str, Any], path: Path) -> None:
    """`matches.made_by` (Android outbound spec M8), refused at load anywhere but an outbound
    `annotation_driven` catalog: the word says where an annotation-declared CLIENT gets its
    server address, and on any other catalog it would load and be read by nothing. Its keys
    are the four the word has, `owner` and `method` names, `class_arg` an argument index as on
    `channel_via`."""
    matches = raw.get("matches")
    if not isinstance(matches, dict) or "made_by" not in matches:
        return
    if raw.get("style") != "annotation_driven" or raw.get("direction") != "outbound":
        raise CatalogError(
            f"loading catalog {path}: `made_by` is a word of an outbound `annotation_driven` "
            f"catalog only: it says where an annotation-declared client gets its server address"
        )
    declared = matches["made_by"]
    if not isinstance(declared, dict) or set(declared) != _MADE_BY_KEYS:
        raise CatalogError(
            f"loading catalog {path}: `made_by` declares {sorted(_MADE_BY_KEYS)} exactly, "
            f"got {declared!r}"
        )
    for key in ("owner", "method"):
        if not isinstance(declared[key], str) or not declared[key]:
            raise CatalogError(
                f"loading catalog {path}: `made_by`'s `{key}` must be a name, got {declared[key]!r}"
            )
    class_arg = declared["class_arg"]
    if not isinstance(class_arg, int) or isinstance(class_arg, bool) or class_arg < 0:
        raise CatalogError(
            f"loading catalog {path}: `made_by`'s `class_arg` is an argument index, "
            f"got {class_arg!r}"
        )


def _constructor_identities(entry: dict[str, Any], key: str, path: Path) -> list[dict[str, Any]]:
    """A wrapper entry as identity entries — one per `<name>_ctor_arg` it declares.

    The producer is the wrapper type's constructor, so the owner is that type and the
    method is `<init>`: `{type: HttpEntity, payload_ctor_arg: 0}` says `new HttpEntity(x)`
    stands for `x`, which is what `{owner, method, arg}` says in the other two keys.

    ONE ENTRY PER POSITION, not one per wrapper, and the shipped `record_wrappers` blocks
    are why: each declares `channel_ctor_arg` and `payload_ctor_arg` on one constructor,
    which is two claims about two arguments of the same producer. `last` is carried
    verbatim, as `all_strings` is — a rule resolved per site, never an index this layer
    could evaluate. Sorted by key name so an entry declaring two positions hoists in one
    order on every run.

    **EACH CARRIES ITS ROLE, and the role is read off the key's own prefix.** Two
    positions of one constructor are not interchangeable — one is the destination and one
    is the payload — and a pair of role-free entries cannot say which is which. The
    prefix before `_ctor_arg` already IS the role in every shipped spelling, so no
    vocabulary is invented here, no framework is named, and a wrapper that one day
    declares a third role works without touching this function. It matters because Task 10
    deletes these blocks: after that, the table is the only record of the pairing, and a
    table with no field for it would lose the distinction at exactly the moment the
    declaration that carried it goes.

    **The `_via` keys deliberately get NO role**, and the difference is not an omission.
    A `channel_via`/`url_via` entry names ONE position, and the consuming row already
    declares what that position means — the loader refuses a `channel_via` without a
    `channel_arg`/`url_arg` beside it, and Task 10 deletes the `_via` entry while leaving
    that meaning where it is. Stamping a role on those entries would also put the
    CONSUMER's meaning on the PRODUCER, which §1e forbids in as many words: one shipped
    producer's argument 0 is read as an address by two catalogs and as a destination by
    three, so a role there would split one producer into two entries and make the
    once-per-producer declaration impossible to write.

    `descriptor` is carried through where the entry declares one (CP-34): it is the only
    thing that tells two constructors of one type apart, so dropping it would merge
    measured overloads that disagree about where the payload is.
    """
    wrapper = entry.get("type")
    positions = sorted(name for name in entry if str(name).endswith(_CTOR_ARG))
    if not isinstance(wrapper, str) or not positions:
        raise CatalogError(
            f"loading catalog {path}: a `{key}` entry names a `type` and at least one "
            f"`<name>{_CTOR_ARG}` — got {entry!r}"
        )
    declared = (
        {"descriptor": entry["descriptor"]} if isinstance(entry.get("descriptor"), str) else {}
    )
    return [
        {
            "owner": type_descriptor(wrapper),
            "method": "<init>",
            **declared,
            "role": str(position)[: -len(_CTOR_ARG)],
            "arg": entry[position],
        }
        for position in positions
    ]
