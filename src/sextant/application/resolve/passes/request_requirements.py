"""Inbound request requirements (spec 2026-09-19 §5): the headers, query parameters and
cookies an inbound endpoint's FRAMEWORK enforces, written to `endpoint_metadata` beside the
outbound entries W29 records — three mechanisms, one writer.

1. `request_params` — parameter annotations on the handler (§5b), read off
   `endpoints.handler_signature` (`parameter_annotations.py`).
2. Route-tree predicates (§5c): a mapping annotation's own requirement attributes
   (`mapping.request_requirement_attrs`) read here off the effective annotation set; the
   combinator's selector/predicate requirements arrive through the `route_requirements`
   stash the engine wrote and are joined to their rows here.
3. `request_reads` — reads in the handler body (§5d), one set-based pass over
   `effective_call_sites` (`request_reads.py`).

Runs AFTER `apply_protocol_hints`: an entry names its row by the row's identity columns,
and `protocol` is final only there. The stash is joined to its rows by `row_id`, never by
those columns, which the path prefix has rewritten by then (ruling 7). `requirement` states what the framework enforces and
NULL where the code states nothing (A3).

Cost per resolve (GUIDELINES §8.7): one read of `endpoints`, one of the stash, one pass
over `effective_call_sites` (already built once per load) indexed by handler, one
`endpoint_metadata_insert` — none of them per catalog. Mechanism 1 reads what the handler
row already carries; mechanism 2 walks the effective annotation set once per catalog that
declares `request_requirement_attrs` and owns an inbound row (two shipped), the same walk
`routing_conflicts` makes for the same two.
"""

import json
import re
from collections.abc import Sequence
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.effective_calls import effective_call_sites
from sextant.application.resolve.base.run import After, Pass, Resolve
from sextant.application.resolve.passes.routing_conflicts import discriminators_of
from sextant.application.resolve.rules.effective_uses import effective_annotation_uses
from sextant.application.resolve.rules.parameter_annotations import name_of, requirement_of
from sextant.application.resolve.rules.request_params import (
    CALL_STYLES,
    KINDS,
    request_params_of,
)
from sextant.application.resolve.rules.request_reads import METHOD_READ, Read, request_reads, scan
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.domain.redaction import REDACTED, Redactor
from sextant.domain.symbols import bare_descriptor

# The redactor every ORIGIN writer of `endpoint_metadata` holds, built as
# `engines/fluent/side_rows.py` and `resolve/passes/endpoint_attributes.py` build theirs: the built-ins
# alone, because no redactor reaches a resolve pass from the composition root (`OI-71`,
# stated on `fluent`).
#
# `storage/duckdb/schema.sql`'s `value` column states the invariant — a metadata value is
# masked AT THE ORIGIN, because nothing downstream masks one and `endpoint_metadata` is in
# `export_queries.py`'s export map, which exports it whole on exactly that stated ground.
# `insert_endpoint_metadata.sql`'s own header repeats the claim. This pass was violating
# it: `@GetMapping(headers = "X-Api-Key=s3cret")` is ordinary Spring input — `spring-mvc.yml`
# and `spring-web.yml` both declare `request_requirement_attrs: {params: param, headers:
# header}` — and its value reached `graph/*.parquet` verbatim.
_REDACTOR = Redactor.from_rules()


def record_request_requirements(resolve: Resolve) -> None:
    workspace, catalogs = resolve.workspace, resolve.catalogs
    endpoints = [row for row in workspace.query("endpoints") if row["direction"] == "inbound"]
    rows: list[dict[str, Any]] = []
    rows.extend(_from_stash(workspace, endpoints))
    # One parse per handler across every catalog (GUIDELINES §8.7): several rows share
    # one handler, and two catalogs can own rows on the same handler.
    signatures = _Signatures()
    nullable = _nullable_spellings(catalogs)
    for catalog in catalogs:
        rows.extend(_from_parameters(endpoints, catalog, signatures, nullable))
        rows.extend(_from_mapping_attributes(endpoints, catalog, workspace))
    rows.extend(_from_reads(resolve, endpoints))
    # An empty list writes nothing rather than a no-op statement — the
    # `record_open_questions` discipline.
    if rows:
        workspace.derive("endpoint_metadata_insert", rows=rows)


def _entry(
    endpoint: dict[str, object],
    *,
    kind: object,
    name: object,
    value: object,
    requirement: object,
    resolution: object,
    evidence: object,
) -> dict[str, Any]:
    """One `endpoint_metadata` row against an inbound endpoint: the row's own identity
    columns as they stand now, `caller` the handler (§5a).

    **The value is REDACTED here, and here is the only place it can be** — the column's own
    invariant, stated above. All four mechanisms funnel through this one function, so one
    call covers the stash, the parameter annotations, the mapping attributes and the body
    reads; two of the four pass `value=None` and are untouched by construction.

    This is the NAME/VALUE PAIR `redaction.py`'s `redact_json` docstring calls *how a
    credential actually reaches this grammar*, and unlike `endpoint_attributes` there is a
    real name to key on — a header name, a query-parameter name — which is precisely what
    `redact_value` was written for. `X-Api-Key` normalizes to `xapikey`, which carries the
    built-in `apikey`, so the value masks whole.

    **A value whose NAME could not be read is masked WHOLE**, `engines/fluent/side_rows.py`'s rule
    verbatim and for its reason, which holds here for the same mechanical cause: the
    combinator's stash reads both literals off a CALL ARGUMENT (`Requirement`: `name` NULL
    where the name was not a literal), so an unread name is an unanswerable question, and
    `redact_value("", literal)` would answer it *not a secret*. A header assembled from a
    constant field beside a literal credential is exactly that shape. This differs from
    `endpoint_attributes`, where the name is absent BY CONSTRUCTION on every row and
    masking whole would destroy the whole key — there the `kind` stands in as the name.

    `resolution` is the caller's and is untouched: it is read off the value as WRITTEN, and
    a masked value is still a value that was there.
    """
    literal = value if isinstance(value, str) else None
    return {
        "protocol": endpoint["protocol"],
        "direction": "inbound",
        "method": endpoint["method"],
        "path": endpoint["path"],
        "caller": endpoint["handler"],
        "kind": kind,
        "name": name,
        "value": value
        if literal is None
        else (REDACTED if not isinstance(name, str) else _REDACTOR.redact_value(name, literal)),
        "resolution": resolution,
        "evidence": evidence,
        "requirement": requirement,
    }


def _from_stash(workspace: Workspace, endpoints: list[dict[str, object]]) -> list[dict[str, Any]]:
    """The combinator's stash joined to its rows on `row_id`, which the stash bound when it
    was written, by the columns the engine minted the route with (ruling 7). Not on those
    columns here: the path prefix has run by now and moved every prefixed row's `path`. A
    stash row naming no live endpoint — the engine refused the route, or another catalog's
    row won its address — is dropped: an entry against a row that does not exist names
    nothing."""
    by_row = {e["row_id"]: e for e in endpoints}
    out = []
    for r in workspace.query("route_requirements"):
        e = by_row.get(r["row_id"])
        if e is not None:
            out.append(
                _entry(
                    e,
                    kind=r["kind"],
                    name=r["name"],
                    value=r["value"],
                    requirement=r["requirement"],
                    resolution=r["resolution"],
                    evidence=r["evidence"],
                )
            )
    return out


class _Signatures:
    """`handler_signature` parsed once per handler symbol and remembered: the column
    is the symbol fact's `signature` copied onto every row the handler owns, so a
    handler mapped to eight verbs is eight rows and one parse."""

    def __init__(self) -> None:
        self._parsed: dict[str, dict[str, Any] | None] = {}

    def of(self, endpoint: dict[str, object]) -> dict[str, Any] | None:
        """The handler's signature, or None where the row carries none (SQL NULL —
        `signature` is optional in D00 §5 — or JSON that is not a mapping)."""
        handler = str(endpoint["handler"] or "")
        if handler not in self._parsed:
            declared = endpoint.get("handler_signature")
            parsed = None if declared is None else json.loads(str(declared))
            self._parsed[handler] = parsed if isinstance(parsed, dict) else None
        return self._parsed[handler]


def _nullable_spellings(catalogs: Sequence[Catalog]) -> frozenset[str]:
    """Every `nullability.nullable` spelling any loaded catalog's shape model declares
    (D02 §2e), in descriptor form — the union, because a catalog with no shape model
    carries an empty block and a `Nullable` spelling is a `Nullable` spelling whichever
    model listed it (ruled 2026-09-20). Read off the same `Catalog.nullability` field
    `shapes/shape_rules.py` reads, never off the YAML a second way."""
    return frozenset(
        catalog_symbol(name)
        for catalog in catalogs
        for name in catalog.nullability.get("nullable", [])
    )


def _from_parameters(
    endpoints: list[dict[str, object]],
    catalog: Catalog,
    signatures: _Signatures,
    nullable: frozenset[str],
) -> list[dict[str, Any]]:
    """§5b, `request_params`: for each row this catalog owns, each parameter of the
    handler's signature carrying an annotation an entry names is one row — `kind` the
    entry's, `name` the first written name attribute else the parameter's own (NULL
    where the entry's `fallback_spelling` respells that, `name_of`), `value`
    NULL (an annotation names a parameter, it never demands a value), `requirement`
    what `requirement_of` reads. A parameter of one of the entry's `skip_types` — the
    whole-map bindings that name nothing — is skipped, and a parameter the scanner could
    not type is a miss rather than a claim."""
    # Entries that name a call are their engine's: it reads them off the calls a handler passed.
    params = None if catalog.style in CALL_STYLES else request_params_of(catalog)
    if params is None or not params.annotated:
        return []
    out: list[dict[str, Any]] = []
    for endpoint in endpoints:
        if endpoint.get("catalog_id") != catalog.id:
            continue
        signature = signatures.of(endpoint)
        if signature is None:
            continue
        variables = _path_variables(endpoint["path"])
        for parameter in signature.get("parameters", []):
            erased = parameter.get("erased_symbol")
            if not erased:
                continue
            for use in parameter.get("annotations", []):
                entry = params.annotated.get(use["annotation"])
                if entry is None or erased in entry.skip_types:
                    continue
                # A use with NO `args` key is one the scanner did not read — D00 §5a's
                # `unresolved: depth_limit`, where an empty `args` would be
                # indistinguishable from an annotation written with none. Nothing read,
                # nothing written: `required` here would be a claim off an attribute
                # list that was never opened.
                if "args" not in use:
                    continue
                args = use["args"]
                name = name_of(parameter, args, entry)
                # A name that is one of the row's own path variables is bound from the
                # path — Vert.x's `getParam` serves both alike (CP-25 row 12) — and is
                # not a query parameter; the entry says so with `skip_path_variables`.
                if entry.skip_path_variables and name in variables:
                    continue
                out.append(
                    _entry(
                        endpoint,
                        kind=entry.kind,
                        name=name,
                        value=None,
                        requirement=requirement_of(parameter, args, entry, erased, nullable),
                        resolution="resolved" if name is not None else "unresolved",
                        evidence="compiler",
                    )
                )
    return out


def _path_variables(path: object) -> frozenset[str]:
    """The variables a row's `path` declares, spelled `{name}` (`{name: regex}`, or with
    the `?`/`...` suffixes a combinator's `{id?}`/`{rest...}` carry — A6) or `:name`
    (Vert.x). The same rule §5d's `skip_path_variables` gives handler reads."""
    if not isinstance(path, str):
        return frozenset()
    return frozenset(
        name.rstrip("?.") for pattern in _PATH_VARIABLES for name in pattern.findall(path)
    )


# `{name}`, `{name: regex}`, `{name?}`, `{rest...}` — and Vert.x's `:name`.
_PATH_VARIABLES = (
    re.compile(r"\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\?|\.\.\.)?)\s*(?::[^}]*)?\}"),
    re.compile(r":([A-Za-z_][A-Za-z0-9_]*)"),
)


def _from_mapping_attributes(
    endpoints: list[dict[str, object]], catalog: Catalog, workspace: Workspace
) -> list[dict[str, Any]]:
    """§5c, the mapping's own `params`/`headers` attributes
    (`mapping.request_requirement_attrs`, attribute → kind): every expression written on
    the handler's mapping annotation OR its type's is one row — `ParamsRequestCondition.
    combine` UNIONS the two sets, and so does this. The expressions are read exactly where
    `routing_conflicts` reads them for the conflict check — `discriminators_of` over the
    EFFECTIVE annotation set, so a composed or inherited mapping's attributes count here
    as they count there — with the catalog's attribute names in the place of its
    `discriminators`. Each expression is parsed as the framework's own constructor parses
    it (`_expression`, CP-25 row 13); a header expression naming `Accept` or
    `Content-Type` is skipped (A4, CP-25 row 4: the framework routes those two into
    produces/consumes and never registers them as header conditions)."""
    attrs = _request_requirement_attrs(catalog)
    if not attrs:
        return []
    mine = [
        endpoint
        for endpoint in endpoints
        if endpoint.get("catalog_id") == catalog.id and endpoint.get("handler") is not None
    ]
    if not mine:
        return []
    annotations = effective_annotation_uses(workspace, catalog)
    mapping = {**catalog.matches["mapping"], "discriminators": sorted(attrs)}
    out: list[dict[str, Any]] = []
    # One read per handler (GUIDELINES §8.7): a verbless mapping is one handler and eight
    # rows.
    expressions_of: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {}
    for endpoint in mine:
        handler = bare_descriptor(str(endpoint["handler"]))
        if handler not in expressions_of:
            expressions_of[handler] = discriminators_of(mapping, annotations, handler)
        for attribute, expressions in expressions_of[handler]:
            kind = attrs[attribute]
            for expression in expressions:
                parsed = _expression(expression)
                if parsed is None:
                    continue
                name, value, requirement = parsed
                if kind == "header" and name.lower() in _NEGOTIATION_HEADERS:
                    continue
                out.append(
                    _entry(
                        endpoint,
                        kind=kind,
                        name=name,
                        value=value,
                        requirement=requirement,
                        resolution="resolved",
                        evidence="compiler",
                    )
                )
    return out


def _expression(expression: str) -> tuple[str, str | None, str] | None:
    """`(name, value, requirement)` for one `params`/`headers` expression, parsed as
    `AbstractNameValueExpression(String)` parses it (spring-webmvc 6.1.6, CP-25 row 13):
    the FIRST `=` splits name from value; with no `=`, a leading `!` negates; with one, a
    `!` immediately before it negates. Un-negated is `required` — with the value where one
    is written, the empty string included. Negated with no value is `absent`: the
    framework refuses a request that carries the name. Negated with a value is
    `optional`: the framework serves the request whenever the value is not the one
    written, an absent name included, and the excluded value has no column (stated on
    the catalogs). None for an expression with no name — the framework constructs it and
    it can match nothing a client sends; writing it would be a nameless requirement."""
    separator = expression.find("=")
    if separator == -1:
        negated = expression.startswith("!")
        name, value = (expression[1:] if negated else expression), None
    else:
        negated = separator > 0 and expression[separator - 1] == "!"
        name = expression[: separator - 1] if negated else expression[:separator]
        value = expression[separator + 1 :]
    if not name:
        return None
    if not negated:
        return name, value, "required"
    return name, None, "absent" if value is None else "optional"


def _request_requirement_attrs(catalog: Catalog) -> dict[str, str]:
    """The catalog's `mapping.request_requirement_attrs` — attribute name → `kind` — or
    empty where the mapping declares none. Closed vocabulary, refused naming the file, as
    `request_params` is."""
    mapping = catalog.matches.get("mapping")
    if not isinstance(mapping, dict) or "request_requirement_attrs" not in mapping:
        return {}
    declared = mapping["request_requirement_attrs"]
    where = f"loading catalog {catalog.source}: `mapping.request_requirement_attrs`"
    if not isinstance(declared, dict):
        raise CatalogError(f"{where} must be a mapping of attribute name to kind, got {declared!r}")
    attrs: dict[str, str] = {}
    for attribute, kind in declared.items():
        if not isinstance(attribute, str) or not attribute:
            raise CatalogError(f"{where} keys are attribute names, got {attribute!r}")
        if kind not in KINDS:
            raise CatalogError(f"{where} `kind` must be one of {sorted(KINDS)}, got {kind!r}")
        attrs[attribute] = str(kind)
    return attrs


# The two header names `HeadersRequestCondition.parseExpressions` drops (A4, CP-25 row 4),
# compared case-insensitively as it compares them. Media negotiation is the endpoint row's
# own `consumes`/`produces`, never a header requirement.
_NEGOTIATION_HEADERS = frozenset({"accept", "content-type"})


def _from_reads(resolve: Resolve, endpoints: list[dict[str, object]]) -> list[dict[str, Any]]:
    """§5d, `request_reads`: what each inbound row's HANDLER BODY reads off the request,
    one row per read. The entries of every loaded catalog are unioned and matched against
    every inbound row's handler — by handler, not by catalog (§5d): a framework declares
    its list once and the rows a sibling catalog derives on the same handler type get the
    same reads. A body calling another framework's read API matches that framework's
    entry too — a Spring handler taking `HttpServletRequest` gets its `getParameter`/
    `getHeader` calls recorded through the Servlet catalogs' entries, every catalog
    loading on every resolve — and the row is true: the handler reads the value,
    `requirement` NULL (CP-25 rows 16–17). A WRONG cross-framework row cannot happen,
    `owner`/`via` naming the API type the read is made on. The body is scanned ONCE per
    handler and its sites are indexed by caller ONCE for the whole pass (GUIDELINES §8.7).

    A read's `requirement` is the entry's, NULL where the entry declares none (A3: a
    bare read states that the handler reads the value and nothing about what the
    framework does without it); `then` lifts it where the read's result reaches the
    named method — the framework's own throwing accessor. A name that is not a string
    literal is a row with `name` NULL, `resolution: unresolved` (§5a). The handler body
    only, never a method it delegates to — stated on the catalogs."""
    entries = [each for each in resolve.kept(request_reads) if each[1].kind != METHOD_READ]
    if not entries:
        return []
    handlers = {str(e["handler"]) for e in endpoints if e.get("handler") is not None}
    if not handlers:
        return []
    by_caller: dict[str, list[dict[str, Any]]] = {}
    for site in effective_call_sites(resolve.workspace):
        caller = str(site["caller"])
        if caller in handlers:
            by_caller.setdefault(caller, []).append(site)
    out: list[dict[str, Any]] = []
    reads_of: dict[str, list[Read]] = {}
    for endpoint in endpoints:
        handler = endpoint.get("handler")
        if handler is None:
            continue
        if str(handler) not in reads_of:
            reads_of[str(handler)] = scan(by_caller.get(str(handler), []), entries)
        variables = _path_variables(endpoint["path"])
        for read in reads_of[str(handler)]:
            if read.skip_path_variables and read.name in variables:
                continue
            if read.only_catalog is not None and read.only_catalog != endpoint.get("catalog_id"):
                continue
            out.append(
                _entry(
                    endpoint,
                    kind=read.kind,
                    name=read.name,
                    value=None,
                    requirement=read.requirement,
                    resolution="resolved" if read.name is not None else "unresolved",
                    evidence="compiler",
                )
            )
    return out


PASS = Pass(
    "record_request_requirements",
    record_request_requirements,
    after=(
        After(
            "apply_protocol_hints",
            "an entry names its row by columns that pass rewrites, `protocol` among them",
        ),
    ),
)
