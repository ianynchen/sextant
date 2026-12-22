"""The engines: one for each style of catalog (D02 §2).

A style is a module here that binds an `ENGINE` (`engine.Engine`), and its line in `ENGINES`."""

from typing import Any

from sextant.application.resolve.engines import (
    annotation_driven,
    combinator,
    config_join,
    derived_resource,
    error_advice,
    fluent,
    injected_client,
    interface_implementation,
    scheduled_call,
    scheduled_chain,
    scheduled_work,
    schema_operations,
    single_call,
    supertype_derived,
    supertype_dispatch,
)
from sextant.application.resolve.engines.engine import Engine

ENGINES: tuple[Engine[Any], ...] = (
    annotation_driven.ENGINE,
    combinator.ENGINE,
    config_join.ENGINE,
    derived_resource.ENGINE,
    error_advice.ENGINE,
    fluent.ENGINE,
    injected_client.ENGINE,
    interface_implementation.ENGINE,
    scheduled_call.ENGINE,
    scheduled_chain.ENGINE,
    scheduled_work.ENGINE,
    schema_operations.ENGINE,
    single_call.ENGINE,
    supertype_derived.ENGINE,
    supertype_dispatch.ENGINE,
)


def engine_of(style: str) -> Engine[Any] | None:
    """The engine of a catalog's `style`, or None where no engine has it."""
    return next((engine for engine in ENGINES if engine.style == style), None)
