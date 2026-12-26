"""Names the terms every part of the body reader shares."""

from dataclasses import dataclass
from typing import Literal

from sextant.domain.facts import CallArgument, CallTarget, TypeRef
from sextant.domain.symbols import PY_SIGNATURE
from sextant.ingress.extract.python.imports import ModuleIndex

INIT = "<init>"
CLINIT = "<clinit>"
# The name a call of a VALUE has: Python calls `type(value).__call__`.
CALL = "__call__"
# The `dynamic` site an f-string or a string `+` is: its template is a `str.format` text.
STRING = "builtins/str#"
# `"...".format(...)`, and the hole of each value in a template (D00 §5 `concat`).
FORMAT = "format"
HOLE = "{}"
# A positional argument unpacked from a sequence (`f(*args)`), by its `keyword`.
UNPACKED_POSITIONAL = "*"
# The entries unpacked from a mapping (`{**m}`), by the same.
UNPACKED_KEYWORDS = "**"


@dataclass(frozen=True)
class ParameterValues:
    """What a `def` evaluates for its parameters, by parameter name (D00 §5a `default`,
    `annotation_value`): the defaults, and the annotations that are not a plain type."""

    defaults: dict[str, CallArgument]
    annotated: dict[str, CallArgument]


@dataclass(frozen=True)
class FileContext:
    """What one file's facts are written against."""

    here: str
    is_package: bool
    index: ModuleIndex
    # `sextant-python <manager> <package> <version> `, ending in the separator.
    prefix: str
    document_id: str
    # A type file (`.pyi`): its functions' `...` bodies are written types, never code that
    # runs, so none of them returns `None` (fix round 2, `FunctionBodies.read_function`).
    stub: bool = False


@dataclass(frozen=True)
class Callee:
    """What a call names, after its receiver was read."""

    target: CallTarget
    invoke_kind: str
    receiver: int | None = None
    receiver_parameter: int | None = None
    receiver_field: str | None = None
    receiver_field_kind: Literal["instance"] | None = None
    # The whole type written for the receiver, type arguments and all, where one is.
    typed: TypeRef | None = None
    # `typed` is what a function of this file declares it returns (`Body.declared`), not
    # the receiver's own written type: it gives the call no owner.
    hinted: bool = False
    # An attribute read, with no parentheses (D00 §5 `read`).
    read: bool = False
    # The body a `dynamic` site makes (D00 §5 `implementation`): a function with captures.
    implementation: str | None = None
    # The classes an `isinstance` test narrows the receiver to, where they are several (D00
    # §5 `narrowed`, U6): the call names no owner.
    narrowed: tuple[str, ...] | None = None
    # Beside `narrowed`, the classes an exact-type test ruled out of it (D00 §5, U7).
    narrowed_exact: tuple[str, ...] | None = None
    # The several values the receiver is one of (D00 §5 `receiver_value`).
    receiver_value: CallArgument | None = None


def target(owner: str | None, name: str) -> CallTarget:
    return CallTarget(owner=owner, name=name, descriptor=PY_SIGNATURE)
