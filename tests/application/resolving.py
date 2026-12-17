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
from sextant.application.resolve.base.run import Resolve, SkippedCatalog
from sextant.application.resolve.base.value_index import ValueIndex
from sextant.application.resolve.engines import engine_of
from sextant.application.resolve.engines.config_join.words import words_of
from sextant.application.resolve.passes import endpoints, request_requirements
from sextant.application.resolve.passes import format as format_pass
from sextant.application.resolve.passes.declared_catalogs import declared_catalogs
from sextant.application.resolve.shapes import chains, contracts, expansion, parse_binding
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_entries import chain_words


def derive_endpoints(
    workspace: Workspace, catalogs: Sequence[Catalog], capabilities: Collection[str]
) -> list[SkippedCatalog]:
    """The catalogs a run over `catalogs` skipped; its rows are in the workspace.
    As the pipeline does: every catalog read, the pass's tables emptied, then the pass."""
    resolve = Resolve(workspace, catalogs, capabilities)
    resolve.kept(declared_catalogs)
    for table in endpoints.PASS.empties:
        workspace.derive(f"{table}_reset")
    return list(endpoints.derive_endpoints(resolve).skipped)


def run_engine[T](
    derive: Callable[[Resolve, Catalog, Any], T],
    workspace: Workspace,
    catalog: Catalog,
    catalogs: Sequence[Catalog] | None = None,
) -> T:
    """`derive`, an engine's `run` or `gaps`, for `catalog` in a run over `catalogs` (that
    one catalog where none are named), with the words its engine reads in it."""
    engine = engine_of(catalog.style)
    assert engine is not None
    resolve = Resolve(workspace, [catalog] if catalogs is None else catalogs)
    return derive(resolve, catalog, engine.read(catalog))


def chain_ends(
    workspace: Workspace, catalog: Catalog, *args: Any, **named: Any
) -> Iterator[ChainEnd]:
    words = chain_words(catalog)
    return chains.chain_ends(Resolve(workspace, [catalog]), catalog, words, *args, **named)


def derive_shapes(
    workspace: Workspace, catalog: Catalog, *args: Any, **named: Any
) -> expansion.ExpandedShapes:
    return expansion.derive_shapes(Resolve(workspace, [catalog]), catalog, *args, **named)


def derive_endpoint_shapes(
    workspace: Workspace, catalogs: list[Catalog], capabilities: set[str]
) -> expansion.ExpandedShapes:
    return contracts.derive_endpoint_shapes(Resolve(workspace, catalogs, capabilities))


def bind_parse_calls(workspace: Workspace, catalogs: list[Catalog]) -> parse_binding.ParseBindings:
    return parse_binding.bind_parse_calls(Resolve(workspace, catalogs))


def record_request_requirements(workspace: Workspace, catalogs: Sequence[Catalog]) -> None:
    request_requirements.record_request_requirements(Resolve(workspace, catalogs))


def resolve_format(workspace: Workspace, catalogs: Sequence[Catalog]) -> None:
    """Only the `media_from_config` block of a catalog is read here, so that a catalog may state
    format words and no other, which its engine would refuse."""
    media = [
        words_of(catalog).media for catalog in catalogs if "media_from_config" in catalog.matches
    ]
    format_pass.resolve_format(workspace, catalogs, [block for block in media if block])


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
