"""Links the analyzed modules of a repository into one system view."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from sextant.api.errors import NotAnalyzedError
from sextant.api.layout import _modules_json_path, _results_of, _stale_stamps
from sextant.api.module_identity import _module_commit_of
from sextant.api.module_settings import _redactor_for
from sextant.api.results import SystemResult
from sextant.application.stitch import gateway_links as _gateway_links
from sextant.application.stitch import match as _match_links
from sextant.application.stitch import participants_of as _participants_of
from sextant.application.stitch import route_model as _route_model
from sextant.application.stitch import uncalled as _uncalled_endpoints
from sextant.application.stitch import with_registered_names as _with_registered_names
from sextant.application.stitch.links import Link
from sextant.egress.render.system import render_system_document
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace, StaleParticipantError


def _with_conditions(
    links: tuple[Link, ...],
    conditions: Sequence[Mapping[str, Any]],
    presence: Sequence[Mapping[str, Any]],
) -> tuple[Link, ...]:
    """Each link with the `(environment, holds)` pairs of where each of its ends EXISTS: the
    inbound endpoint it reaches (`to_conditions`) and the outbound call it is made from
    (`from_conditions`). `conditions` are the participants' own `endpoint_conditions` through
    the federated view, which names each row's bean; the verdict is that bean's
    `bean_presence` (OR across its routes, AND within one) — never the per-condition rows,
    which read two exclusive factories as "exists nowhere". An inbound end joins on
    (participant, method, path), the identity an inbound row carries; an outbound end adds its
    caller, since two callers may reach one address. A link whose end carries no condition
    keeps the empty tuple. Direction is chosen explicitly: the view carries every direction,
    and an outbound row of the same participant under the same method and path is a call it
    makes, not the endpoint a link reaches."""
    verdicts: dict[tuple[str, str], dict[str, str]] = {}
    for row in presence:
        key = (str(row["participant"]), str(row["bean"]))
        verdicts.setdefault(key, {})[str(row["environment"])] = str(row["holds"])
    inbound: dict[tuple[str, str | None, str | None], set[str]] = {}
    outbound: dict[tuple[str, str | None, str | None, str | None], set[str]] = {}
    for row in conditions:
        participant = str(row["participant"])
        method = None if row["method"] is None else str(row["method"])
        path = None if row["path"] is None else str(row["path"])
        if row["direction"] == "inbound":
            inbound.setdefault((participant, method, path), set()).add(str(row["bean"]))
        elif row["direction"] == "outbound":
            caller = None if row["caller"] is None else str(row["caller"])
            outbound.setdefault((participant, method, path, caller), set()).add(str(row["bean"]))

    def existence(participant: str, beans: set[str]) -> tuple[tuple[str, str], ...]:
        per_environment: dict[str, set[str]] = {}
        for bean in sorted(beans):
            for environment, holds in verdicts.get((participant, bean), {}).items():
                per_environment.setdefault(environment, set()).add(holds)
        return tuple(
            (
                environment,
                "true" if "true" in held else "false" if held == {"false"} else "unresolved",
            )
            for environment, held in sorted(per_environment.items())
        )

    return tuple(
        replace(
            link,
            to_conditions=existence(
                link.to_participant,
                inbound.get((link.to_participant, link.to_method, link.to_path), set()),
            ),
            from_conditions=existence(
                link.from_participant,
                outbound.get(
                    (link.from_participant, link.from_method, link.from_path, link.from_caller),
                    set(),
                ),
            ),
        )
        for link in links
    )


# The system scope's own files, beside the module layout `analyze` writes. A reactor root
# may itself be a module, so neither name collides with one: `modules.json` already lives
# here and this is its tier's workspace and document.
_SYSTEM_WORKSPACE = "system.duckdb"
_SYSTEM_DOCUMENT = "system.md"

# The environment every comparison resolves values for where the caller names none (`M06`
# step 0, user decision 7). `default` is the profile a Spring module has with none activated,
# which is also what `config_model`'s own `default_profile` calls it.
DEFAULT_ENVIRONMENT = "default"


def system_analyze(path: Path, *, environment: str = DEFAULT_ENVIRONMENT) -> SystemResult:
    """Link the modules of the reactor at `path` to each other — the library equivalent of
    `sextant system analyze`.

    **It analyses nothing.** `M05`'s own division of labour, which this path keeps for one
    reactor: the participant set is the `modules.json` that `module analyze` already wrote,
    and each participant's graph is the workspace it already left. A module with no workspace
    is a participant marked absent with that reason, never a module quietly left out —
    `M06` attributes an unmatched call into an absent participant to the gap rather than to
    the architecture, and it can only do that if the participant has a row.

    Raises `NotAnalyzedError` where the reactor root carries no `modules.json` at all, which
    is the same refusal `render` makes for the same reason: there is nothing to read, and
    saying "no links" would be a claim about the system rather than about the run.
    """
    root = path.resolve()
    modules_json = _modules_json_path(root)
    if not modules_json.exists():
        raise NotAnalyzedError(
            f"no analysis found at {root}: `system analyze` reads the `modules.json` that "
            f"`module analyze` writes at a reactor root. Run "
            f"`sextant module analyze {root}` first."
        )
    entries = cast(
        list[dict[str, Any]], json.loads(modules_json.read_text(encoding="utf-8"))["modules"]
    )
    # The module folder of each participant that has a workspace, by workspace: its
    # `.sextant.yml` names that participant's redaction rules. Kept apart from the
    # workspace path because a results folder can be a sub-folder of `.sextant` (M6).
    module_roots: dict[Path, Path] = {}
    for entry in entries:
        module_root = root / str(entry.get("dir") or "")
        candidate = _results_of(root, entry) / "workspace.duckdb"
        entry["location"] = candidate if candidate.exists() else None
        entry["commit_id"] = _module_commit_of(module_root) if candidate.exists() else None
        if candidate.exists():
            module_roots[candidate] = module_root
    participants = _participants_of(entries)
    # A participant's workspace written by a different build is refused, by the stamps
    # `render` refuses a module's own by (`_stale_stamps`, OI-24): its derived rows are
    # another derivation's, and the system tier reads them as they are. Until 2026-10-23
    # nothing here looked, so a workspace analysed before the userinfo fix fed its
    # credential peers straight into the system document. Before the redactors are built
    # because a stale module's `.sextant.yml` is not the reason to report.
    for participant in participants:
        if participant.present and participant.location is not None:
            metadata_path = participant.location.parent / "metadata.json"
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                metadata = None
            if not isinstance(metadata, dict):
                # Not a different build's: an analysis that never finished writing.
                raise NotAnalyzedError(
                    f"participant `{participant.name}` has a workspace and no readable "
                    f"`metadata.json`, so its analysis did not finish — re-run "
                    f"`sextant module analyze {root}`."
                )
            stale = _stale_stamps(metadata)
            if stale:
                raise NotAnalyzedError(
                    f"participant `{participant.name}` was analysed by a different Sextant "
                    f"build ({'; '.join(stale)}), so its derived tables are a different "
                    f"vintage from this one — re-run `sextant module analyze {root}`."
                )
    # The system document is an exit and prints every participant's rows, so it masks by
    # every rule set any of them declares, widened by the reactor root's own.
    redactor = _redactor_for(root)
    for participant in participants:
        if participant.present and participant.location is not None:
            redactor = redactor.union(_redactor_for(module_roots[participant.location]))

    system_dir = root / ".sextant"
    system_dir.mkdir(parents=True, exist_ok=True)
    workspace_path = system_dir / _SYSTEM_WORKSPACE
    # Rebuilt per run rather than reopened: the two native tables are replaced whole anyway,
    # and a stale ATTACH set is the one piece of state a reset cannot reach.
    workspace_path.unlink(missing_ok=True)
    workspace = DuckDbWorkspace(workspace_path)
    try:
        try:
            workspace.federate(
                {p.name: p.location for p in participants if p.present and p.location is not None}
            )
        except StaleParticipantError as stale:
            # The same refusal `render` makes for a workspace another build derived (D01
            # §7): nothing here this build can read, run `analyze`.
            raise NotAnalyzedError(str(stale)) from stale
        endpoints = workspace.query("system_endpoints")
        config = workspace.query("system_config", environment=environment)
        # WHICH key holds a module's registered name is framework knowledge, so a catalog
        # declares it and this only asks for the answer (`participant_name_key`).
        _catalogs = YamlCatalogSource(catalogs_dir()).load()
        key = next(
            (catalog.participant_name_key for catalog in _catalogs if catalog.participant_name_key),
            None,
        )
        participants = _with_registered_names(participants, config, key)
        hosted = frozenset(
            (
                str(row["participant"]),
                str(row["protocol"]),
                None if row["method"] is None else str(row["method"]),
                str(row["path"]),
            )
            for row in workspace.query("system_endpoint_hosts")
        )
        links, unmatched = _match_links(participants, endpoints, hosted)
        # **A gateway route's prefix, joined to the paths the service it names serves.** It
        # runs after the matcher and adds to it rather than replacing anything: the
        # participant-level link the `lb://` row already produced stays, because the
        # dependency is real whether or not the composition is licensed, and the routes it
        # could not compose are REFUSALS rather than silence.
        names = {
            name: participant.name
            for participant in participants
            if participant.present
            for name in participant.answers_to()
        }
        model = next(
            (
                found
                for catalog in _catalogs
                if (found := _route_model(catalog.matches)) is not None
            ),
            None,
        )
        composed, refusals = _gateway_links(config, endpoints, model, names)
        links = (*links, *composed)
        # Spec 2026-10-21-conditional-controllers (ruling 2): a condition is a property of
        # the endpoint and travels with it as data. Nothing above read it; each link now
        # carries where each end exists — the inbound endpoint, and (spec 2026-10-22-
        # conditional-beans §3) the calling bean — so the system document can state them
        # beside the link, and nothing is dropped for it.
        links = _with_conditions(
            links,
            workspace.query("system_endpoint_conditions"),
            workspace.query("system_bean_presence"),
        )
        uncalled = _uncalled_endpoints(endpoints, links)
        workspace.derive("participants_reset")
        workspace.derive("participants_insert", rows=[p.row() for p in participants])
        workspace.derive("links_reset")
        if links:
            workspace.derive("links_insert", rows=[link.row() for link in links])
    finally:
        workspace.close()

    render_dir = system_dir / "render"
    render_dir.mkdir(parents=True, exist_ok=True)
    document = render_dir / _SYSTEM_DOCUMENT
    document.write_text(
        render_system_document(
            participants,
            links,
            unmatched,
            uncalled,
            refusals,
            environment=environment,
            redactor=redactor,
        ),
        encoding="utf-8",
    )
    return SystemResult(
        document=document,
        workspace=workspace_path,
        participants=len(participants),
        links=len(links),
        unmatched=len(unmatched),
        uncalled=len(uncalled),
        route_refusals=len(refusals),
    )
