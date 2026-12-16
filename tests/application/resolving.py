"""The resolver's steps as a test calls them, on a workspace and the catalogs it names: each
call is a run of its own (`resolve/base/run.py`), so a test says what it reads and no test
builds a run by hand.

Its own module, for the reason `fixture_module.py` states."""

from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve import values
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.passes import endpoints
from sextant.application.resolve.passes.endpoints import SkippedCatalog
from sextant.application.resolve.shapes import chains, contracts, expansion, parse_binding
from sextant.application.resolve.shapes.chain_context import ChainEnd


def derive_endpoints(
    workspace: Workspace, catalogs: Sequence[Catalog], capabilities: Collection[str]
) -> list[SkippedCatalog]:
    """The catalogs a run over `catalogs` skipped; its rows are in the workspace."""
    return endpoints.derive_endpoints(Resolve(workspace, catalogs, capabilities))[0]


def run_engine[T](
    derive: Callable[[Resolve, Catalog], T],
    workspace: Workspace,
    catalog: Catalog,
    catalogs: Sequence[Catalog] | None = None,
) -> T:
    """`derive`, an engine's `run` or `gaps`, for `catalog` in a run over `catalogs` (that
    one catalog where none are named)."""
    return derive(Resolve(workspace, [catalog] if catalogs is None else catalogs), catalog)


def chain_ends(
    workspace: Workspace, catalog: Catalog, *args: Any, **named: Any
) -> Iterator[ChainEnd]:
    return chains.chain_ends(Resolve(workspace, [catalog]), catalog, *args, **named)


def derive_shapes(
    workspace: Workspace, catalog: Catalog, *args: Any, **named: Any
) -> expansion.ExpandedShapes:
    return expansion.derive_shapes(Resolve(workspace, [catalog]), catalog, *args, **named)


def derive_endpoint_shapes(
    workspace: Workspace, catalogs: list[Catalog], capabilities: set[str]
) -> expansion.ExpandedShapes:
    run = Resolve(workspace, catalogs, capabilities)
    return contracts.derive_endpoint_shapes(run, catalogs, capabilities)


def bind_parse_calls(workspace: Workspace, catalogs: list[Catalog]) -> parse_binding.ParseBindings:
    return parse_binding.bind_parse_calls(Resolve(workspace, catalogs), catalogs)


def stating(**stated: Any) -> Catalog:
    """A catalog that derives nothing and states `stated`, words every catalog of a source
    carries (`Catalog.not_hand_offs`, `Catalog.returns_arguments` …)."""
    return Catalog(
        id="stated",
        style="",
        protocol="",
        direction="",
        requires=(),
        matches={},
        source=Path("stated.yml"),
        **stated,
    )


def value_index(workspace: Workspace, **stated: Any) -> ValueIndex:
    """The index over `workspace`, with the catalogs' inputs as the test states them."""
    return values.value_index(Resolve(workspace, [stating(**stated)]))


def resolve_site(
    workspace: Workspace,
    site: Mapping[str, Any],
    index: ValueIndex | None = None,
    *args: Any,
    **named: Any,
) -> list[values.Binding]:
    """One site resolved over `index`, or over the workspace's own with no catalog's inputs."""
    return values.resolve_site(index or value_index(workspace), site, *args, **named)
