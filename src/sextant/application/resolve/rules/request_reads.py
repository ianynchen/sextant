"""Reads the requirements a handler body's own reads state."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.rules.parameter_annotations import KINDS
from sextant.application.resolve.shapes.rooting import catalog_symbol

# A `request_reads` entry may also read a field of a form body, where the API names the form
# as one (`request.POST`; approved 2026-11-30).
_READ_KINDS = KINDS | {"form"}
# A read of the request's METHOD (`request.method`, approved 2026-11-23, spec
# 2026-11-23-python-django-redesign §2 item 13): it names no parameter, so it takes no
# `name_arg` and gives no metadata row. The route engine reads it to know that a handler
# serving any method looks at the method (`method_reads`).
METHOD_READ = "method"


@dataclass(frozen=True)
class Then:
    """`then`: the requirement where a later call named `method` is made on the read's result
    (Javalin's `Validator#get()`)."""

    method: str
    requirement: str


@dataclass(frozen=True)
class RequestRead:
    """One `request_reads` entry (spec 2026-09-19 §5d): a call that reads the request. Every
    type is a symbol, as a call site writes it."""

    method: str
    # One name can read the request and set the response at two argument counts (F7).
    arity: int
    kind: str
    # The call's own type, or the call that produced its receiver, `(owner, method)`: one of the
    # two, and the other is None.
    owner: str | None
    via: tuple[str, str] | None
    # None for a read of the request's method, which names no parameter.
    name_arg: int | None
    # Only where the API itself refuses the request; None says nothing about it (A3).
    requirement: str | None
    then: Then | None
    # The exception whose constructor is handed the read's name, where the throwing accessor is
    # INLINED into the caller and only that is left of it (Ktor's `getOrFail`).
    required_when_thrown: str | None
    # A name that is one of the row's own path variables is no parameter.
    skip_path_variables: bool


@dataclass(frozen=True)
class Read:
    """One matched read in a handler body, before the row's own path is consulted."""

    kind: str
    name: str | None
    requirement: str | None
    skip_path_variables: bool
    # The catalog of the entry, where the read was matched on a parameter whose class the
    # facts do not name: such a read is the request's only in a handler of that framework (a
    # `c.headers.get(...)` on a client object another framework hands its handler is not).
    only_catalog: str | None = None


def scan(body: list[dict[str, Any]], entries: Sequence[tuple[str, RequestRead]]) -> list[Read]:
    """Every read in one handler body an entry names, each entry with its catalog's id and none
    of them a read of the method, which names no parameter. An `owner` entry matches on the
    site's own `(owner, name, arity)`; a `via` entry on `(name, arity)` plus the site
    whose `result` is this site's `receiver` — the call that PRODUCED the value being
    read, one step (`producing_site`), the way the combinator's `scope_of` keys a
    body's values. `then` asks the reverse question of the matched site's own `result`:
    is it the receiver of a later call named `then.method`? `required_when_thrown` asks a
    third: does this body construct the named exception type with this read's own name
    as its first argument — the shape an INLINED throwing read leaves behind (the
    framework's `get ; ifnonnull ; new MissingRequestParameterException(name) ; athrow`
    compiled into the caller). The name must be EQUAL: a body throwing for another name
    says nothing about this read."""
    by_result: dict[int, dict[str, Any]] = {}
    receivers_of: dict[int, set[str]] = {}
    # exception type → the string literals its constructors are handed at position 0
    # in this body (`required_when_thrown`): an inlined throwing read leaves the
    # framework's own `new <Exception>(name)` in the handler, with the read's name.
    thrown_for: dict[str, set[str]] = {}
    for site in body:
        if site["result"] is not None:
            by_result.setdefault(int(site["result"]), site)
        if site["receiver"] is not None and site["name"] is not None:
            receivers_of.setdefault(int(site["receiver"]), set()).add(str(site["name"]))
        if site["name"] == "<init>" and site["arguments"]:
            first = site["arguments"][0]
            if first.get("kind") == "string" and isinstance(first.get("value"), str):
                thrown_for.setdefault(str(site["owner"]), set()).add(first["value"])
    reads: list[Read] = []
    for site in body:
        if site["name"] is None:
            continue
        arity = len(site["arguments"])
        for catalog_id, entry in entries:
            if entry.method != site["name"] or entry.arity != arity:
                continue
            producer = None
            if entry.via is None:
                if entry.owner != site["owner"]:
                    continue
            else:
                producer = (
                    None if site["receiver"] is None else by_result.get(int(site["receiver"]))
                )
                if producer is None or not (
                    (producer["owner"], producer["name"]) == entry.via
                    or _on_an_unnamed_parameter(producer, entry.via[1])
                ):
                    continue
            unnamed = producer is not None and producer["owner"] is None
            requirement = entry.requirement
            if (
                entry.then is not None
                and site["result"] is not None
                and entry.then.method in receivers_of.get(int(site["result"]), ())
            ):
                requirement = entry.then.requirement
            assert entry.name_arg is not None
            argument = site["arguments"][entry.name_arg]
            name = argument.get("value") if argument.get("kind") == "string" else None
            if not isinstance(name, str):
                name = None
            thrown = entry.required_when_thrown
            if thrown is not None and name is not None and name in thrown_for.get(thrown, ()):
                requirement = "required"
            if site.get("guards"):
                # A read under a test (`if request.method == 'POST': request.POST['name']`)
                # runs for some requests only: the handler reads the value, and nothing says
                # every request needs it. Only a scanner that records the tests around a call
                # writes `guards`.
                requirement = None
            reads.append(
                Read(
                    kind=entry.kind,
                    name=name,
                    requirement=requirement,
                    skip_path_variables=entry.skip_path_variables,
                    only_catalog=catalog_id if unnamed else None,
                )
            )
    return reads


def _on_an_unnamed_parameter(producer: dict[str, Any], name: str) -> bool:
    """Whether `producer` is the read `name` made, with no argument, on a parameter of the
    body whose class the facts do not name (`def view(request): request.GET`): the rule a
    `kind: method` read has (`fluent/request_flow.py::request_flow_of`). Only a language whose
    parameters may carry no type writes such a call; a JVM call always names its owner."""
    return (
        producer["owner"] is None
        and producer["name"] == name
        and producer.get("receiver_parameter") is not None
        and not producer["arguments"]
    )


def method_reads(catalog: Catalog) -> frozenset[tuple[str, str]]:
    """The catalog's `kind: method` reads, `(owner, name)` each: the reads of the request's
    method a handler body may make."""
    return frozenset(
        (entry.owner, entry.method)
        for entry in request_reads_of(catalog)
        if entry.kind == METHOD_READ and entry.owner is not None
    )


def request_reads(resolve: Resolve) -> tuple[tuple[str, RequestRead], ...]:
    """Every catalog's `request_reads` entries in catalog order, each with its catalog's id. Ask
    with `resolve.kept(request_reads)`."""
    return tuple(
        (catalog.id, entry) for catalog in resolve.catalogs for entry in request_reads_of(catalog)
    )


def request_reads_of(catalog: Catalog) -> tuple[RequestRead, ...]:
    """One catalog's `request_reads` entries, checked, in the order of the file. Closed
    vocabulary, refused naming the file, for `request_params`' reason: a misspelt `name_args`
    read as absent would make every read nameless."""
    declared = catalog.matches.get("request_reads")
    if declared is None:
        return ()
    where = f"loading catalog {catalog.source}: `request_reads`"
    if not isinstance(declared, list):
        raise CatalogError(f"{where} must be a list of entries, got {declared!r}")
    return tuple(_request_read(entry, where) for entry in declared)


def _request_read(entry: object, where: str) -> RequestRead:
    if not isinstance(entry, dict) or not set(entry) <= _REQUEST_READS_KEYS:
        raise CatalogError(
            f"{where} entries carry only {'/'.join(sorted(_REQUEST_READS_KEYS))}, got {entry!r}"
        )
    if entry.get("kind") == METHOD_READ:
        if (
            set(entry) != {"owner", "method", "arity", "kind"}
            or not isinstance(entry["owner"], str)
            or not isinstance(entry["method"], str)
            or not entry["method"]
            or entry["arity"] != 0
            or isinstance(entry["arity"], bool)
        ):
            raise CatalogError(
                f"{where} a `kind: {METHOD_READ}` entry is `{{owner, method, arity: 0, kind}}`, "
                f"got {entry!r}"
            )
        return RequestRead(
            method=entry["method"],
            arity=0,
            kind=METHOD_READ,
            owner=catalog_symbol(entry["owner"]),
            via=None,
            name_arg=None,
            requirement=None,
            then=None,
            required_when_thrown=None,
            skip_path_variables=False,
        )
    for key in ("method", "arity", "name_arg", "kind"):
        if key not in entry:
            raise CatalogError(f"{where} entry lacks `{key}`: {entry!r}")
    if ("owner" in entry) == ("via" in entry):
        raise CatalogError(f"{where} entry names exactly one of `owner`/`via`: {entry!r}")
    if entry["kind"] not in _READ_KINDS:
        raise CatalogError(
            f"{where} `kind` must be one of {sorted(_READ_KINDS)}, got {entry['kind']!r}"
        )
    if not isinstance(entry["method"], str) or not entry["method"]:
        raise CatalogError(f"{where} `method` must be a method name: {entry!r}")
    thrown = entry.get("required_when_thrown")
    if thrown is not None and (not isinstance(thrown, str) or not thrown):
        raise CatalogError(
            f"{where} `required_when_thrown` must be an exception type name: {entry!r}"
        )
    for key in ("arity", "name_arg"):
        if not isinstance(entry[key], int) or isinstance(entry[key], bool) or entry[key] < 0:
            raise CatalogError(f"{where} `{key}` must be a non-negative integer: {entry!r}")
    if entry["name_arg"] >= entry["arity"]:
        raise CatalogError(f"{where} `name_arg` must be below `arity`: {entry!r}")
    requirement = entry.get("requirement")
    if requirement is not None and requirement not in _READ_REQUIREMENTS:
        raise CatalogError(
            f"{where} `requirement` must be one of {sorted(_READ_REQUIREMENTS)}, "
            f"got {requirement!r}"
        )
    skip_variables = entry.get("skip_path_variables", False)
    if not isinstance(skip_variables, bool):
        raise CatalogError(f"{where} `skip_path_variables` must be true or false: {entry!r}")
    then = entry.get("then")
    if then is not None and (
        not isinstance(then, dict)
        or set(then) != {"method", "requirement"}
        or not isinstance(then["method"], str)
        or then["requirement"] not in _READ_REQUIREMENTS
    ):
        raise CatalogError(
            f"{where} `then` is `{{ method, requirement }}` with a requirement in "
            f"{sorted(_READ_REQUIREMENTS)}: {entry!r}"
        )
    via = entry.get("via")
    if "via" in entry and (
        not isinstance(via, dict)
        or set(via) != {"owner", "method"}
        or not all(isinstance(part, str) and part for part in via.values())
    ):
        raise CatalogError(f"{where} `via` is `{{ owner, method }}`, got {via!r}")
    return RequestRead(
        method=entry["method"],
        arity=entry["arity"],
        kind=str(entry["kind"]),
        owner=catalog_symbol(str(entry["owner"])) if via is None else None,
        via=None if via is None else (catalog_symbol(via["owner"]), via["method"]),
        name_arg=entry["name_arg"],
        requirement=requirement,
        then=None if then is None else Then(then["method"], then["requirement"]),
        required_when_thrown=None if thrown is None else catalog_symbol(thrown),
        skip_path_variables=skip_variables,
    )


# Every key a `request_reads` entry may carry (spec 2026-09-19 §5d): what each says is at
# `RequestRead`.
_REQUEST_READS_KEYS = frozenset(
    {
        "owner",
        "via",
        "method",
        "arity",
        "name_arg",
        "kind",
        "requirement",
        "then",
        "required_when_thrown",
        "skip_path_variables",
    }
)
# What a read may state about the framework: `required` or `optional`, never `binder` (an
# annotation's word) and never `absent` (a route-tree word — no read API demands absence).
_READ_REQUIREMENTS = frozenset({"required", "optional"})
