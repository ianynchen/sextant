"""Reads the prefix a module configures, gated by the framework version."""

import json
from typing import Any

from sextant.application.ports.workspace import Workspace

# ---------------------------------------------------------------------------
# §2: the prefix a module CONFIGURES
# ---------------------------------------------------------------------------


def _composed(keys: list[str], config: dict[str, dict[str, str | None]]) -> str:
    """The declared keys' values joined in declaration order, or `""`.

    `server.servlet.context-path=/petclinic/` with `spring.mvc.servlet.path=/api` composes
    to `/petclinic/api`. Separators are normalised here rather than assumed: the measured
    value in `spring-petclinic-rest` ends in `/` and the two must not join into `//`.
    """
    parts: list[str] = []
    for key in keys:
        value = _agreed(config, key)
        if value is None:
            continue
        trimmed = value.strip().strip("/")
        if trimmed:
            parts.append(trimmed)
    return "/" + "/".join(parts) if parts else ""


def _agreed(config: dict[str, dict[str, str | None]], key: str) -> str | None:
    """The one value every environment gives `key`, or None — including for a key no
    environment declares, and for one the environments DISAGREE about.

    `agreed_config.agreed_value_of`'s rule with one difference, so it is not shared: an
    environment whose value is None (declared, unresolved) is left out before the values
    are counted. The disagreement answer is None on purpose — a prefix is refused rather
    than chosen, because one environment's value is an address the others do not serve.
    """
    per_environment = config.get(key)
    if not per_environment:
        return None
    distinct = {value for value in per_environment.values() if value is not None}
    if len(distinct) != 1:
        return None
    return distinct.pop()


def _version_admits(entry: dict[str, Any], versions: dict[str, str]) -> bool:
    """Whether this entry's framework and version range admit the module.

    **An UNRECORDED version admits every entry for that framework**, and that is the
    fallback the user ruled on 2026-10-18: a module configures one framework generation, so
    at most one spelling of a key can be present in its configuration, and the configuration
    then decides. `module_dependencies`' own comment states the same rule from the other
    side — *"a reader scoping a rule to a version must treat the absence as
    unanswerable"*.

    It matters because the absence is common and not exotic: `ruoyi-vue-pro` records no Boot
    version at all, its versions coming from an imported BOM and a `${revision}` property
    that the detector follows through neither (`OI-139`, `OI-8`). The direction there is to
    follow the chain rather than cap at a level — `OI-149`'s principle one layer out — and
    until it does, this fallback is what keeps such a module working.
    """
    framework = str(entry["framework"]) + ":"
    found = [
        version for coordinate, version in versions.items() if coordinate.startswith(framework)
    ]
    if not found:
        return True
    return any(_in_range(version, str(entry["versions"])) for version in found)


def _in_range(version: str, specification: str) -> bool:
    """`>=2.0`, `>=2.0 <4.0` — the two forms the shipped model uses, compared on the leading
    numeric components.

    Deliberately not a full version-range grammar: this file reads what
    `server-models/*.yml` declares, the shipped declarations use these two forms, and a
    richer syntax with no consumer is a mechanism nobody has measured. A clause this cannot
    parse raises rather than passing silently, because a range read as "everything" would
    apply a prefix measured on Boot 2 to a Boot 1 module.
    """
    for clause in specification.split():
        operator = clause[:2]
        if operator not in (">=", "<="):
            operator, bound = clause[:1], clause[1:]
            if operator not in ("<", ">"):
                raise ValueError(f"server model: unreadable version clause {clause!r}")
        else:
            bound = clause[2:]
        left, right = _numeric(version), _numeric(bound)
        if operator == ">=" and not left >= right:
            return False
        if operator == "<=" and not left <= right:
            return False
        if operator == ">" and not left > right:
            return False
        if operator == "<" and not left < right:
            return False
    return True


def _numeric(version: str) -> tuple[int, ...]:
    """A version as its leading numeric components — `4.1.1` as `(4, 1, 1)`, `2.7.18-RC1`
    as `(2, 7, 18)`. A component that is not a number ends the tuple, which is what makes a
    qualifier compare as the release it qualifies rather than raising."""
    parts: list[int] = []
    for piece in version.split("."):
        digits = ""
        for character in piece:
            if not character.isdigit():
                break
            digits += character
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def _framework_versions(workspace: Workspace) -> dict[str, str]:
    """`coordinate -> version` from the module fact, which records it already (F1).

    A coordinate absent from the map is a version this analysis could not read, which is a
    different answer from a dependency with no version — so the absence travels to
    `_version_admits` as unanswerable rather than as a refusal.
    """
    versions: dict[str, str] = {}
    for row in workspace.query("module_dependencies"):
        recorded = row.get("dependency_versions")
        if recorded is None:
            continue
        parsed = json.loads(str(recorded)) if isinstance(recorded, str) else recorded
        if isinstance(parsed, dict):
            versions.update(
                {str(key): str(value) for key, value in parsed.items() if value is not None}
            )
    return versions
