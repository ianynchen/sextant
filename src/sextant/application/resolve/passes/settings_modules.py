"""A settings module is a source of configuration (ruling R3 of 2026-11-25, design note
approved 2026-11-25): the config-model source form `{from_module_holding: <catalog word>}`.

Each module that holds the setting a catalog names with that word (`matches.root_setting`,
Django's `ROOT_URLCONF`) is a source, and its module name is the environment, as a profile
file's name is on the JVM. A module holds a name it writes, and a name a `from m import *`
gives it (the scanner writes that binding as a field write, as an import of one variable).
Each name the module holds is a key: one `resolved_config` row per name per settings module
(where the source says `key_names: upper_case`, per upper-case name, the framework's own rule),
and, as for a profile, an `external` row where another settings module holds a name this
one does not. A dict is one key per entry, `K.a.b`, as a map in a YAML file is (design
2026-12-21 §6 D7). Nothing here names a framework: the word and the setting are catalog data.

**The value is the value walk's**, read at the module's own name: a written literal is its
text, a read of the process environment its expression (`${KEY:-default}`), which is the
repository's statement and never the deployed value (deployment decides). A name with no one
value keeps a reason from the general list and a detail for a person: several values (a
list, a write under a test), a class or function reference, and a name written with no
value (`None`, an empty list) are `not_readable`.

**Cost (§8.7).** Only for a module whose config model declares the form and whose catalogs
name a setting some module holds: one pass over `field_writes`, and one walk per name held
(measured 2026-11-25: zulip 608 names, 893 computes, 0.01 s; weblate 620 names, 1,274
computes, 0.02 s), on the index the engines share."""

import json
from collections.abc import Sequence
from itertools import takewhile

from sextant.application.resolve.base.run import After, Pass, Resolve
from sextant.application.resolve.base.value_index import (
    ABSENT,
    EXPRESSION,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    ValueIndex,
)
from sextant.application.resolve.rules.config import (
    FROM_MODULE,
    KEY_NAMES,
    config_model_of,
    not_set,
)
from sextant.application.resolve.rules.registration_conditions import (
    NOT_EVALUATED,
    TEST,
    UNCONDITIONAL,
    Conditions,
    Conjunction,
    conditions_of,
)
from sextant.application.resolve.rules.settings_sources import settings_sources
from sextant.application.resolve.values import (
    EXTERNAL,
    NOT_READABLE,
    Path,
    Tests,
    resolve_positions_on_paths,
    shared_index,
)
from sextant.application.resolve.values.statements import StatedReturns


def record_module_config(resolve: Resolve) -> None:
    """Adds the `resolved_config` rows of every settings module (the module docstring).
    Runs after `resolve_config`, which empties the table, and after the call edges are
    drawn, which the walk reads."""
    workspace = resolve.workspace
    sources = settings_sources(resolve)
    if not sources:
        return
    index = shared_index(resolve)
    paths = {
        str(row["document_id"]): str(row["relative_path"]) for row in workspace.query("documents")
    }
    # `key_names: upper_case`: a name the framework does not take as a setting is no key.
    upper = any(
        FROM_MODULE in source and KEY_NAMES in source
        for source in config_model_of(resolve.catalogs).get("sources", [])
    )
    keys = sorted(
        {name for source in sources for name in source.held if name.isupper() or not upper}
    )
    # The tests the module's writes run under, read once (`conditions_of`): a value read
    # through a write under a test not decided exists where that test goes its way.
    conditions = conditions_of(workspace, Tests(index))
    rows: list[dict[str, object]] = []
    existence: list[dict[str, object]] = []
    for source in sources:
        environment = source.environment
        for key in keys:
            if key not in source.held:
                rows.append(_row(key, environment, None, None, EXTERNAL, not_set(key)))
                continue
            symbol, _, document = source.held[key]
            site = source.read_of(key)
            reached = [
                (path, answers[key])
                for path, answers in resolve_positions_on_paths(
                    index, {key: (site, 0)}, entries=True
                )
            ]
            # Every write of the list unpacks the name itself (`K = K + [...]` on a list a
            # star import gives): the walk reads the added members alone, at no known place.
            lists = [
                entry.get("elements") or []
                for _, entry in index.writes.constants.get(symbol, ())
                if entry.get("kind") == "array"
            ]
            spread = bool(lists) and all(
                any(e.get("keyword") and e.get("symbol") == symbol for e in elements)
                for elements in lists
            )
            entries = _entries(key, reached)
            if entries:
                # Each entry has its own writes, and so its own tests.
                stated = {}
                for name, read in entries.items():
                    stated[name] = _stated(name, [answer for _, answer in read])
                    if stated[name][1] is None:
                        stated[name] = _with_default(name, stated[name], read, index)
                    under = _existence(environment, [path for path, _ in read], conditions)
                    existence += [{"key": name, **entry} for entry in under]
            else:
                stated = _keys(key, reached, spread)
                if list(stated) == [key] and stated[key][1] is None:
                    stated[key] = _with_default(key, stated[key], reached, index)
                # Every key of the name, read or not: its writes run under the same tests.
                under = _existence(environment, [path for path, _ in reached], conditions)
                existence += [{"key": name, **entry} for name in stated for entry in under]
            for name, (value, reason, detail) in stated.items():
                rows.append(_row(name, environment, value, paths.get(document), reason, detail))
    workspace.derive("resolved_config_insert", rows=rows)
    if existence:
        workspace.derive("config_existence_insert", rows=existence)


def _existence(
    environment: str, paths: Sequence[Path], conditions: Conditions
) -> list[dict[str, object]]:
    """The `config_existence` entries of one name, for each of its keys: where the writes its
    paths read the value through run, OR-ed across the paths, as a registered row's are
    (`existence_rows`). The writes alone (`Path.writes_under`): a `return` under a test in a
    helper changes the value, not whether the key is written. Nothing where one path read
    it under no test. A test of the code: not evaluated."""
    found: set[Conjunction] = set()
    for path in paths:
        read = path.writes_under(), path.calls_into()
        # The value was read on this path, so a test decided against it here (one the walk
        # leaves open, OI-563) is shown as the open test: never as no test at all.
        found |= conditions.of_sites(*read, on=path) or conditions.undecided().of_sites(*read)
    if not found or () in found or frozenset(found) == UNCONDITIONAL:
        return []
    # Written in both arms of one test (`if T: K = a` / `else: K = b`): always written.
    if any(
        len(one) == 1 and ((*one[0][:2], not one[0][2], *one[0][3:]),) in found for one in found
    ):
        return []
    return [
        {
            "environment": environment,
            "route": route,
            "position": position,
            "via": guard[0],
            "kind": TEST,
            "expression": json.dumps(
                {"holds": guard[2], "reads": list(guard[3]), "test": guard[1]}, sort_keys=True
            ),
            "holds": "unresolved",
            "resolution": "unresolved",
            "evidence": f"{NOT_EVALUATED}`{guard[1]}`",
        }
        for route, conjunction in enumerate(sorted(found))
        for position, guard in enumerate(conjunction)
    ]


# The hole the walk leaves in a text where a part was not read, and its name in a row.
_HOLE = "{}"
_NOT_READ = "<not read>"
_Stated = tuple[str | None, str | None, str | None]


def _entries(
    key: str, reached: Sequence[tuple[Path, Answer]]
) -> dict[str, list[tuple[Path, Answer]]]:
    """What was read of each key of a dict: `K.a.b`, `K.a[0]` for a list in it, the form a YAML
    map has. A list member not read is its list's. Empty where `key` holds no dict, or one
    write of it gives something else."""
    found: dict[str, list[tuple[Path, Answer]]] = {}
    for path, answer in reached:
        place = path.place()
        if not place and answer.kind == ABSENT:
            continue  # `K = {}`, its entries stored later
        if not place or not isinstance(place[0], str):
            return {}
        name = key
        for part in takewhile(lambda part: part is not None, place):
            name += f".{part}" if isinstance(part, str) else f"[{part}]"
        found.setdefault(name, []).append((path, answer))
    # `K = {"a": {}}`, then `K["a"]["b"] = v`: the entries of `K.a` say what it holds.
    return {
        name: read
        for name, read in found.items()
        if any(answer.kind != ABSENT for _, answer in read)
        or not any(other.startswith(f"{name}.") for other in found)
    }


def _keys(key: str, reached: Sequence[tuple[Path, Answer]], spread: bool) -> dict[str, _Stated]:
    """The keys of one name, each with its `_stated`. A written list is one key per member,
    `K[0]`, `K[0][1]`, the form a YAML list has (ruled 2026-11-25, Q4 part 2); where a member
    was not read, the read members and `K` itself with that member's reason. A list a write
    under a test changes, or one every write of adds to (`spread`), has no one
    membership: the name alone, with its reason."""
    if spread:
        detail = f"{key} adds to a list this module does not write: its members were not read"
        return {key: (None, NOT_READABLE, detail)}
    members = [path.members() for path, _ in reached]
    # One list written under a test (`if T: K = ['a']`) is one membership, under that test
    # (`config_existence`); a list one write under a test changes has none.
    if not all(members) or len({path.written_under() for path, _ in reached}) > 1:
        return {key: _stated(key, [answer for _, answer in reached])}
    by_member: dict[str, list[Answer]] = {}
    unread: Answer | None = None
    for member, (_, answer) in zip(members, reached, strict=True):
        if member is None or None in member:
            unread = unread or answer
        else:
            by_member.setdefault(key + "".join(f"[{i}]" for i in member), []).append(answer)
    keys = {name: _stated(name, answers) for name, answers in by_member.items()}
    if unread is not None:
        keys[key] = (None, unread.reason or NOT_READABLE, f"a member of {key} was not read")
    return keys


def _stated(key: str, answers: Sequence[Answer]) -> _Stated:
    """`(value, reason, detail)` of one name: its one value as text, or why it has none."""
    distinct = list(dict.fromkeys(answers))
    if len(distinct) != 1:
        detail = (
            f"{key} has {len(distinct)} values in this module (a list, or a write under a "
            f"test): not one value"
        )
        return None, NOT_READABLE, detail
    answer = distinct[0]
    if answer.kind == UNRESOLVED:
        return None, answer.reason, f"the value written to {key} was not read"
    if answer.kind == ABSENT:
        return None, NOT_READABLE, f"{key} is written with no value (`None` or empty)"
    if (
        answer.inexact
        or answer.narrowed
        or (answer.kind == LITERAL and answer.literal_kind == SYMBOL)
    ):
        return None, NOT_READABLE, f"the value written to {key} is not one written text"
    if answer.kind not in (LITERAL, EXPRESSION):
        return None, NOT_READABLE, f"the value written to {key} was not read"
    if answer.kind == EXPRESSION and _HOLE in str(answer.value):
        # A `partial` row: the text the code states, the part not read named.
        detail = f"a part of the value written to {key} was not read"
        return str(answer.value).replace(_HOLE, _NOT_READ), NOT_READABLE, detail
    return str(answer.value), None, None


# The default of an environment read the walk did not read, named in the row.
_DEFAULT = "<default>"


def _with_default(
    key: str,
    stated: _Stated,
    reached: Sequence[tuple[Path, Answer]],
    index: ValueIndex,
) -> _Stated:
    """`stated`, the one value of `key`, with the default of the environment read it is where
    the expression does not state one (`Answer.default_at`; ruled 2026-11-27: the row read
    `${KEY}`, as a key the deployment must set). `None` and a written list of literals are
    said as written; any other default is read by the walk (another read nests,
    `${A:-${B:-5}}`); one not read is the hole `<default>` on a `partial` row."""
    at = reached[0][1].default_at
    marks = index.code.fold(StatedReturns).placeholders
    value = str(stated[0])
    if at is None or marks is None or not value.endswith(marks["close"]):
        return stated
    site = index.calls.sites.get((at[0], at[1]))
    written = None if site is None else (site["arguments"] or [])[at[2]]
    text: str | None = None
    if written is not None and written.get("kind") == "null":
        text = "None"
    elif written is not None and written.get("kind") == "array":
        elements = written.get("elements") or []
        if all(e.get("kind") in ("string", "number", "boolean") for e in elements):
            text = json.dumps([e.get("value") for e in elements])
    elif site is not None:
        answers = list(
            dict.fromkeys(
                found[key] for _, found in resolve_positions_on_paths(index, {key: (site, at[2])})
            )
        )
        if len(answers) == 1:
            read = _stated(key, answers)
            text = read[0] if read[1] is None else "None" if answers[0].kind == ABSENT else None
            if text == value:
                # `K = read("K", K)`: the default is what the name held before, and the
                # walk reads the name as this write. Not read.
                text = None
    close = marks["close"]
    joined = value[: -len(close)] + marks["default_separator"] + (text or _DEFAULT) + close
    if text is not None:
        return joined, None, None
    return joined, NOT_READABLE, f"the default of {key} was not read"


def _row(
    key: str,
    environment: str,
    value: str | None,
    source: str | None,
    reason: str | None,
    detail: str | None,
) -> dict[str, object]:
    return {
        "key": key,
        "value": value,
        "source": source if value is not None or reason != EXTERNAL else None,
        "environment": environment,
        "unresolved_reason": reason,
        "unresolved_detail": detail,
    }


PASS = Pass(
    "record_module_config",
    record_module_config,
    after=(
        After(
            "resolve_config",
            "its rows join the ones the files gave in `resolved_config`, which that pass empties",
        ),
        After("bind_receivers", "the value walk reads a setting over the final edges"),
    ),
)
