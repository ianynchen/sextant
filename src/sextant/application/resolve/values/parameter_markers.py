"""The calls that mark each parameter (plan 2026-11-08-python-fastapi-inbound Task 4, N1, N2;
ruling R14).

A `def` evaluates a parameter's default and its annotation in the body that runs it (D00 §5a).
A framework that reads a parameter's meaning off those values reads the CALL that made each:
the call that produced the default, and the call that produced each `Annotated` metadata
element. This pass names those calls, one `Marker` per path, and nothing about what they
mean: which calls a framework reads is catalog data (Tasks 7 and 8).

**Every value is read by the producer reader** (`PRODUCER`, the walk of `values.producer_paths`,
started inside the walk that asked: `Walk.inside`, `ends_with_paths`), the walk every reader
takes, so an alias is followed wherever it is (a module field, another file's field, an alias
of an alias), as is a helper that returns the call and each branch of a conditional. No other
walk exists.

- The default's producing call: the path's end, where the walk ends at a call (a library call
  whose body was not read, or a construction: `fastapi.params.Depends(f)` makes its value as
  `fastapi.param_functions.Depends(f)` does, and the walk stops at every construction a site
  makes, `_constructions`).
- An annotation is `Annotated[T, m1, m2]` where its value is the static call
  `<form>#__class_getitem__` of `typing/Annotated#` or `typing_extensions/Annotated#` (ruling
  R8): the paths to that call, then each metadata argument's producing call, in written order.
  A first argument that is itself an `Annotated` form is flattened into it, as Python does:
  its metadata come first.

A path that ends anywhere else — a literal, a value the walk cannot read — gives no marker, and
its reason stays the walk's (`terms.REASONS`).

**Built once per `ValueIndex` (R14)**, as a fold of it (`markers_read`): the producer reader
reads `call_edges` and `value_edges`, which are derived, so `Workspace.once` cannot hold it,
and the index is the one built with the catalogs' arguments. The signature takes that index,
so nothing can reach this before it exists. The alias walks are shared across parameters
through the index's upward paths (R39), so each alias is read once."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from sextant.application.resolve.base.value_index import Code, Kept, ValueIndex, constructed
from sextant.application.resolve.values import (
    EXTERNAL,
    PRODUCER,
    Path,
    Producer,
    held_at_end,
    producer_paths,
)
from sextant.application.resolve.values.paths import ends_with_paths
from sextant.application.resolve.values.recipes import recipe_calls_of
from sextant.application.resolve.values.rows import defining_body
from sextant.application.resolve.values.walking import Walking

# The type form whose subscript carries metadata (D00 §5a, ruling R8: both spellings).
ANNOTATED_FORMS = frozenset(
    {
        ("typing/Annotated#", "__class_getitem__"),
        ("typing_extensions/Annotated#", "__class_getitem__"),
    }
)
# The readers' keys in the index's shared upward paths (`producer_paths(..., shared=)`): one per
# stop set, since a path's end depends on it.
_DEFAULT_READER = "parameter_markers:default"
_FORM_READER = "parameter_markers:form"
_LIST_READER = "parameter_markers:list"


@dataclass(frozen=True)
class ParameterValues:
    """What a parameter's `def` evaluates for it (D00 §5a, N1): its `default` and its
    `annotation_value`, each an entry of the argument grammar, and `body`, the method whose
    frame resolves them (`defining_body`): None where the naming rule names two."""

    body: str | None
    default: Mapping[str, Any] | None
    annotation: Mapping[str, Any] | None


def parameter_values(code: Code) -> Mapping[tuple[str, int], ParameterValues]:
    """Each parameter that writes a `default` or an `annotation_value`, `(method, index)` (D00
    §5a, N1): what an unfilled argument passes (`Parameters._default`) and what
    `parameter_markers` reads. Empty for a JVM module, whose parameters write neither."""
    return code.fold(_parameter_values)


def _parameter_values(code: Code) -> dict[tuple[str, int], ParameterValues]:
    declared = code.declared.call_parameters.keys()
    return {
        key: ParameterValues(defining_body(key[0], declared), *values)
        for key, values in code.declared.evaluated.items()
    }


@dataclass(frozen=True)
class Marker:
    """One call that marks a parameter, on one path: `site` the producing call's row, `where`
    whether it made the `default` or an `Annotated` metadata element, `order` the element's
    written position among the metadata (its index after the type, the first argument; 0 for
    a default), and `path` the index of the path it was read on among that `where`'s paths.
    Markers sharing a `path` hold together; two paths are alternatives, never one list."""

    site: Mapping[str, Any]
    where: Literal["default", "annotation"]
    order: int
    path: int


@dataclass
class MarkersRead:
    """`parameter_markers`' answer for one index, a fold of it (`markers_read`)."""

    # Each parameter's markers (ruling R14), once built.
    found: Mapping[tuple[str, int], tuple[Marker, ...]] | None = None
    # Whether they are being built now: the walks that build them reach parameters, and a
    # parameter reads its recipe from here (`markers_of`).
    building: bool = False
    # The same by `(method, index)`, kept with what they were read through that a binding
    # round can change: a walk takes them from here (`markers_of`).
    kept: Kept[tuple[str, int], tuple[Marker, ...]] = field(default_factory=Kept)


def markers_read(index: ValueIndex) -> MarkersRead:
    """The place of `index`'s markers, empty until one is asked for. A binding round drops it."""
    return MarkersRead()


def parameter_markers(index: ValueIndex) -> Mapping[tuple[str, int], tuple[Marker, ...]]:
    """Each parameter's markers, `(method, index)` -> defaults' then annotations', each by
    path and in written order, for every parameter that has one. Built once per `index`
    (module docstring), by walks started inside one root walk: no position asked for them."""
    # Imported here: the walk's module imports this one.
    from sextant.application.resolve.values.core import Walk

    return built_markers(Walk(index, deps=[]), index.fold(markers_read))


def markers_of(walk: Walking, held: MarkersRead, key: tuple[str, int]) -> tuple[Marker, ...]:
    """The markers of the parameter `key`, for the walk `walk`: it depends on what they were
    read through. `held` is the index's `markers_read`.

    None while they are being built. The walks that build them stop at a call, so what a
    recipe hands a parameter is no part of where they end; they read none."""
    if held.building:
        return ()
    built_markers(walk, held)
    return held.kept.get(key, walk.deps, _none_kept)


def _none_kept() -> tuple[tuple[Marker, ...], bool]:
    """The answer for a parameter `MarkersRead.kept` holds nothing for: no markers, and no
    read."""
    return (), False


def built_markers(walk: Walking, held: MarkersRead) -> Mapping[tuple[str, int], tuple[Marker, ...]]:
    """`held.found`, built at the first ask, by walks started inside `walk`."""
    if held.found is not None:
        return held.found
    index = walk.index
    found: dict[tuple[str, int], tuple[Marker, ...]] = {}
    held.building = True
    stops = _constructions(index)
    for key, values in parameter_values(index.code).items():
        if values.body is None:
            continue
        # Kept with what they were read through that a binding round can change
        # (`MarkersRead.kept`): a walk that names its recipe depends on them too.
        markers = held.kept.get(key, walk.deps, _read, walk, values.body, values, stops)
        if markers:
            found[key] = markers
    held.found, held.building = found, False
    return found


def _read(
    walk: Walking, body: str, values: ParameterValues, stops: frozenset[tuple[str, str]]
) -> tuple[tuple[Marker, ...], bool]:
    """One parameter's markers, `values` of `body`'s frame, read by walks started inside
    `walk`."""
    markers: list[Marker] = []
    if values.default is not None:
        ends = _ends(walk, body, values.default, stops, _DEFAULT_READER)
        for path, producer in enumerate(ends):
            site = call_ended_at(walk.index, producer)
            if site is not None:
                markers.append(Marker(site=site, where="default", order=0, path=path))
    if values.annotation is not None:
        forms = _ends(walk, body, values.annotation, ANNOTATED_FORMS, _FORM_READER)
        for path, elements in enumerate(
            one for form in forms for one in _metadata(walk, form, stops)
        ):
            markers.extend(
                Marker(site=site, where="annotation", order=order, path=path)
                for order, site in enumerate(elements)
                if site is not None
            )
    return tuple(markers), True


def recipe_sites(
    markers: Sequence[Marker], calls: Collection[tuple[str, str]]
) -> tuple[Mapping[str, Any], ...]:
    """The recipe calls (`calls`, `beans.RecipeCalls`, N5) a parameter's `markers` name, as
    FastAPI reads a parameter (`analyze_param`): the last one in its `Annotated` metadata on
    each path, else its default's on each path. Each call once."""
    annotated: dict[int, Marker] = {}
    for marker in markers:
        if marker.where == "annotation" and _call_of(marker) in calls:
            held = annotated.get(marker.path)
            if held is None or marker.order > held.order:
                annotated[marker.path] = marker
    chosen = list(annotated.values()) or [
        marker for marker in markers if marker.where == "default" and _call_of(marker) in calls
    ]
    return tuple(
        {
            (str(one.site["caller"]), int(str(one.site["ordinal"]))): one.site for one in chosen
        }.values()
    )


def producing_calls(
    index: ValueIndex, site: Mapping[str, Any], slot: int, within: Path | None = None
) -> tuple[Mapping[str, Any], ...]:
    """The call each path of `site`'s argument at `slot` ends at (`call_ended_at`), the walk stopping
    at every construction and every recipe call (`recipe_calls_of`): each element of a list
    written there is a path of its own, so `dependencies=[Depends(a), Depends(b)]` gives both
    calls. `within`, a path the reader already took, keeps only the paths agreeing with it.
    Each call once."""
    found: dict[tuple[str, int], Mapping[str, Any]] = {}
    stops = _constructions(index) | frozenset(recipe_calls_of(index.code).calls)
    for producer, path in producer_paths(
        index, site, slot, replace(PRODUCER, declared=stops), shared=_LIST_READER
    ):
        if within is not None and path.joined(within) is None:
            continue
        made = call_ended_at(index, producer)
        if made is not None:
            found[(str(made["caller"]), int(str(made["ordinal"])))] = made
    return tuple(found.values())


def _call_of(marker: Marker) -> tuple[str, str]:
    """A marker's call, as `(owner, method)`."""
    return (str(marker.site.get("owner")), str(marker.site["name"]))


def _ends(
    walk: Walking,
    body: str,
    entry: Mapping[str, Any],
    declared: frozenset[tuple[str, str]],
    reader: str,
) -> list[Producer]:
    """Where each path of `entry`, a value of `body`'s frame, ends: the producer reader's walk,
    started inside `walk`, over the one-argument row that holds it (`held_at_end`)."""
    holder = held_at_end(body, entry)
    walked = walk.inside(replace(PRODUCER, declared=declared), shared=reader).at(holder, 0)
    return [producer for producer, _ in ends_with_paths(walked, walk.index)]


def _metadata(
    walk: Walking, form: Producer, stops: frozenset[tuple[str, str]]
) -> list[list[Mapping[str, Any] | None]]:
    """For one path to an `Annotated` form, each path through its metadata: one entry per
    written element, in written order, the element's producing call or None where that path
    ends at no call. One list per combination of the elements' paths, so two paths are two
    lists, never one merged list. A path that ends at no form gives none."""
    if form.caller is None or form.ordinal is None or form.identity not in ANNOTATED_FORMS:
        return []
    index = walk.index
    site = index.calls.sites.get((form.caller, form.ordinal))
    if site is None:
        return []
    arguments = site.get("arguments") or []
    # The first argument is the type; where it is an `Annotated` form itself, Python flattens
    # it, and its metadata come first. A path to anything else adds no element.
    combined: list[list[Mapping[str, Any] | None]] = [
        nested
        for producer, _ in ends_with_paths(
            walk.inside(replace(PRODUCER, declared=ANNOTATED_FORMS), shared=_FORM_READER).at(
                site, 0
            ),
            index,
        )
        for nested in (_metadata(walk, producer, stops) or [[]])
    ]
    for slot in range(1, len(arguments)):
        made = [
            call_ended_at(index, producer)
            for producer, _ in ends_with_paths(
                walk.inside(replace(PRODUCER, declared=stops), shared=_DEFAULT_READER).at(
                    site, slot
                ),
                index,
            )
        ]
        combined = [chosen + [one] for chosen in combined for one in made]
    return combined


def _constructions(index: ValueIndex) -> frozenset[tuple[str, str]]:
    """Every construction a site makes, as the walk's stops: a value an object's construction
    made ends its path at that call, which is the marker, as a call of a function is. The same
    set on every walk, so the readers' shared upward paths hold one answer."""
    return frozenset((owner, _INIT) for owner in constructed(index.code))


# A construction's name at a call site (D00 §5).
_INIT = "<init>"


def call_ended_at(index: ValueIndex, producer: Producer) -> Mapping[str, Any] | None:
    """The call a path ended at: a declared stop, or a library call whose body was not read
    (`Producer.made_by`). None for every other end."""
    if producer.caller is not None and producer.ordinal is not None:
        return index.calls.sites.get((producer.caller, producer.ordinal))
    if producer.reason == EXTERNAL and producer.made_by is not None:
        return index.calls.sites.get(producer.made_by)
    return None
