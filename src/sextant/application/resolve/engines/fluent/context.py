"""Holds the records the fluent engine's readers pass to one another."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.rules.parameter_rules import ParameterRules
from sextant.application.resolve.rules.registration_conditions import Conditions, Existence
from sextant.application.resolve.shapes.call_facts import CallFacts, CarrierRules, FieldFacts
from sextant.application.resolve.shapes.chain_entries import ChainWords, Root
from sextant.application.resolve.shapes.client_base_key import ClientBase
from sextant.application.resolve.shapes.expansion import ModelFields
from sextant.application.resolve.shapes.mount_places import ANY_ROUTER, Place, Prefix, weaker
from sextant.application.resolve.shapes.mounts import MountReader
from sextant.application.resolve.values import Path
from sextant.domain.closed_sets import Resolution


@dataclass(frozen=True)
class EntryPoints:
    """What a `root_kind: entry_point` catalog's chains read beside the walk (design
    2026-11-06-reading-decorators §3c, §4): the catalog's `path_fallback` and each root's
    own, the method symbols a handler's bare name joins to, and the programs the module's
    build names (`programs_of`)."""

    fallback: dict[str, Any] | None
    # `(owners, method, fallback)` of each root entry declaring a `path_fallback` of its own.
    root_fallbacks: tuple[tuple[tuple[str, ...], str, dict[str, Any]], ...]
    method_symbols: Mapping[str, str]
    programs: Mapping[tuple[str, int], str]

    def fallback_of(self, root: Mapping[str, Any]) -> dict[str, Any] | None:
        """The `path_fallback` of the first root entry the call `root` matches, where that
        entry declares one, else the catalog's."""
        for owners, method, fallback in self.root_fallbacks:
            if root.get("owner") in owners and root.get("name") == method:
                return fallback
        return self.fallback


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
    # What the catalog says about its chains, each root's owners as the catalog names them
    # (`_changed_router` asks for the declared class itself); `roots` has them widened.
    chain: ChainWords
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
    # Spec 2026-10-26 §3a: the static fields that name a verb (`verb_values.fields`),
    # keyed on `(owner, field name)` — what an `http_method: argN` capture reads when
    # its argument is a static field (`enum`- or `field`-kind, D00 §5). Empty for a
    # catalog declaring none.
    verb_fields: dict[tuple[str, str], str]
    # Spec 2026-10-26 §3c: where the executing CLIENT's base address is set
    # (`matches.client_base`, read by `shapes.client_base_key.client_base_of`) — a relative
    # address is relative to it. None for every catalog not declaring it, whose relative
    # address reads as it always has.
    client_base: ClientBase | None = None
    # DR-6 (Vert.x spec §3a). `matches.refuses_unrooted_path`: the framework THROWS on a
    # served path that is empty or has no leading `/`, where another repairs it, so a
    # resolved path of that shape is filed in `refusals` and derives no row. False for
    # every catalog not declaring it, whose paths are repaired as they always were.
    refuses_unrooted: bool = False
    refusals: dict[tuple[str, str | None, str | None], dict[str, Any]] | None = None
    # The catalog's roots, so a refusal is filed under the verb its ROOT named
    # (`root_verb`): the framework throws when the route is made, before any later step. Each
    # with the types that inherit its method beside the owners the catalog names (`with_heirs`).
    roots: Sequence[Root] = ()
    # Vert.x spec §3a. `matches.verbless_serves`: what a chain that never captured a verb
    # serves — `any` (`ANY_METHOD`) for a framework whose route with no verb answers every
    # verb, written on the row as `method_kind` beside its NULL method. None for every
    # catalog not declaring it, whose verbless row says nothing about verbs.
    verbless_serves: str | None = None
    # `matches.pathless_serves`: the path a chain that never captured an address serves, in
    # the framework's own spelling (`/*`). None for every catalog not declaring it, whose
    # address-less chain reads as an unread address.
    pathless_serves: str | None = None
    # `matches.path_join` (`inbound_routes.path_join_of`): how the framework joins a prefix and
    # a path, which says too whether it cleans the path it serves. None for verbatim.
    path_join: str | None = None
    # `matches.path_prefix` (the `annotation_driven` word, plan 2026-11-22 Task 2): a literal
    # in front of every inbound address, outermost mount prefix included, joined by the
    # catalog's `path_join`. None for every catalog not declaring it.
    path_prefix: str | None = None
    # `matches.dispatch` and `matches.bypassed_by` (the `supertype_dispatch` words, plan
    # 2026-11-22 Task 5), for a root whose handler is a class below the catalog's `supertype`
    # (`HANDLER_THROUGH`). None for every catalog declaring none.
    class_dispatch: "ClassDispatch | None" = None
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
    # `matches.request_params` on an inbound catalog whose entries name the marker calls a
    # handler's parameters carry (plan 2026-11-08-python-fastapi-inbound N3, N4), read on each
    # row with the request body (`row_parameters`). None for every other catalog.
    parameter_rules: ParameterRules | None = None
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


@dataclass(frozen=True)
class ClassDispatch:
    """`matches.dispatch` (`{name, method}`, a method of the class and the verb it serves) and
    `matches.bypassed_by` (`{name}`), read for a handler that is a class below `supertype`."""

    # `(name, method, item, path)`: no name is a route no method of the class answers (its row
    # names no handler); no method is a route that serves as the catalog's verbless row does;
    # `path` is a fixed part after the item part (approved 2026-11-30).
    verbs: tuple[tuple[str | None, str | None, bool, str | None], ...]
    bypassed: tuple[str, ...]
    # `item_segment`: the path part of one item, put after the registered path for a
    # `dispatch` entry or a `member_routes` row that serves an item (`item: true`); and
    # `path_suffix`, the text the framework puts after every path it builds. None where the
    # catalog declares neither: the registered path is the route's.
    item_segment: str | None = None
    path_suffix: str | None = None
    # `member_routes` (`{fqn, method_from, path_from, item_from}`): a decorator on a method of
    # the class that makes the method a route of its own below the registered path.
    members: tuple[Mapping[str, Any], ...] = ()
    # `changed_by` (`{name}`): a method that builds the routes of the class. Where a class of
    # the module defines one, the table is changed in a way not read: no row is surer than
    # `partial` (approved 2026-12-01).
    changed: tuple[str, ...] = ()
