"""Derives the routes of the repositories the framework exposes."""

import json
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.derived_resource.catalog_words import validate_matches
from sextant.application.resolve.engines.derived_resource.repositories import exposed_repositories
from sextant.application.resolve.engines.engine import Engine, Gaps, late
from sextant.application.resolve.rules.agreed_config import agreed_value_of, config_values
from sextant.domain.paths import canonical_http_path, serves_urls


@dataclass(frozen=True)
class _BasePath:
    """The configured base path, and whether configuration answered with ONE
    value.

    `prefix` is the literal to compose routes from — the resolved value, the
    empty string when nothing is configured (the framework's own default), or
    the `${key}` EXPRESSION verbatim when environments disagree. The expression
    is not a fabrication and not a guess: it is what D02 already does with an
    address it cannot resolve, and `domain/paths.py` leaves a placeholder-
    bearing path untouched precisely so an unresolved prefix cannot be
    canonicalized into a URL nobody serves.
    """

    prefix: str
    resolved: bool = True
    # `{environment: value}` for the divergent case, which is what the
    # `environment_divergence` question carries; empty otherwise.
    per_environment: dict[str, str | None] | None = None


def run(resolve: Resolve, catalog: Catalog) -> None:
    """One row per route in §2b's table, per exposed repository, plus one per
    exported query method.

    `handler` is NULL on every CRUD row and the query METHOD's own symbol on
    every search row, and the difference is the honest one: no code in this
    module serves `GET /orders` — the framework does — while
    `/orders/search/findByStatus` IS served by the method the repository
    declares. Inventing a handler for the first would name a symbol no fact
    emitted; dropping it from the second would discard one this style actually
    knows.

    `produces` carries the catalog's `default_produces` (D02's framework-
    contract default, D01 §4's evidence kind (b)): Data REST does not negotiate
    its representation the way an undeclared Spring MVC mapping does, it serves
    HAL. `consumes` stays NULL — the request side IS negotiated.
    """
    validate_matches(catalog)
    repositories = exposed_repositories(resolve.workspace, catalog)
    if not repositories:
        return
    base = _base_path(resolve.workspace, catalog)
    item_segment = str(catalog.matches["item_segment"])
    search_segment = str(catalog.matches["search_segment"])
    produces = _produces(catalog)

    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None, str]] = set()
    for repository in repositories:
        for route in repository.routes:
            segments = [item_segment] if route.get("item") else []
            path = _path(catalog, base, repository.collection, *segments)
            _append(rows, seen, catalog, base, str(route["method"]), path, None, produces)
        for name, handler in sorted(repository.queries.items()):
            path = _path(catalog, base, repository.collection, search_segment, name)
            _append(rows, seen, catalog, base, "GET", path, handler, produces)
    resolve.workspace.derive("call_endpoints", rows=rows)


def gaps(resolve: Resolve, catalog: Catalog) -> list[dict[str, Any]]:
    """The `environment_divergence` question a base path that DIFFERS between
    environments earns (2O design §2b) — one per exposed repository, keyed to
    its collection route, because that is the identity whose prefix is in
    question.

    Filed from a separate pass rather than from `run`, for the reason
    `resolve/passes/service_identity.py` states for its own three engines: the ledger
    is reset once, in the pipeline, AFTER `derive_endpoints` has run, so a
    write from inside an engine would be erased by that reset.
    """
    validate_matches(catalog)
    base = _base_path(resolve.workspace, catalog)
    if base.resolved or not base.per_environment:
        return []
    key = str(catalog.matches["base_path"]["key"])
    candidates = json.dumps(
        [
            {
                "key": key,
                "values": {env: value for env, value in sorted(base.per_environment.items())},
            }
        ],
        sort_keys=True,
        separators=(",", ":"),
    )
    return [
        {
            "protocol": catalog.protocol,
            "method": "GET",
            "path": _path(catalog, base, repository.collection),
            "question": "environment_divergence",
            "candidates": candidates,
            "evidence": f"{key} differs between environments",
        }
        for repository in exposed_repositories(resolve.workspace, catalog)
    ]


# --- the routes -----------------------------------------------------------


def _append(
    rows: list[dict[str, Any]],
    seen: set[tuple[str, str | None, str]],
    catalog: Catalog,
    base: _BasePath,
    method: str,
    path: str,
    handler: str | None,
    produces: str | None,
) -> None:
    """One row, unless this batch already carries its wire identity.

    Deduplicated HERE rather than by the insert (`derive_call_endpoints.sql`'s
    own header states why): DuckDB evaluates the statement's NOT EXISTS against
    the table as it stood before the statement began, so two same-identity rows
    in one batch would both insert. Two repositories CAN collide — an
    `@RepositoryRestResource(path = "orders")` on one while another's entity
    pluralizes to the same word — and the framework itself refuses to start in
    that case, so a single row is the closest honest answer available here.
    """
    key = (method, path, catalog.direction)
    if key in seen:
        return
    seen.add(key)
    rows.append(
        {
            "protocol": catalog.protocol,
            "direction": catalog.direction,
            "method": method,
            "path": path,
            "handler": handler,
            "caller": None,
            "peer": None,
            "handler_signature": None,
            # 2O design §2b: full confidence, because the mirrored rule IS the
            # framework's rule — the 2I `reversed_package` precedent (DR-6).
            # The one exception is a prefix configuration could not settle,
            # where the path carries an expression rather than a URL.
            "resolution": "resolved" if base.resolved else "unresolved",
            "evidence": "declared",
            "catalog_id": catalog.id,
            "request_shape": None,
            "response_shape": None,
            "consumes": None,
            "produces": produces,
            "path_kind": None,
            "method_kind": None,
        }
    )


def _path(catalog: Catalog, base: _BasePath, *segments: str) -> str:
    """The URL the framework serves, through Task 2's seam.

    The seam applies to INBOUND HTTP only (`serves_urls`, ruling R8) — which
    these rows are, being routes this module serves — and it leaves a
    placeholder-bearing path exactly as written, which is what keeps an
    unresolved prefix from being canonicalized into a URL nobody serves.
    """
    raw = "/".join([base.prefix, *segments])
    return canonical_http_path(raw) if serves_urls(catalog.protocol, catalog.direction) else raw


def _produces(catalog: Catalog) -> str | None:
    """D02's `default_produces` as the media column's own JSON-array text —
    the same shape `derive_endpoints.sql`'s `to_json` writes for an annotation
    row, sorted and de-duplicated for the same NFR-1 reason a catalog author
    never orders these by hand."""
    declared = sorted(set(catalog.default_produces))
    return json.dumps(declared, separators=(",", ":")) if declared else None


def _base_path(workspace: Workspace, catalog: Catalog) -> _BasePath:
    """`spring.data.rest.base-path` as this run can answer it — read if
    present, never required (2O design §2b): the framework's own default is
    empty, so a module with no configuration derives its whole route set at
    `/`, and a catalog that named the capability in `requires` would be
    skipped on exactly those modules."""
    key = str(catalog.matches["base_path"]["key"])
    config = config_values(workspace)
    per_environment = config.get(key)
    if not per_environment:
        return _BasePath(prefix="")
    agreed = agreed_value_of(config, key)
    if agreed is not None:
        return _BasePath(prefix=agreed)
    return _BasePath(prefix="${" + key + "}", resolved=False, per_environment=per_environment)


ENGINE = Engine(
    style="derived_resource",
    derive=run,
    # A controller that serves the same URL is the row that must stand.
    turn=late,
    # An interface that extends a repository contract names no HTTP anywhere: only the
    # framework on the build makes it an API.
    dependency_gated=True,
    # The same for a question: on a module without the framework, or a scan without the
    # facts, it would ask about a route nothing serves.
    gaps=Gaps(gaps, gated=True),
)
