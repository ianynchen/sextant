"""The configured path prefix, applied to the rows it moves (spec 2026-10-18, `OI-148`).

A module that sets `server.servlet.context-path=/petclinic` serves EVERY endpoint under it,
and until this pass existed the document published them without it — 44 wrong routes in a
pinned corpus, recorded in its own field expectation. COVERAGE §5.1 stated the cause in its
own words: *"`annotation_driven` never touches `resolved_config` … a module that overrides
the base path is published under `/actuator` regardless."*

**Why a pass and not a rung in each engine.** The prefix is a property of the module's
SERVER, so it moves rows every engine derived — annotation-driven controllers, a
`config_join` route, `spring-data-rest` repositories, Actuator. One pass applies it once,
and a catalog written next year is covered without remembering anything. The alternative —
the same declaration in ten catalogs — puts a fact in ten files that none of them owns.

**Where it runs, and why there.** Immediately after `derive_endpoints`, before any pass that
copies a path: `record_roots`, `record_routing_conflicts` and `record_self_exchange` all key
on the address, and a prefix applied after them would leave a root and a conflict keyed on a
path the module does not serve — `OI-28`'s shape.

**Two sources, one application.** A prefix is CONFIGURED — `server.servlet.context-path`
and its siblings, §2 — or INSTALLED, declared in code against the controller packages it
covers (§4):

    mapping.setPathPrefixes(prefixes);   // one prefix per controller package, and
                                         // `ruoyi-vue-pro` serves 480 endpoints this way

The two compose in that order, because `/admin-api` is served INSIDE the context path and not
beside it. Everything below the two readers is shared: one row match, one canonicalisation,
one write.

**What it will not do.** It never invents a prefix. A key no environment declares contributes
nothing; a key whose environments DISAGREE is refused outright and the row keeps the path it
had, because choosing one environment's value would publish an address the other does not
serve. That is the conservative half of the three outcomes `derived_resource._base_path`
already ships for `spring.data.rest.base-path`, and it is unexercised: no corpus has a
divergent prefix (CP-38's own scope note, and §5 of the spec measured all six pins).
"""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.configured_prefix import (
    _agreed,
    _composed,
    _framework_versions,
    _version_admits,
)
from sextant.application.resolve.open_questions import record_open_questions
from sextant.application.resolve.prefix_installers import (
    _annotated_types,
    _for_handler,
    _Installed,
    _installed_prefixes,
)
from sextant.domain.paths import canonical_http_path

# What a row is matched on: its `row_id`, the one column that names exactly the row read
# (follow-the-object, Ruling 7). `prefix_endpoint_paths.sql` says why not its address.
_MATCH_COLUMNS = ("row_id",)


def apply_path_prefixes(workspace: Workspace, catalogs: list[Catalog]) -> None:
    """Prefixes every inbound row the module's own server declares a prefix for.

    Reads the server model (hoisted onto every catalog, so the first non-empty one is the
    whole table), `resolved_config`, the module fact's `dependency_versions` and its
    coordinates (for the stack, ruling 3) for §2, each catalog's `dispatcher`, and
    the call sites for §4; writes one column, on rows that already existed, and the
    `endpoint_metadata` entries bound to those rows follow them (ruling 7).

    **Cost (§8.7).** §2 is one fold of `resolved_config` — 100 rows on
    `spring-petclinic-rest` — and then one string join per inbound HTTP row. §4 adds ONE
    linear pass over `effective_call_sites`, which the pipeline has already built and cached,
    to answer whether the installer is called at all; a module that does not call it stops
    there, and `ruoyi`'s three modules are the only corpus in the estate that gets further.
    Past the gate it walks two positions per entry site — one site in `ruoyi`, two in the
    fixture — and nothing is walked per row.
    """
    model = next((catalog.server_model for catalog in catalogs if catalog.server_model), [])
    if not model:
        return
    config = _per_environment(workspace)
    versions = _framework_versions(workspace)
    stack = _web_stack(workspace, model) if config else None

    # Keyed by the DISPATCHER and the protocol (ruling 3): one servlet container holds the
    # DispatcherServlet, the container's own `@WebServlet`s and Jersey, and CP-57 measured
    # the three taking different keys. Keyed by protocol alone, every inbound row took the
    # DispatcherServlet's prefix — a `@WebServlet("/legacy")` published at
    # `/shop/api/legacy`, an address nothing serves.
    prefixes: dict[tuple[str | None, str], str] = {}
    installed: dict[str, tuple[_Installed, ...]] = {}
    for entry in model:
        if "deduces" in entry:
            # A `stacks` item, read by `_web_stack` above.
            continue
        if entry.get("installed"):
            # §4's declaration names framework SYMBOLS rather than configuration keys, so
            # it is read from the call sites and not from `resolved_config` — and it carries
            # no version range, for the reason the shipped file states beside it.
            declared = _installed_prefixes(
                workspace,
                entry,
                catalogs[0].not_hand_offs if catalogs else (),
                catalogs[0].hand_off_effects if catalogs else (),
                catalogs[0].bean_models if catalogs else None,
                catalogs[0].value_annotations if catalogs else (),
                catalogs[0].returns_arguments if catalogs else (),
            )
            if declared:
                for protocol in entry["protocols"]:
                    installed.setdefault(protocol, declared)
            continue
        # Only the module's own stack: a reactive app has no servlet container, and CP-57
        # measured a leftover `server.servlet.context-path` doing nothing there.
        if not config or entry["stack"] != stack or not _version_admits(entry, versions):
            continue
        for dispatcher in sorted({one for key in entry["keys"] for one in key["applies_to"]}):
            prefix = _composed(
                [key["key"] for key in entry["keys"] if dispatcher in key["applies_to"]], config
            )
            if not prefix:
                continue
            for protocol in entry["protocols"]:
                # Two entries claiming one dispatcher's protocol would be a contradiction in
                # the model rather than in the module — one dispatcher, one prefix per wire
                # — so the first declaration wins and the second is ignored rather than
                # concatenated. The shipped servlet pair are alternatives by version, and
                # where a module records none both admit it and the first is read.
                prefixes.setdefault((dispatcher, protocol), prefix)
    # Which dispatcher serves each catalog's rows; a catalog naming none takes no configured
    # prefix, because Spring Boot's keys do not configure what serves it.
    dispatchers = {catalog.id: catalog.dispatcher for catalog in catalogs}
    if config and stack is None:
        _ask_web_stack(workspace, model, config, versions, dispatchers)
    elif config:
        _ask_prefix_not_measured(workspace, model, config, versions, stack, dispatchers)
    if not prefixes and not installed:
        return
    # Read once, and only where an installed prefix exists to ask about it.
    annotated = _annotated_types(workspace) if installed else {}

    rows: list[dict[str, Any]] = []
    for endpoint in workspace.query("endpoints"):
        if str(endpoint.get("direction")) != "inbound":
            continue
        protocol = str(endpoint.get("protocol"))
        path = endpoint.get("path")
        if not isinstance(path, str) or not path.startswith("/"):
            # A row with no path has no address to prefix, and one that does not start at
            # the root is not a path this server dispatches — both keep what they had.
            continue
        # The CONFIGURED prefix covers every row its catalog's dispatcher serves; the
        # INSTALLED one covers the rows whose handler sits in a package it names. A row can
        # take both, one, or neither, and `""` from either reader is the neutral element.
        dispatcher = dispatchers.get(str(endpoint.get("catalog_id")))
        served_under = prefixes.get((dispatcher, protocol), "")
        by_package = _for_handler(endpoint.get("handler"), installed.get(protocol, ()), annotated)
        if not served_under and not by_package:
            continue
        rows.append(
            {column: endpoint.get(column) for column in _MATCH_COLUMNS}
            | {
                "prefixed": canonical_http_path(
                    f"{served_under}{by_package}{path}",
                    str(endpoint["path_kind"]) if endpoint.get("path_kind") else None,
                )
            }
        )
    if rows:
        # The question ledger first: it is matched by the identity the next statement
        # changes (the engines file handler_pass_through/mount_prefix questions before
        # this pass runs, against the unprefixed address).
        workspace.derive("prefix_question_paths", rows=rows)
        workspace.derive("prefix_endpoint_paths", rows=rows)
        # The entries bound to a moved row move with it (Ruling 7).
        workspace.derive("endpoint_rows_follow")


def _per_environment(workspace: Workspace) -> dict[str, dict[str, str | None]]:
    """`resolved_config` as `key -> {environment: value}` — `agreed_config.config_values`'
    shape, read the same way for the same reason: the whole table is one small answer and
    every lookup here is a membership test against it."""
    values: dict[str, dict[str, str | None]] = {}
    for row in workspace.query("resolved_config"):
        environments = values.setdefault(str(row["key"]), {})
        value = row["value"]
        environments[str(row["environment"])] = None if value is None else str(value)
    return values


def _web_stack(workspace: Workspace, model: list[dict[str, Any]]) -> str | None:
    """The stack the module runs on, or None where it runs none (ruling 3): the first of the
    server model's `stacks` whose coordinates the module carries.

    The framework deduces it from the classpath, so it is read off the module's dependency
    coordinates — the same `module_dependencies` rows `_framework_versions` reads — and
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


def _ask_web_stack(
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
        if "keys" not in entry or not _version_admits(entry, versions):
            continue
        for key in entry["keys"]:
            value = _agreed(config, key["key"])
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


def _ask_prefix_not_measured(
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
        admitted = _version_admits(entry, versions)
        for key in entry["keys"]:
            if admitted:
                applied.add(key["key"])
                continue
            value = _agreed(config, key["key"])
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
