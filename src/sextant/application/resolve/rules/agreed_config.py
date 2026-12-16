"""Reads `resolved_config` as one value per key and environment."""

from sextant.application.ports.workspace import Workspace


def config_values(workspace: Workspace) -> dict[str, dict[str, str | None]]:
    """`resolved_config` as `key -> {environment: value}`, read once per job
    rather than once per lookup — the whole table is one small answer and
    every lookup below is a membership test against it.

    A value of `None` is an environment that has the key but could not
    resolve it (D01's unresolved-with-a-reason row); a key missing from the
    outer dict was never declared in any environment at all. Both are
    answers, and `agreed_value_of` treats them the same way deliberately."""
    values: dict[str, dict[str, str | None]] = {}
    for row in workspace.query("resolved_config"):
        environments = values.setdefault(str(row["key"]), {})
        environments[str(row["environment"])] = None if row["value"] is None else str(row["value"])
    return values


def agreed_value_of(config: dict[str, dict[str, str | None]], key: str) -> str | None:
    """The one value every environment gives `key`, or None.

    None means all four of "never declared", "declared but unresolved
    everywhere", "resolved in some environments only" and "resolved
    differently per environment" — deliberately one answer, because every
    column this feeds is single-valued and every one of those four cases is
    the same honest "configuration did not tell us one thing"."""
    per_environment = config.get(key)
    if not per_environment:
        return None
    distinct = set(per_environment.values())
    if len(distinct) != 1:
        return None
    return distinct.pop()
