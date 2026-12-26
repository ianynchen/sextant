"""The signature a `def` or a `lambda` is written with (D00 §5a), read from its text alone."""

import ast
from collections.abc import Mapping
from dataclasses import replace

from sextant.domain.facts import Parameter, ParameterKind, Signature, TypeRef
from sextant.domain.symbols import TYPE_OF_TYPE, names_a_type
from sextant.ingress.extract.python.calls import ParameterValues
from sextant.ingress.extract.python.type_refs import ANY, UNANNOTATED
from sextant.ingress.extract.python.typing_rules import SELF, TypeScope, type_ref, written_type


def signature(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
    types: TypeScope,
    *,
    skip_first: bool,
    values: ParameterValues | None = None,
    placed: Mapping[str, TypeRef] | None = None,
) -> Signature:
    """The signature a `def` or a `lambda` is written with. `placed` are the types a `lambda`'s
    place gives its parameters, by name."""
    written = node.args
    # Each parameter with how a call fills it (D00 §5a `kind`), in the order Python lists
    # them: `self` (or `cls`) taken by the receiver is not one.
    ordered: list[tuple[ast.arg, ParameterKind]] = [
        *((a, "positional_only") for a in written.posonlyargs),
        *((a, "positional") for a in written.args),
    ]
    if skip_first and ordered:
        ordered = ordered[1:]
    ordered += [(a, "var_positional") for a in (written.vararg,) if a is not None]
    ordered += [(a, "keyword_only") for a in written.kwonlyargs]
    ordered += [(a, "var_keyword") for a in (written.kwarg,) if a is not None]
    parameters = []
    defaults = {} if values is None else values.defaults
    annotated = {} if values is None else values.annotated
    for argument, kind in ordered:
        found = (
            (placed or {}).get(argument.arg, UNANNOTATED)
            if argument.annotation is None
            else written_type(argument.annotation, types)
        )
        # A type variable erases to `Any`, as a JVM one erases to its bound. A type the
        # file does not name keeps its written text: it is not `Any`.
        unnamed = argument.annotation is not None and type_ref(argument.annotation, types) is None
        # A class object erases to the class it holds, as it did before the fact kept `type[X]`.
        erased = (
            found.arguments[0].symbol
            if found.symbol == TYPE_OF_TYPE and len(found.arguments) == 1
            else found.symbol
        )
        parameters.append(
            Parameter(
                name=argument.arg,
                type=found,
                erased_symbol=erased if names_a_type(erased) or unnamed else ANY,
                kind=kind,
                declares_default=argument.arg in defaults,
                default=defaults.get(argument.arg),
                annotation_value=annotated.get(argument.arg),
            )
        )
    returned = node.returns if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else None
    # `Self` in a method's return is kept as written (D00 §5a): it is the class the call
    # was made through, which the resolver reads per path, never the defining class.
    read_as = replace(types, self_type=SELF) if types.self_type is not None else types
    returns = written_type(returned, read_as) if returned is not None else None
    return Signature(parameters=parameters, returns=returns)
