"""Reads which profiles are active in each environment."""

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.rules.condition_types import (
    FAILS,
    HOLDS,
    UNRESOLVED,
    ActiveProfiles,
)

# The characters that make a profile string an EXPRESSION rather than a name (CP-42 row 3):
# a composition over several active profiles, which this analysis does not evaluate.
COMPOSITION = set("&|()")


def profile_holds(expression: dict[str, Any], active: ActiveProfiles) -> tuple[str, str, str]:
    """`(holds, resolution, evidence)` for one `profile` condition against one environment's
    active profiles. ANY listed expression matching accepts (CP-42 row 2), so a plain term
    that holds decides the whole condition whatever else is listed; else one that is open
    leaves it `unresolved`, its evidence saying why; a COMPOSED term (row 3) is one this
    analysis does not evaluate, and it leaves the condition `unresolved` where nothing holds.
    `!name` inverts its name's verdict, an open one staying open."""
    states: list[str] = []
    reasons: set[str] = set()
    composed = False
    for raw in expression["expressions"]:
        text = str(raw).strip()
        if any(char in COMPOSITION for char in text):
            composed = True
            continue
        negated = text.startswith("!")
        name = text[1:].strip() if negated else text
        reason = active.unknown.get(name) or active.otherwise
        if name in active.known:
            state = FAILS if negated else HOLDS
        elif reason is not None:
            state = UNRESOLVED
            reasons.add(reason)
        else:
            state = HOLDS if negated else FAILS
        states.append(state)
    if HOLDS in states:
        return HOLDS, "resolved", "compiler"
    if UNRESOLVED in states:
        return UNRESOLVED, "unresolved", "; ".join(sorted(reasons))
    if composed:
        return UNRESOLVED, "unresolved", "compiler"
    return FAILS, "resolved", "compiler"


def active_profiles(
    config: dict[str, dict[str, str | None]],
    profiles: Mapping[str, Any],
    environments: list[str],
    unfilled: Mapping[str, list[str]],
) -> dict[str, ActiveProfiles]:
    """Each environment's active profiles (CP-45), from the BASE environment's resolved
    configuration alone — a profile-specific file may not set the keys (row 7). `profiles`
    is the config model's `profiles` block: `active_keys`, `include_keys` and `default_keys`
    name the keys, `default_profile` the base environment and the reserved default profile.
    A key's value is a comma-separated list with whitespace removed, or a list flattened to
    `key[0]`, `key[1]` (row 4); one resolved to no value (`None`) is a placeholder nothing
    fills, named by `unfilled`'s raw spelling of it where the configuration gives one.

    * the base environment: the profiles the active and include keys list, else (neither
      naming one, row 5) those the default keys list, else `default_profile`;
    * a profile file's environment `p`: `p` and the included ones (row 6); a profile named
      only in the base's active list is unknown there — the activation selecting `p` decides;
    * a placeholder in the active or include keys leaves every other profile unknown
      (`otherwise`); one in the default keys does, in the base, where nothing else is listed;
    * a GROUP (row 8, `expandProfiles`): `group_prefix` + `.<name>` lists profiles active
      wherever `<name>` is, `<name>` staying active itself — followed transitively, each
      profile expanded once, so a cycle ends. A member takes the certainty of the profile that
      activates it: active where that is, unknown (with the reason naming the group) where
      that is. **Stated limit:** a group whose value is a placeholder nothing fills adds no
      member."""
    default = str(profiles.get("default_profile", "default"))
    base = config.get(default, {})
    groups: dict[str, list[str]] = {}
    prefix = profiles.get("group_prefix")
    if prefix:
        member = re.compile(re.escape(str(prefix)) + r"\.(?P<name>.+?)(?:\[\d+\])?")
        for key in sorted(base):
            grouped = member.fullmatch(key)
            value = base[key]
            if grouped is not None and value is not None:
                listed_here = "".join(value.split()).split(",")
                groups.setdefault(grouped["name"], []).extend(n for n in listed_here if n)

    def expanded(names: Iterable[str]) -> frozenset[str]:
        """`names` and every member of their groups, transitively (row 8)."""
        reached: set[str] = set()
        pending = list(names)
        while pending:
            name = pending.pop()
            if name not in reached:
                reached.add(name)
                pending.extend(groups.get(name, ()))
        return frozenset(reached)

    def listed(keys: Any) -> tuple[list[tuple[str, str]], list[str]]:
        """(each profile listed, with the key listing it; the spelling of each placeholder
        nothing fills that one of the keys holds instead)."""
        names: list[tuple[str, str]] = []
        placeholders: list[str] = []
        for key in keys or ():
            element = re.compile(re.escape(str(key)) + r"(?:\[\d+\])?")
            for found in sorted(k for k in base if element.fullmatch(k)):
                value = base[found]
                if value is None:
                    placeholders.extend(f"`{text}`" for text in unfilled.get(found) or [found])
                    continue
                names.extend((name, str(key)) for name in "".join(value.split()).split(",") if name)
        return names, placeholders

    actives, active_open = listed(profiles.get("active_keys"))
    includes, include_open = listed(profiles.get("include_keys"))
    defaults, default_open = listed(profiles.get("default_keys"))

    def unknown_because(placeholders: list[str]) -> str | None:
        if not placeholders:
            return None
        spelled = ", ".join(dict.fromkeys(placeholders))
        return f"the active profiles here come from {spelled}, which this module does not fill"

    included = frozenset(name for name, _ in includes)
    opened = unknown_because(active_open + include_open)
    found: dict[str, ActiveProfiles] = {}
    for environment in environments:
        if environment == default:
            named = frozenset(name for name, _ in actives) | included
            if named or opened:
                found[environment] = ActiveProfiles(known=expanded(named), otherwise=opened)
            else:
                fallback = frozenset(name for name, _ in defaults)
                found[environment] = ActiveProfiles(
                    known=expanded(
                        fallback or (frozenset() if default_open else frozenset({default}))
                    ),
                    otherwise=unknown_because(default_open),
                )
            continue
        known = expanded(frozenset({environment}) | included)
        # Worded without the environment's name, so the reason is one string wherever it
        # applies and the document states the environments it leaves open on one line.
        unknown = {
            name: (
                f"named only in the base's `{key}`; the activation selecting this "
                "environment decides it"
            )
            for name, key in actives
            if name not in known
        }
        for name, reason in list(unknown.items()):
            for joined in sorted(expanded([name]) - known):
                unknown.setdefault(joined, f"a member of the group `{name}`, which is {reason}")
        found[environment] = ActiveProfiles(known=known, unknown=unknown, otherwise=opened)
    return found


def active_by_environment(
    workspace: Workspace,
    catalogs: Sequence[Catalog],
    config: dict[str, dict[str, str | None]],
    environments: list[str],
) -> dict[str, ActiveProfiles]:
    """`active_profiles` for this module, with the keys its family's config model names (the
    first catalog carrying a `profiles` block — the family's base catalog) and, for a key
    nothing fills, its raw spelling from the configuration the module ships."""
    profiles = profiles_model(catalogs)
    unfilled: dict[str, list[str]] = {}
    for row in workspace.query("config_entries"):
        if row["value"] is not None:
            unfilled.setdefault(str(row["key_path"]), []).append(str(row["value"]))
    return active_profiles(config, profiles, environments, unfilled)


def profiles_model(catalogs: Sequence[Catalog]) -> Mapping[str, Any]:
    """The config model's `profiles` block: the first catalog carrying one, the family's
    base catalog."""
    return next(
        (c.config_model["profiles"] for c in catalogs if c.config_model.get("profiles")), {}
    )
