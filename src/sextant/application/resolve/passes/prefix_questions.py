"""Records the open questions a prefix the analysis cannot measure raises."""

import json
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.open_questions import record_open_questions
from sextant.application.resolve.passes.configured_prefix import agreed, version_admits


def web_stack(workspace: Workspace, model: list[dict[str, Any]]) -> str | None:
    """The stack the module runs on, or None where it runs none (ruling 3): the first of the
    server model's `stacks` whose coordinates the module carries.

    The framework deduces it from the classpath, so it is read off the module's dependency
    coordinates — the same `module_dependencies` rows `framework_versions` reads — and
    the model's ORDER is the framework's: the shipped one tests the servlet stack first,
    so a servlet app that also carries the reactive stack's coordinates is a servlet app.
    """
    coordinates: set[str] = set()
    for row in workspace.query("module_dependencies"):
        recorded = row.get("dependency_coordinates")
        if recorded is None:
            continue
        parsed = json.loads(str(recorded)) if isinstance(recorded, str) else recorded
        if isinstance(parsed, list):
            coordinates.update(str(one) for one in parsed)
    for entry in model:
        if "deduces" in entry and coordinates.intersection(entry["coordinates"]):
            return str(entry["deduces"])
    return None


def ask_web_stack(
    workspace: Workspace,
    model: list[dict[str, Any]],
    config: dict[str, dict[str, str | None]],
    versions: dict[str, str],
    dispatchers: dict[str, str | None],
) -> None:
    """Files ONE `web_stack` question per protocol where the module configures a prefix,
    has inbound rows a dispatcher serves, and carries none of the coordinates any of the
    model's `stacks` is read off.

    No prefix is applied there, because which keys reach a row depends on the stack: CP-57
    measured a leftover servlet context path doing nothing on a reactive app, so applying
    the servlet entry would be a guess. Dropping the keys silently would be the other
    failure, so they are named. A candidate is a STACK the module might run on, with the
    configured keys that stack's entries would have applied — the question is which stack,
    and each answer says what follows from it. Method and path are NULL because the
    question is the module's, not one row's (the `routing_depth` shape), and the candidates
    are sorted so two runs write the same bytes (NFR-1).
    """
    protocols = sorted(
        {
            str(endpoint.get("protocol"))
            for endpoint in workspace.query("endpoints")
            if str(endpoint.get("direction")) == "inbound"
            and dispatchers.get(str(endpoint.get("catalog_id")))
            and isinstance(endpoint.get("path"), str)
            and str(endpoint.get("path")).startswith("/")
        }
    )
    if not protocols:
        return
    unapplied: dict[tuple[str, str], list[str]] = {}
    for entry in model:
        if "keys" not in entry or not version_admits(entry, versions):
            continue
        for key in entry["keys"]:
            value = agreed(config, key["key"])
            if value is None or not value.strip().strip("/"):
                continue
            for protocol in entry["protocols"]:
                named = unapplied.setdefault((protocol, entry["stack"]), [])
                if key["key"] not in named:
                    named.append(key["key"])
    rows = []
    for protocol in protocols:
        candidates = [
            {"stack": stack, "keys": keys}
            for (on, stack), keys in sorted(unapplied.items())
            if on == protocol
        ]
        if not candidates:
            continue
        rows.append(
            {
                "protocol": protocol,
                "method": None,
                "path": None,
                "question": "web_stack",
                "candidates": json.dumps(candidates, sort_keys=True, separators=(",", ":")),
                "evidence": "resolved_config; module_dependencies.dependency_coordinates "
                "against the server model's stacks",
            }
        )
    record_open_questions(workspace, rows)


def ask_prefix_not_measured(
    workspace: Workspace,
    model: list[dict[str, Any]],
    config: dict[str, dict[str, str | None]],
    versions: dict[str, str],
    stack: str | None,
    dispatchers: dict[str, str | None],
) -> None:
    """Files ONE `prefix_not_measured` question per protocol, naming each configured key the
    server model declares for the module's stack under SOME version range, and under none
    that admits the module — so no entry applied it.

    The version bound is what drops it: the key is declared where it was measured, and the
    module runs a version outside that. Applying it anyway would be a prefix nobody measured
    for that version; dropping it silently would publish the row at `resolved` without it and
    nothing saying why. Only keys with an agreed non-empty value count, and only where the
    module has inbound rows a dispatcher the key applies to serves — a key reaching no row
    of the module changes no address. Keys of ANOTHER stack are not asked about: CP-57
    measured them doing nothing there, which is an answer, not a gap. Method and path are
    NULL (the question is the module's), and candidates are sorted (NFR-1).
    """
    applied: set[str] = set()
    declared: dict[str, dict[str, Any]] = {}
    for entry in model:
        if "keys" not in entry or entry["stack"] != stack:
            continue
        admitted = version_admits(entry, versions)
        for key in entry["keys"]:
            if admitted:
                applied.add(key["key"])
                continue
            value = agreed(config, key["key"])
            if value is None or not value.strip().strip("/"):
                continue
            found = declared.setdefault(
                key["key"],
                {"entry": entry, "ranges": set(), "dispatchers": set(), "protocols": set()},
            )
            found["ranges"].add(str(entry["versions"]))
            found["dispatchers"].update(key["applies_to"])
            found["protocols"].update(entry["protocols"])
    missing = {key: found for key, found in declared.items() if key not in applied}
    if not missing:
        return
    served: dict[str, set[str]] = {}
    for endpoint in workspace.query("endpoints"):
        dispatcher = dispatchers.get(str(endpoint.get("catalog_id")))
        path = endpoint.get("path")
        if (
            dispatcher
            and str(endpoint.get("direction")) == "inbound"
            and isinstance(path, str)
            and path.startswith("/")
        ):
            served.setdefault(str(endpoint.get("protocol")), set()).add(dispatcher)
    rows = []
    for protocol in sorted(served):
        candidates = []
        for key, found in sorted(missing.items()):
            if protocol not in found["protocols"] or not found["dispatchers"] & served[protocol]:
                continue
            framework = str(found["entry"]["framework"])
            candidates.append(
                {
                    "key": key,
                    "framework": framework,
                    "module_versions": sorted(
                        {
                            version
                            for coordinate, version in versions.items()
                            if coordinate.startswith(framework + ":")
                        }
                    ),
                    "declared_for": sorted(found["ranges"]),
                }
            )
        if candidates:
            rows.append(
                {
                    "protocol": protocol,
                    "method": None,
                    "path": None,
                    "question": "prefix_not_measured",
                    "candidates": json.dumps(candidates, sort_keys=True, separators=(",", ":")),
                    "evidence": "resolved_config; module_dependencies.dependency_versions "
                    "against the server model's version ranges",
                }
            )
    record_open_questions(workspace, rows)
