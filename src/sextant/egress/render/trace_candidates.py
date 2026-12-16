"""Builds the alternative-candidate entries of a trace step."""

from collections.abc import Mapping, Sequence
from typing import Any, cast, overload

from sextant.application.query.trace import Step, Trace
from sextant.application.resolve.passes.pipeline import ResolveReport
from sextant.domain.redaction import Redactor
from sextant.domain.symbols import bare_descriptor, owner_of
from sextant.egress.render.condition_words import masked_evidence, reason_words
from sextant.egress.render.document_model import DetailEntry, runs_of
from sextant.egress.render.trace_sequence import sequence_labels
from sextant.egress.render.viewmodel import simple_name
from sextant.egress.render.wire_cells import short_handler


def candidate_sites(
    report: ResolveReport, redactor: Redactor
) -> dict[tuple[str, int], list[Mapping[str, object]]]:
    """`candidate_presence` grouped by call site, `(caller, ordinal)` — read once, each row's
    evidence masked by `redactor` as it is read (`masked_evidence`)."""
    sites: dict[tuple[str, int], list[Mapping[str, object]]] = {}
    for row in report.candidate_presence:
        sites.setdefault((str(row["caller"]), cast(int, row["ordinal"])), []).append(
            masked_evidence(row, redactor)
        )
    return sites


# The key a framework-generated implementation is listed under in a site's candidates: it has
# no body of the module, so the interface bean it implements names it.
_PROXY_KEY = "proxy:"
# A candidate whose verdict rests on a bean-presence condition judged from the module's own
# beans (spec §2c) says so beside its name.
_PARTIAL_CANDIDATE = " (decided from this module's beans only)"


def candidate_entries(
    trace: Trace, candidates: Mapping[tuple[str, int], Sequence[Mapping[str, object]]]
) -> list[DetailEntry]:
    """Which candidates of each call site in this trace exist in each environment (spec
    2026-10-22-conditional-beans §3, second bullet; Task 7b fix ruling 1): the site and every
    candidate it may dispatch to, then one line per environment naming the candidates whose
    bean exists there, then the candidates not evaluated there and why. Stated, not decided —
    the step table and the diagram still show every candidate, and nothing is dropped.

    Read from `candidate_presence` alone, which lists a NARROWED site where at least one
    candidate is a conditional bean, and a site of any resolution where a framework-generated
    implementation of an interface bean answers it: a site with neither gets no lines and
    renders exactly as it did before. Environments whose lines would read the same share one."""
    entries: list[DetailEntry] = []
    stated: set[tuple[str, int]] = set()
    for step in trace.steps:
        site = (step.caller, step.ordinal)
        if site in stated or site not in candidates:
            continue
        stated.add(site)
        entries.extend(_site_entries(step, candidates[site]))
    return entries


def _site_entries(step: Step, rows: Sequence[Mapping[str, object]]) -> list[DetailEntry]:
    """One site's lines, from its `candidate_presence` rows. A row with no `callee` is the
    framework's own implementation of the interface bean it names (CP-46)."""
    owners = {
        str(row["callee"]): _candidate_owner(str(row["callee"]))
        for row in rows
        if row["callee"] is not None
    }
    # The diagram's own naming rule: a simple name, or the full type where two collide.
    labels = sequence_labels({owner: owner for owner in owners.values()})
    named = {callee: f"`{labels[owner]}`" for callee, owner in owners.items()}
    for row in rows:
        if row["callee"] is None:
            interface = simple_name(bare_descriptor(str(row["bean"])))
            named[_PROXY_KEY + str(row["bean"])] = (
                f"a framework-generated implementation of `{interface}`"
            )
    present: dict[str, list[str]] = {}
    unread: dict[str, list[tuple[str, str]]] = {}
    # Environments where a candidate the line leaves out was ruled out by the same kind of
    # verdict (`partial`): the line is then as hedged as one that names a `partial` candidate.
    ruled_out_partially: set[str] = set()
    for row in rows:
        environment = str(row["environment"])
        callee = row["callee"]
        label = named[str(callee) if callee is not None else _PROXY_KEY + str(row["bean"])]
        present.setdefault(environment, [])
        if str(row["holds"]) == "true":
            hedge = _PARTIAL_CANDIDATE if str(row["resolution"]) == "partial" else ""
            present[environment].append(f"{label}{hedge}")
        elif str(row["holds"]) == "unresolved":
            reason = reason_words(row.get("evidence")) or ""
            unread.setdefault(environment, []).append((label, reason))
        elif str(row["resolution"]) == "partial":
            ruled_out_partially.add(environment)
    target = step.target or ""
    entries = [
        DetailEntry(
            runs_of(
                f"`{short_handler(bare_descriptor(step.caller))}` calls "
                f"`{short_handler(target)}`, answered by one of"
            ),
            runs_of(", ".join(sorted(set(named.values())))),
            None,
        )
    ]
    # Every candidate exists in every environment, decided: the list above already says it, and
    # one line per environment would only repeat it (an unconditional Spring Data repository).
    if all(str(row["holds"]) == "true" and str(row["resolution"]) == "resolved" for row in rows):
        return entries
    shown = {
        environment: listed
        for environment, listed in present.items()
        if listed or environment not in unread
    }
    lines: list[tuple[list[str], str]] = []
    for hedged in (False, True):
        group = {e: listed for e, listed in shown.items() if (e in ruled_out_partially) == hedged}
        for environments, listed in _shared_lines(group):
            body = ", ".join(listed) if listed else "none of them"
            if hedged and _PARTIAL_CANDIDATE not in body:
                body += _PARTIAL_CANDIDATE
            lines.append((environments, body))
    # Environment order, by each line's first environment: the same order an unhedged-only
    # site always had.
    for environments, body in sorted(lines, key=lambda line: line[0][0]):
        entries.append(DetailEntry(runs_of(f"in {_spelled(environments)}"), runs_of(body), None))
    for environments, opened in _shared_lines(unread):
        entries.append(
            DetailEntry(
                runs_of(f"not evaluated in {_spelled(environments)}"),
                runs_of(_open_body(opened)),
                None,
            )
        )
    return entries


def _open_body(opened: Sequence[tuple[str, str]]) -> str:
    """The candidates one line leaves open, each with why. A reason every candidate on the line
    shares is said once, after them; otherwise each carries its own, and a reason has commas of
    its own, so reasoned candidates are separated more firmly."""
    reasons = {reason for _, reason in opened}
    if len(reasons) == 1 and "" not in reasons:
        return ", ".join(label for label, _ in opened) + f" — {next(iter(reasons))}"
    items = [f"{label} — {reason}" if reason else label for label, reason in opened]
    return ("; " if reasons - {""} else ", ").join(items)


def _candidate_owner(callee: str) -> str:
    """The type a candidate body belongs to, as the diagram's lifeline names it."""
    bare = bare_descriptor(callee)
    owner = owner_of(bare)
    return bare if owner is None else owner


@overload
def _shared_lines(
    by_environment: Mapping[str, Sequence[str]],
) -> list[tuple[list[str], list[str]]]: ...


@overload
def _shared_lines(
    by_environment: Mapping[str, Sequence[tuple[str, str]]],
) -> list[tuple[list[str], list[tuple[str, str]]]]: ...


def _shared_lines(by_environment: Mapping[str, Sequence[Any]]) -> list[tuple[list[str], list[Any]]]:
    """Environments grouped by what is listed for them — one entry per distinct list, in
    environment order, its environments together. A list holds candidate labels, or (label,
    reason it is open) pairs."""
    grouped: dict[tuple[Any, ...], list[str]] = {}
    for environment in sorted(by_environment):
        grouped.setdefault(tuple(sorted(by_environment[environment])), []).append(environment)
    return [(environments, list(listed)) for listed, environments in grouped.items()]


def _spelled(environments: Sequence[str]) -> str:
    """Environments as the document names them, `a`, `b`."""
    return ", ".join(f"`{e}`" for e in environments)
