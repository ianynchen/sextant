"""Judges one condition in one environment with its worded evidence."""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.rules.active_profiles import profile_holds
from sextant.application.resolve.rules.condition_types import (
    FAILS,
    HOLDS,
    OTHER,
    PROFILE,
    PROPERTY,
    UNRESOLVED,
    ActiveProfiles,
    ConditionModel,
)
from sextant.domain.redaction import Redactor

# A property condition's evidence quotes the value the module's own configuration sets
# (spec 2026-10-23-deployment-set-conditions §3b): so the value is masked HERE, by its own
# key, as every origin writer of a configured value masks it — the built-ins alone, because
# no redactor reaches a resolve pass from the composition root (`OI-71`, stated on
# `engines/fluent/side_rows.py`). The module's OWN rules are applied at every exit, by
# `redact_condition_evidence`, which reads the format below back.
_REDACTOR = Redactor.from_rules()
# The format of one key's sentence in a property condition's evidence — ONE owner, written
# by `verdict_of` and read back by `redact_condition_evidence`. `_QUOTED_SETTING` finds each
# quoted value wherever the sentence stands: alone, or inside a `bean_presence` reason
# composed with others ("; ") or before a competitor list (`COMPETITORS`).
_SET_BY_THE_DEPLOYMENT = "` is set by the deployment; this module's `"
_CONFIGURATION_SETS = "` configuration sets "
_QUOTED_SETTING = re.compile(
    "`(?P<key>[^`]+)"
    + re.escape(_SET_BY_THE_DEPLOYMENT)
    + "[^`]+"
    + re.escape(_CONFIGURATION_SETS)
    + r"`(?P<value>.*?)`(?=; |\Z)",
    re.DOTALL,
)


def condition_expression_of(
    model: ConditionModel, args: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """The structured expression (spec §2) read off one annotation use's arguments."""
    if model.kind == PROFILE:
        expressions = strings(args.get(str(model.members.get("expressions", "value"))))
        return PROFILE, {"expressions": expressions}
    if model.kind == PROPERTY:
        # CP-43 row 4 (`Spec.getPrefix`): trimmed, and `.` appended only where the prefix
        # does not already end in one — `prefix = "orders."` and `"orders"` both name
        # `orders.legacy`.
        prefix = str(args.get(str(model.members.get("prefix", "prefix")), "") or "").strip()
        if prefix and not prefix.endswith("."):
            prefix += "."
        names: list[str] = []
        for member in model.members.get("names", ["name", "value"]):
            names.extend(strings(args.get(str(member))))
        keys = [prefix + name for name in names]
        having = str(args.get(str(model.members.get("having_value", "havingValue")), "") or "")
        missing = args.get(str(model.members.get("match_if_missing", "matchIfMissing")), False)
        return PROPERTY, {
            "keys": keys,
            "having_value": having,
            "match_if_missing": bool(missing)
            if isinstance(missing, bool)
            else str(missing).lower() == "true",
        }
    return OTHER, {"annotation": model.annotation, "args": args}


def _holds(
    kind: str,
    expression: dict[str, Any],
    config: dict[str, str | None],
    environment: str,
    active: ActiveProfiles | None = None,
) -> tuple[str, str]:
    """`(holds, resolution)` for one condition in one environment, by the framework's rule.
    A `profile` is judged against the environment's `active` profiles — the environment's own
    name alone where none are given, which is what configuration naming no profile makes it."""
    if kind == PROFILE:
        found = active or ActiveProfiles(known=frozenset({environment}))
        holds, resolution, _ = profile_holds(expression, found)
        return holds, resolution
    if kind == PROPERTY:
        # Several names are several keys the framework requires ALL of (CP-43: one Spec per
        # annotation, every name checked); a key this environment never saw is decided by
        # `match_if_missing`; a placeholder nobody filled is unresolved here.
        having = str(expression["having_value"])
        for key in expression["keys"]:
            if key not in config:
                if not expression["match_if_missing"]:
                    return FAILS, "resolved"
                continue
            value = config[key]
            if value is None:
                return UNRESOLVED, "unresolved"
            matched = value.lower() == having.lower() if having else value.lower() != "false"
            if not matched:
                return FAILS, "resolved"
        return HOLDS, "resolved"
    return UNRESOLVED, "unresolved"


def property_evidence(
    keys: Sequence[str],
    environment: str,
    config: Mapping[str, str | None],
    defaults: Mapping[str, str] | None = None,
    details: Mapping[str, str] | None = None,
) -> str:
    """The evidence of a property condition in one environment: per key, what the module's
    configuration for it sets (masked by the key, `_REDACTOR`) — nothing, a placeholder it does
    not fill, or the value. Where it sets nothing and `defaults` holds the key's, the default is
    said after it, masked the same way (a key's default is the repository's value for it).
    Where `details` holds a key with no value, the row's own detail is said in place of the
    placeholder phrase (a settings module writes the name: a list is no placeholder)."""
    return "; ".join(
        f"`{key}{_SET_BY_THE_DEPLOYMENT}{environment}{_CONFIGURATION_SETS}"
        + (
            (
                "nothing"
                + (
                    f", its default is `{_REDACTOR.redact_value(key, defaults[key])}`"
                    if defaults and key in defaults
                    else ""
                )
            )
            if key not in config
            else (
                f"no readable value: {details[key]}"
                if details and key in details
                else "a placeholder this module does not fill"
            )
            if config[key] is None
            else f"`{_REDACTOR.redact_value(key, str(config[key]))}`"
        )
        for key in keys
    )


def verdict_of(
    model: ConditionModel,
    kind: str,
    expression: dict[str, Any],
    environment: str,
    config: dict[str, str | None],
    active: ActiveProfiles,
    default_environment: str,
    reading: str,
) -> tuple[str, str, str]:
    """`(holds, resolution, evidence)` for one condition in one environment — the verdict the
    pass PUBLISHES (spec 2026-10-23-deployment-set-conditions §3b). `_holds` and
    `profile_holds` stay the repository's reading by the framework's rule (CP-42, CP-43,
    CP-45); for a kind the bean model marks `set_by: deployment` (CP-47: an environment
    variable or a command-line argument outranks every file the module ships) that reading is
    evidence, never the verdict (ruled 2026-10-23, ruling 1):

    * `profile` — decided only by the environment's own definition: in profile environment
      `p`, a term naming `p` holds and `!p` fails; nothing decides anything in
      `default_environment`. Every other term is `unresolved`, its evidence `reading`: one
      string per module, the same in every environment (`deployment_reading`);
    * `property` — `unresolved` in every environment, its evidence the value each key's
      environment configuration resolves (masked by its key, `_REDACTOR`), a placeholder
      the module does not fill, or that it sets none.

    A kind without `set_by` keeps the framework rule's verdict, `active` being the
    environment's active profiles by that rule."""
    if model.members.get("set_by") == "deployment":
        if kind == PROFILE:
            own = frozenset() if environment == default_environment else frozenset({environment})
            return profile_holds(expression, ActiveProfiles(known=own, otherwise=reading))
        if kind == PROPERTY:
            return (
                UNRESOLVED,
                "unresolved",
                property_evidence(expression["keys"], environment, config),
            )
    if kind == PROFILE:
        return profile_holds(expression, active)
    holds, resolution = _holds(kind, expression, config, environment)
    return holds, resolution, "compiler"


def redact_condition_evidence(redactor: Redactor, evidence: str) -> str:
    """A condition's `evidence` — a `bean_conditions`, `bean_presence` or `candidate_presence`
    row's — masked by `redactor`, the module's own rules, on its way out of any exit (the
    document, and through it the enrichment brief; the bundle). The writer masked it with the
    built-ins only (`_REDACTOR`), so the module's `.sextant.yml` additions are applied here:
    each value a property condition QUOTES (`_QUOTED_SETTING`) is re-masked by its own key
    (`redact_value`), which `redact_text` cannot do, never seeing the key; the whole string
    then takes `redact_text` — userinfo stripped, the value patterns applied — which is all
    evidence quoting no configured value takes (a profile reason, a placeholder's spelling).

    **Stated limit:** a value is read up to the first backtick followed by "; " or the end,
    so a configured value that itself contains "`; " is re-masked only up to it; the rest
    still takes `redact_text`."""

    def masked(found: re.Match[str]) -> str:
        start, end = found.span("value")
        return (
            found.string[found.start() : start]
            + redactor.redact_value(found["key"], found["value"])
            + found.string[end : found.end()]
        )

    return redactor.redact_text(_QUOTED_SETTING.sub(masked, evidence))


def deployment_reading(base: ActiveProfiles, default_profile: str) -> str:
    """The evidence of every `profile` condition a deployment sets, ONE string per module and
    the same in every environment (spec 2026-10-23-deployment-set-conditions §3b, §3c, as
    ruled at review): the module's own activation as read for its BASE environment (`base`,
    CP-45) — the reason a placeholder leaves it unknown, the profiles it activates, or both
    where it names profiles beside the placeholder (`[${X}, prod]`; final review). The
    reserved `default_profile`, active there only because the module names none (CP-45 row
    5), is no activation the module makes."""
    prefix = "active profiles are set by the deployment; "
    names = sorted(base.known)
    if names == [default_profile]:
        names = []
    own = f"this module's own default is `{','.join(names)}`" if names else None
    if base.otherwise:
        return prefix + base.otherwise + (f"; {own}" if own else "")
    return prefix + (own or "this module activates none")


def strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]
