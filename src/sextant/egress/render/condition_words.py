"""Says a bean or endpoint condition in words."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.resolve.passes.bean_conditions import INHERITED, NO_HEIR
from sextant.application.resolve.passes.presence_verdicts import COMPETITORS
from sextant.application.resolve.rules.condition_evidence import redact_condition_evidence
from sextant.application.resolve.rules.condition_types import PRESENCE
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor, is_type_descriptor
from sextant.egress.render.document_model import (
    DetailEntry,
    MachineTable,
    code_run,
    runs_of,
    text_run,
)
from sextant.egress.render.section import Document
from sextant.egress.render.viewmodel import simple_name
from sextant.egress.render.wire_cells import short_handler


@dataclass(frozen=True)
class BeanConditions:
    """The ONE index every section reads its conditions from (spec 2026-10-22-conditional-
    beans §3): `bean_conditions` grouped by bean and registration route (`via`, None for the
    scanned class), `bean_presence` grouped by bean, and the bean each code symbol belongs to.
    All are read once. An endpoint in either direction, a scheduled job and an error handler
    each find their bean in `symbol_beans` — the workspace's one rule, which the
    `endpoint_conditions` view reads too (own symbol first, then owner class) — and state what
    is here, so no kind, and not this renderer, has a copy of the logic. An endpoint row
    names the class SERVING it (`served_by`, ruling 8), and that class stands in for the
    owner class exactly as the view's second arm has it: a row a controller inherits runs
    its base's method and exists where the controller's bean does."""

    routes: dict[str, dict[str | None, list[Mapping[str, object]]]]
    presence: dict[str, list[Mapping[str, object]]]
    beans: dict[str, str]


def bean_conditions(document: Document) -> BeanConditions:
    """The index, each presence verdict's evidence masked by the document's redactor as it is
    read (`masked_evidence`). Read through `Document.kept`, so it is built once."""
    routes: dict[str, dict[str | None, list[Mapping[str, object]]]] = {}
    for row in document.rows["bean_conditions"]:
        routes.setdefault(str(row["bean"]), {}).setdefault(_opt(row.get("via")), []).append(row)
    presence: dict[str, list[Mapping[str, object]]] = {}
    for row in document.rows["bean_presence"]:
        presence.setdefault(str(row["bean"]), []).append(masked_evidence(row, document.redactor))
    beans = {str(row["symbol"]): str(row["bean"]) for row in document.rows["symbol_beans"]}
    return BeanConditions(routes, presence, beans)


def _bean_of(symbol: str, index: BeanConditions, served_by: str | None) -> str | None:
    """`endpoint_conditions`' rule, read off the same index: the symbol's own bean where the
    symbol is one, else the serving class where the row names one (a bean only if it has
    conditions rows, as the view joins it), else the owner class `symbol_beans` gives."""
    own = index.beans.get(symbol)
    if own == symbol or served_by is None:
        return own
    return served_by if served_by in index.routes else None


def _opt(value: object) -> str | None:
    return None if value is None else str(value)


def masked_evidence(row: Mapping[str, object], redactor: Redactor) -> Mapping[str, object]:
    """A `bean_presence` or `candidate_presence` row, whose evidence the document states as a
    reason, with that evidence masked by this exit's redactor — the module's own rules —
    through the one owner of the evidence's format: a value a property condition quotes is
    masked by its key (`redact_condition_evidence`)."""
    evidence = row.get("evidence")
    if evidence is None:
        return row
    return {**row, "evidence": redact_condition_evidence(redactor, str(evidence))}


def condition_entries(
    symbol: object, index: BeanConditions, served_by: object = None
) -> list[DetailEntry]:
    """The VERBOSE rendering of a bean's conditions (spec 2026-10-21-conditional-controllers
    §2, ruling 1 of 2026-10-22; spec 2026-10-22-conditional-beans §3): the stored form is the
    tables a machine reads; the document says the same thing in words, two lines — where the
    bean's registration says it exists, and where it EXISTS among the environments this
    module resolves (from `bean_presence` alone: two exclusive factories each hold somewhere,
    and read as one list of conditions the bean would exist nowhere). A bean registered one
    way states its conditions on one line, joined by "and"; one registered several ways
    ("Exists when any of these registers it") spells each route. Absent on an unconditional
    row, which is almost every row.
    """
    if symbol is None:
        return []
    bean = _bean_of(str(symbol), index, None if served_by is None else str(served_by))
    if bean is None or bean not in index.routes:
        return []
    routes = index.routes[bean]
    if not any(
        row["kind"] is not None or row["bean_kind"] == INHERITED
        for rows in routes.values()
        for row in rows
    ):
        return []
    if len(routes) == 1:
        [rows] = routes.values()
        first = DetailEntry(text_run("Exists only when"), runs_of(_route_words(rows)), None)
    else:
        table = MachineTable(
            ("Registered by", "Registers it when"),
            tuple(
                (code_run(_route_label(via, bean)), runs_of(_route_words(rows)))
                for via, rows in routes.items()
            ),
        )
        first = DetailEntry(text_run("Exists when any of these registers it"), None, table)
    verdict = _presence_verdict(index.presence.get(bean, []))
    return [first, DetailEntry(text_run("Of this module's environments"), runs_of(verdict), None)]


def existence_entries(
    rows: Sequence[Mapping[str, object]],
    redactor: Redactor,
    decided_by: Sequence[Mapping[str, object]] | None = None,
) -> list[DetailEntry]:
    """Where a registered row exists when the calls registering it run only under tests the
    analysis does not decide (`endpoint_existence`, OI-368): the two lines a conditional bean's
    row gets — the tests, then the verdict among the module's environments, every one of them
    "not evaluated". Each alternative is its tests joined by "and"; several are joined by
    "or". Empty for a row registered under no test, which is almost every row.

    `decided_by` is every condition of the row where `rows` leaves one out that the document
    states elsewhere (`shared_root_condition`): the words are of `rows`, the verdict of all,
    so a row whose root does not hold in an environment never reads as existing there."""
    if not rows:
        return []
    routes: dict[int, dict[str, None]] = {}
    for row in sorted(rows, key=lambda r: (int(str(r["route"])), int(str(r["position"])))):
        expression = json.loads(str(row["expression"]))
        if expression.get("having_value") is not None:
            # A condition on the value of a key (the routes of a root, ruling R3 of
            # 2026-11-25): the property condition's own words.
            said = _condition_words("property", redactor.redact_text(str(row["expression"])))
        else:
            test = redactor.redact_text(str(expression["test"]))
            said = f"the code's test `{test}` is {'true' if expression['holds'] else 'false'}"
        routes.setdefault(int(str(row["route"])), {})[said] = None
    # Alternatives in their numbered order, each one's tests outermost first (`position`).
    spelled = [" and ".join(tests) for _, tests in sorted(routes.items())]
    words = spelled[0] if len(spelled) == 1 else " or ".join(f"({one})" for one in spelled)
    per_environment: dict[str, set[str]] = {}
    # Each environment's verdicts, per alternative: a test on a setting is decided in an
    # environment whose settings module fixes the key (ruling R3 of 2026-11-25).
    decided: dict[str, dict[int, set[str]]] = {}
    for row in rows:
        evidence = redact_condition_evidence(redactor, str(row["evidence"]))
        per_environment.setdefault(str(row["environment"]), set()).add(evidence)
    for row in decided_by or rows:
        decided.setdefault(str(row["environment"]), {}).setdefault(
            int(str(row["route"])), set()
        ).add(str(row["holds"]))
    # The row exists where every test of one alternative holds, and nowhere where one test
    # of each fails; else the environment is not evaluated.
    holds = {
        environment: "true"
        if any(verdicts == {"true"} for verdicts in by_route.values())
        else "false"
        if all("false" in verdicts for verdicts in by_route.values())
        else "unresolved"
        for environment, by_route in decided.items()
    }
    verdict = _presence_verdict(
        [
            {
                "environment": environment,
                "holds": holds[environment],
                "evidence": "; ".join(sorted(why)),
            }
            for environment, why in sorted(per_environment.items())
        ]
    )
    open_somewhere = "unresolved" in holds.values()
    return [
        DetailEntry(
            text_run("Exists only when"),
            runs_of(f"{words}, not evaluated" if open_somewhere else words),
            None,
        ),
        DetailEntry(text_run("Of this module's environments"), runs_of(verdict), None),
    ]


def shared_root_condition(
    inbound: Sequence[Mapping[str, object]], existence: Mapping[object, list[Mapping[str, object]]]
) -> tuple[str | None, dict[object, list[Mapping[str, object]]]]:
    """The condition on the value of one key that the most rows have in every alternative
    (the routes of a Django root), and for each such row the conditions it has besides. The
    document states the shared condition one time (ruled 2026-11-25, Q3); the data has it
    on every row. None where fewer than two rows share one."""
    # By the condition and what each environment says of it: the rows of one group agree on
    # both, so the one statement is true of each.
    members: dict[tuple[str, tuple[tuple[str, str, str], ...]], list[object]] = {}
    for endpoint in inbound:
        rows = existence.get(endpoint.get("row_id"), [])
        routes: dict[object, set[str]] = {}
        for row in rows:
            routes.setdefault(row["route"], set()).add(str(row["expression"]))
        for expression in sorted(set.intersection(*routes.values())) if routes else ():
            if json.loads(expression).get("having_value") is not None:
                said = sorted(
                    {
                        (str(row["environment"]), str(row["holds"]), str(row["evidence"]))
                        for row in rows
                        if str(row["expression"]) == expression
                    }
                )
                members.setdefault((expression, tuple(said)), []).append(endpoint.get("row_id"))
    group = max(members, key=lambda one: (len(members[one]), one), default=None)
    if group is None or len(members[group]) < 2:
        return None, {}
    shared = group[0]
    besides: dict[object, list[Mapping[str, object]]] = {}
    for row_id in members[group]:
        rest = [row for row in existence[row_id] if str(row["expression"]) != shared]
        # An alternative with the shared condition alone: the row needs nothing more.
        whole = {row["route"] for row in existence[row_id]} == {row["route"] for row in rest}
        besides[row_id] = rest if whole else []
    return shared, besides


def _route_label(via: str | None, bean: str) -> str:
    """A registration route as a reader names it: the factory method, or the scanned class —
    the bean's own, or, for an inherited body, the heir class whose route it runs on."""
    if via is None:
        return simple_name(bare_descriptor(bean))
    if is_type_descriptor(bare_descriptor(via)):
        return simple_name(bare_descriptor(via))
    return short_handler(bare_descriptor(via))


def _route_words(rows: Sequence[Mapping[str, object]]) -> str:
    """One route's conditions, joined by "and"; an unconditional route is "always", and a
    class merely constructed outside any factory is not decided (which bean's code path runs
    it is not known)."""
    if any(str(row["bean_kind"]) == "constructed" for row in rows):
        return "constructed outside any bean factory — not decided"
    if any(str(row["bean_kind"]) == INHERITED for row in rows):
        return f"{NO_HEIR} — not decided"
    # One condition is one (kind, expression); its rows are its environments.
    conditions: dict[tuple[str, str], list[Mapping[str, object]]] = {}
    for row in rows:
        if row["kind"] is not None:
            conditions.setdefault((str(row["kind"]), str(row["expression"])), []).append(row)
    if not conditions:
        return "always"
    return " and ".join(
        _condition_words(kind, expression, per_environment)
        for (kind, expression), per_environment in conditions.items()
    )


def _presence_verdict(rows: Sequence[Mapping[str, object]]) -> str:
    """Where a bean exists among the module's environments, from its `bean_presence` rows —
    an environment left open saying why, in words (`reason_words`)."""
    holds = sorted(str(r["environment"]) for r in rows if str(r["holds"]) == "true")
    fails = sorted(str(r["environment"]) for r in rows if str(r["holds"]) == "false")
    unread = sorted(str(r["environment"]) for r in rows if str(r["holds"]) == "unresolved")
    # The open environments grouped by what left them open, in environment order.
    why: dict[str, list[str]] = {}
    for row in sorted(rows, key=lambda r: str(r["environment"])):
        if str(row["holds"]) == "unresolved":
            why.setdefault(reason_words(row.get("evidence")) or "", []).append(
                str(row["environment"])
            )
    total = len(rows)
    if unread and len(unread) == total:
        verdict = f"not evaluated by this analysis in any of the {total} environments"
        if len(why) == 1:
            [reason] = why
            return verdict + (f" — {reason}" if reason else "")
        return verdict + "".join(
            f"; in {', '.join(f'`{e}`' for e in environments)}" + (f" — {reason}" if reason else "")
            for reason, environments in why.items()
        )
    verdict = f"holds in {len(holds)} of {total} environments"
    if fails:
        verdict += " — not in " + ", ".join(f"`{e}`" for e in fails)
    for reason, environments in why.items():
        verdict += "; not evaluated in " + ", ".join(f"`{e}`" for e in environments)
        verdict += f" — {reason}" if reason else ""
    return verdict


def reason_words(evidence: object) -> str | None:
    """What left a verdict open, in words, from the evidence a `bean_presence` (or
    `candidate_presence`) row carries — None where it names nothing (`compiler`). The JSON a
    reason quotes is spelled as the document spells it elsewhere: an annotation by its name, a
    property by its keys, a profile expression by its text; a presence verdict's competitor
    list (after `COMPETITORS`) is left to the line that names the competitors."""
    text = str(evidence or "")
    if not text or text == "compiler":
        return None
    decoder = json.JSONDecoder()
    words: list[str] = []
    at = 0
    while at < len(text):
        if text.startswith(COMPETITORS, at):
            try:
                _, at = decoder.raw_decode(text, at + len(COMPETITORS))
                continue
            except ValueError:
                pass
        if text[at] == "{":
            try:
                value, end = decoder.raw_decode(text, at)
            except ValueError:
                value, end = None, at
            if isinstance(value, dict):
                words.append(_json_words(value))
                at = end
                continue
        words.append(text[at])
        at += 1
    return "".join(words) or None


def _json_words(value: Mapping[str, Any]) -> str:
    """One structured expression a reason quotes, as the document names it."""
    if "annotation" in value:
        return f"`@{simple_name(bare_descriptor(str(value['annotation'])))}`"
    if "keys" in value:
        return ", ".join(f"`{key}`" for key in value["keys"])
    if "expressions" in value:
        return ", ".join(f"`{expression}`" for expression in value["expressions"])
    return f"`{json.dumps(value, sort_keys=True)}`"


def _condition_words(kind: str, expression: str, rows: Sequence[Mapping[str, object]] = ()) -> str:
    """The condition in words, from its structured expression. `rows` are its per-environment
    rows, which a bean-presence condition reads its competitors from."""
    try:
        parsed = json.loads(expression)
    except ValueError:
        return expression
    if kind == "profile":
        listed = ", ".join(f"`{e}`" for e in parsed.get("expressions", []))
        return f"the active profile matches one of: {listed}"
    if kind == "property":
        keys = ", ".join(f"`{k}`" for k in parsed.get("keys", []))
        having = parsed.get("having_value") or ""
        value = f"is `{having}`" if having else "is set and not `false`"
        missing = " (or is absent)" if parsed.get("match_if_missing") else ""
        return f"the configuration key {keys} {value}{missing}"
    if kind == PRESENCE:
        return _presence_words(parsed, rows)
    # `other`: the annotation as the code spells it, with its arguments verbatim — named,
    # never evaluated (spec §4: code, not configuration).
    symbol = str(parsed.get("annotation", expression))
    name = simple_name(symbol)
    args = parsed.get("args") or {}
    spelled = f"@{name}({json.dumps(args, sort_keys=True)})" if args else f"@{name}"
    return f"`{spelled}` holds — a condition this analysis does not evaluate"


def _presence_words(parsed: Mapping[str, Any], rows: Sequence[Mapping[str, object]]) -> str:
    """A bean-presence condition (`@ConditionalOnMissingBean` / `@ConditionalOnBean`) in
    words, then who decided it: the verdict is the module's own beans only, so it says so
    (`partial`) and names the competitors the evidence lists (spec §2c)."""
    criteria = [
        *(f"type `{simple_name(bare_descriptor(t))}`" for t in parsed.get("types", [])),
        *(f"name `{n}`" for n in parsed.get("names", [])),
        *(f"annotation `{simple_name(bare_descriptor(a))}`" for a in parsed.get("annotations", [])),
    ]
    if not criteria:
        words = "a bean-presence condition naming no type, name or annotation this analysis reads"
    elif parsed.get("mode") == "missing":
        words = "no other bean of " + " or ".join(criteria) + " is registered"
    else:
        words = "a bean of " + " and ".join(criteria) + " is registered"
    partial = any(str(row["resolution"]) == "partial" for row in rows)
    words += (
        " — decided from this module's beans only (`partial`)"
        if partial
        else " — not decided from this module's beans (`unresolved`)"
    )
    competitors = _competitor_words(rows)
    if not competitors:
        return words
    # The lead-in names what the list is: the competitors are the module's OTHER beans the
    # condition's criteria match — of its type, where a type is all it names.
    only_types = not parsed.get("names") and not parsed.get("annotations")
    lead = "the other beans of that type" if only_types else "the other beans it matches"
    return f"{words}; {lead}: {competitors}"


def _competitor_words(rows: Sequence[Mapping[str, object]]) -> str:
    """The competitors a presence condition's evidence lists (a sorted JSON list after
    `COMPETITORS`), each with the environments it exists in — never the raw JSON. A competitor
    listed for only some environments says only those: the others were not decided by it."""
    environments = {str(row["environment"]) for row in rows}
    by_bean: dict[str, dict[str, str]] = {}
    notes: dict[str, str] = {}
    for row in rows:
        _, separator, listed = str(row["evidence"]).partition(COMPETITORS)
        if not separator:
            continue
        for entry in json.loads(listed):
            holds = by_bean.setdefault(str(entry["bean"]), {})
            environment = str(row["environment"])
            # A bean competing through several routes exists wherever any of them does.
            rank = {"true": 2, "unresolved": 1, "false": 0}
            if rank[str(entry["holds"])] >= rank.get(holds.get(environment, ""), -1):
                holds[environment] = str(entry["holds"])
            if entry.get("note"):
                notes.setdefault(str(entry["bean"]), str(entry["note"]))
    items = []
    for bean, holds in sorted(by_bean.items()):
        where = _where_words(holds, complete=set(holds) == environments)
        note = f"; {notes[bean]}" if bean in notes else ""
        items.append(f"`{simple_name(bare_descriptor(bean))}` ({where}{note})")
    return ", ".join(items)


def _where_words(holds: Mapping[str, str], complete: bool) -> str:
    """Where a competitor exists, from its per-environment verdicts."""
    present = sorted(e for e, h in holds.items() if h == "true")
    absent = sorted(e for e, h in holds.items() if h == "false")
    open_ = sorted(e for e, h in holds.items() if h == "unresolved")
    if complete and not present and not open_:
        return "not in any environment"
    if complete and not absent and not open_:
        return "in every environment"
    parts = []
    if present:
        parts.append("in " + ", ".join(f"`{e}`" for e in present))
    if absent:
        parts.append("not in " + ", ".join(f"`{e}`" for e in absent))
    if open_:
        parts.append("not decided in " + ", ".join(f"`{e}`" for e in open_))
    return "; ".join(parts)
