"""Holds the records the fluent engine's readers pass to one another."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.engines.fluent.words import FluentWords, PathFallback
from sextant.application.resolve.rules.registration_conditions import Conditions, Existence
from sextant.application.resolve.shapes.call_facts import CallFacts, CarrierRules, FieldFacts
from sextant.application.resolve.shapes.chain_entries import Root
from sextant.application.resolve.shapes.expansion import ModelFields
from sextant.application.resolve.shapes.mount_places import ANY_ROUTER, Place, Prefix, weaker
from sextant.application.resolve.shapes.mounts import MountReader
from sextant.application.resolve.values import Path
from sextant.domain.closed_sets import Resolution


@dataclass(frozen=True)
class EntryPoints:
    """What a `root_kind: entry_point` catalog's chains read beside the walk (design
    2026-11-06-reading-decorators §3c, §4): the catalog's `path_fallback`, the method symbols
    a handler's bare name joins to, and the programs the module's build names
    (`programs_of`)."""

    path_fallback: PathFallback
    method_symbols: Mapping[str, str]
    programs: Mapping[tuple[str, int], str]


@dataclass(frozen=True)
class RequestFlow:
    """Per method and parameter: whether the method is read off it there, the module methods
    and parameters it is handed to, and whether it is handed to a value that is called and is
    no parameter of the method (`View.as_view()(request)`: another handler)."""

    # Each with the first call that does it (its ordinal), for the question that names it.
    reads: Mapping[tuple[str, int], int]
    hands: Mapping[tuple[str, int], tuple[tuple[str, int], ...]]
    calls: Mapping[tuple[str, int], int]
    # A read whose value is only compared with written texts (`call_site.compared_with`): a
    # doubt on a wrapper's side of the path alone (`any_method_doubted`).
    compared: Mapping[tuple[str, int], int]
    # Every compared read of the method, by its body and ordinal, with the parameter it is
    # made on and the texts it is compared with (`wrapper_methods`).
    texts: Mapping[tuple[str, int], tuple[int, tuple[str, ...]]]
    # The same for a read compared with one value that is no written text
    # (`call_site.compared_to`), with that value; and the parameters the method is read off in
    # any other way.
    named: Mapping[tuple[str, int], tuple[int, Mapping[str, Any]]]
    plain: frozenset[tuple[str, int]]


@dataclass(frozen=True)
class DeriveContext:
    """Everything deriving one caller's chain ends shares — the endpoint half of what the
    walk's own context held before the walk moved to `shapes/chains.py`."""

    resolve: Resolve
    caller: str
    catalog: Catalog
    # What the catalog says, each root's owners as the catalog names them (`_changed_router`
    # asks for the declared class itself); `roots` has them widened.
    words: FluentWords
    facts: CallFacts
    carrier_rules: CarrierRules
    field_sources: FieldFacts | None
    rows: list[dict[str, Any]]
    seen: dict[tuple[str, str, str, str, str | None, str | None, str | None], "Kept"]
    # The rows of no identity `seen` holds, by the call each came from (`identities.kept_row`).
    exact: dict[tuple[Any, ...], "Kept"]
    # F5 §6.2 (W29). One entry per metadata item the chains carried — a header, a query
    # parameter — already redacted. Separate from `rows` because it is per ENTRY and a
    # chain may carry any number, which is why D01 gives it a side table rather than
    # columns.
    metadata: list[dict[str, Any]]
    # Spec 2026-09-21 §3c: the module's method symbols by bare descriptor, what a
    # captured `handler` lambda's body name is joined to — empty for a catalog declaring
    # no `handler` capture, which never reads it.
    method_symbols: dict[str, str]
    # §3b: the `fed_by` edges this run's chains wrote, one per chain that captured a
    # readable `channel_link`; inserted once by `run`, the `rows` discipline.
    bindings: list[dict[str, Any]]
    # The registrations the framework refuses (DR-6), one per route it would raise on.
    refusals: dict[tuple[str, str | None, str | None], dict[str, Any]] | None = None
    # The catalog's roots, so a refusal is filed under the verb its ROOT named
    # (`root_verb`): the framework throws when the route is made, before any later step. Each
    # with the types that inherit its method beside the owners the catalog names (`with_heirs`).
    roots: Sequence[Root] = ()
    # The walk's index, for the hop ladders (Task 9), shared with the walk
    # (`index_build.shared_index`).
    values: "ValueIndex | None" = None
    # The path the end being derived was walked back across methods by (`ChainEnd.path`,
    # ruling 5, spec 2026-10-30): its captures are read on that path alone, so each caller
    # of a shared helper reads its own arguments. None for a chain walked from its root.
    path: Path | None = None
    # The end is being derived for one caller's values (`_callers_of_url`): not split again.
    per_caller: bool = False
    # Vert.x spec §3b, for a catalog declaring `passes_on`: each handler argument's outcome
    # (`judge`), the inbound rows held back until every chain is read so that the routes on
    # one verb and path are ordered (`settle`), and the `handler_pass_through` questions of
    # the rows whose handler is not readable here. None, None and None for every other
    # catalog, whose rows are written as they are derived, the first handler answering.
    judged: "dict[Any, Judged] | None" = None
    candidates: "list[Candidate] | None" = None
    unread: dict[tuple[str, str | None, str | None], dict[str, Any]] | None = None
    # Vert.x spec §3c, for a catalog declaring `mount`: the prefixes each route's router is
    # served under (`shapes.mounts`). None for every other catalog, and for a module with no
    # mount, whose routes serve at their root as read.
    mounts: MountReader | None = None
    # Which router a held-back route is made on and through which mounts it is served
    # (`Prefix.places`), for `settle`: the mount reader where there is one, one reading
    # routers alone otherwise. None for a catalog declaring no `mount`, whose routes are
    # ordered as if on one router.
    routers: MountReader | None = None
    unread_prefixes: dict[tuple[str, str | None, str], dict[str, Any]] | None = None
    # Why a row's method or path was not read (`not_read`, ruled 2026-11-25), filed for the
    # rows the run keeps. None for a caller that files none.
    not_read: dict[tuple[str, str | None, str | None], dict[str, Any]] | None = None
    # The root call of the end being derived (`ChainEnd.root`), for a `client_base` whose client
    # is that call's receiver (`client_arg: receiver`, Vert.x spec §3d). None otherwise.
    root: Mapping[str, Any] | None = None
    # `matches.response_fallback` (N9): where an inbound chain's `response` capture writes no
    # argument, the response is read from the handler. None for every catalog not declaring
    # it, whose unwritten response capture reads as unread, as it always has.
    response_fallback: "ResponseFallback | None" = None
    # The prefixes the end being derived serves under, read once (`derive`); None until then.
    prefixes: tuple[Prefix, ...] | None = None
    # The recipes the rows' framework runs before their handlers (`row_parameters`), as
    # `roots` rows to write (N11), and the recipe calls a `dependencies=` position names,
    # read once (`_dependency_calls`). None for a catalog that reads no parameters.
    recipe_roots: (
        dict[tuple[str, str | None, str | None, str | None, str | None, str | None], None] | None
    ) = None
    dependency_calls: dict[Any, tuple[Mapping[str, Any], ...]] | None = None
    # A model's fields as its shape model names them, for a model marked as a set of request
    # parameters (R25, `expansion.ModelFields`). None where the catalog reads no parameters or
    # its shape model reads no names off calls.
    model_fields: "ModelFields | None" = None
    # OI-368: where the calls that register a row run (`registration_conditions`), and each
    # inbound row with the alternatives of the calls that made it, written to
    # `endpoint_existence` once the rows are. None where no call of the module is under a test.
    conditions: Conditions | None = None
    registrations: list[tuple[dict[str, Any], Existence]] | None = None
    # Where a request flows in the module's code, read once per run (`request_flow_of`), for an
    # inbound catalog declaring a `kind: method` read; None for every other catalog, whose
    # any-method rows nothing doubts.
    request_flow: "RequestFlow | None" = None


class Kept:
    """The row(s) one identity published (`derive`'s dedup key), with what the first chain to
    reach it published beside the key: a later chain of the same identity changes their
    resolution, never adds a row (review 3 re-review 2, m-2)."""

    def __init__(self, published: tuple[Any, ...]) -> None:
        self.published = published
        self.differs = False
        self.rows: list[dict[str, Any]] = []

    def merged(self, published: tuple[Any, ...], resolution: str) -> None:
        """Another chain of this identity: equal in every published column, a row keeps the
        more exact resolution of the two (a row one of several handlers answers stays
        `narrowed`); different in any, every row is no surer than `partial`."""
        if published != self.published:
            self.differs = True
        for row in self.rows:
            if self.differs:
                row["resolution"] = weaker(row["resolution"], str(Resolution.PARTIAL))
            elif (
                row["resolution"] != str(Resolution.NARROWED)
                and weaker(resolution, row["resolution"]) == row["resolution"]
            ):
                row["resolution"] = resolution


@dataclass(frozen=True)
class Judged:
    """One handler argument's outcome (Vert.x spec §3b) and the handler a row names for it:
    the method the framework runs, or None for an object nothing in the module runs."""

    symbol: str | None
    outcome: str
    # Why an `unreadable` handler is, `(reason, detail)` each (`pass_through.Unread`), for
    # its question.
    unread: tuple[tuple[str, str], ...] = ()
    # Where dispatch can run several bodies and none passes on: each answering body, judged
    # on its own. One row each, `narrowed` (`settle`) — the case several handlers on one
    # route already are. Empty where one body runs.
    alternatives: tuple["Judged", ...] = ()


@dataclass(frozen=True)
class RowAddress:
    """Where one row of a chain is served, or what it calls: one verb, one destination and one
    prefix of the chain's. `accepted_path` and `served_path` give the one the row publishes."""

    direction: str
    # None for a verbless chain, and for a verb not read.
    verb: str | None
    peer: str | None
    path: str | None
    path_kind: str | None
    # The word the address was read at, not yet the row's (`row_parts`).
    resolution: str
    # The query string, which is no part of the path (`OI-151`): empty until `served_path`
    # takes it off.
    query: tuple[tuple[str, str | None], ...]
    prefix: Prefix


@dataclass(frozen=True)
class Candidate:
    """An inbound row held back until every chain is read (`settle`), with what orders it
    against the other routes on its verb and path."""

    row: dict[str, Any]
    metadata: list[dict[str, Any]]
    # The root call that made the route, `(method, ordinal)`: Vert.x numbers its routes as
    # they are made, so within one method the ordinal order IS the registration order.
    registered: tuple[str, int]
    unread: tuple[tuple[str, str], ...] | None
    # Where the route stands (`Place`): each router it is served from, outermost first, with
    # the mount route's place there, and its own `(registered, order)` last. Vert.x orders
    # routes within one router only (`OI-263`), and a mounted router's at its mount route.
    places: frozenset[Place] = frozenset({ANY_ROUTER})


@dataclass(frozen=True)
class Response:
    """What a row's response capture read: its descriptor (None for no response), whether the
    capture was read at all (`read`: checkpoint ruling I1, False drops the row to `unresolved`),
    and whether it named one type (`whole`: N9, False leaves the row no surer than `partial`)."""

    shape: str | None
    read: bool
    whole: bool = True


# A response type the framework refuses to build a response from (N9): the route is refused.
REFUSED_RESPONSE = Response(None, False)


@dataclass(frozen=True)
class ResponseFallback:
    """`matches.response_fallback` (N9): the response of a route whose response capture writes
    nothing is read from the handler's return (`from: handler_return`). `none_types` are the
    types that are no response model, each with its subtypes; `ancestors` the module's type
    hierarchy they are looked up in, and `returns` each method's declared return type."""

    none_types: frozenset[str]
    ancestors: Mapping[str, Sequence[tuple[str, str, bool]]]
    returns: Mapping[str, Any]
