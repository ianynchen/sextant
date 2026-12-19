"""Writes the symbol facts of what a `def` defines.

- A `def` defines a method; where a decorator's result replaces it, its name is a field too.
- A property's getter and setter are two members, `x` and `x=`. An `@overload` stub is
  type information with no body (`abstract`). Two real definitions of one name are two
  facts with one symbol, one row each.
- A decorator is written as the calls it is, never as an `annotation` fact:
  `@router.get("/x")` on `def f` is the call `router.get("/x")`, then the call of its
  result with `f` as a function reference (`lambda`) argument.
"""

import ast
from dataclasses import replace
from typing import TYPE_CHECKING

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import CallArgument, FieldWriteFact, Parameter, ParameterKind, Signature
from sextant.domain.symbols import PY_SIGNATURE, TYPE_OF_TYPE, method_descriptor, names_a_type
from sextant.ingress.extract.python.calls import INIT, ParameterValues
from sextant.ingress.extract.python.class_heads import type_parameters
from sextant.ingress.extract.python.class_objects import function_type
from sextant.ingress.extract.python.declared_types import SETTER_SUFFIX, is_setter
from sextant.ingress.extract.python.frames import Scope, known_type
from sextant.ingress.extract.python.imports import (
    Target,
    binds_as,
    holds_decorated_value,
    is_typing,
)
from sextant.ingress.extract.python.reachability import is_stub_body
from sextant.ingress.extract.python.type_refs import ANY, BUILTINS, UNANNOTATED
from sextant.ingress.extract.python.typing_rules import (
    SELF,
    TypeScope,
    own_return_type,
    type_ref,
    wire_projected,
    written_type,
)

if TYPE_CHECKING:
    from sextant.ingress.extract.python.body_reader import BodyReader


class FunctionDeclarations:
    """Writes the symbol facts of what each `def` of one file's reading defines: its method, with
    the field its name is where that name holds a decorator's result (`_decorated_name`)."""

    def __init__(self, reader: "BodyReader") -> None:
        self._reader = reader
        self._state = reader.state

    def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope) -> None:
        """Everything a `def` writes: its decorators' calls, its symbol, then its body."""
        nested = scope.frame is not None
        in_class = scope.class_path is not None and not nested
        decorators = [
            binds_as(target, self._state.context.index)
            for decorator in node.decorator_list
            for target in scope.types.lookup(decorator)
        ]
        is_static = any(t == Target(BUILTINS, "staticmethod") for t in decorators)
        # A classmethod is bound to the class, not to an instance (D00 §5a `static`): `cls`
        # is taken by the receiver as `self` is, and a call through the class fills no `cls`.
        is_class_method = any(t == Target(BUILTINS, "classmethod") for t in decorators)
        stub = any(is_typing(t, "overload") for t in decorators)
        abstract = stub or any(t == Target("abc", "abstractmethod") for t in decorators)
        name = node.name
        kind = ConstructKind.METHOD
        if nested:
            name = self._reader.bodies.nested_name(node, scope)
        elif in_class and name == "__init__":
            name, kind = INIT, ConstructKind.CONSTRUCTOR
        elif in_class and is_setter(node):
            name = name + SETTER_SUFFIX
        descriptor = method_descriptor(scope.owner, name, PY_SIGNATURE)
        callees = self._reader.calls.decorators(node, scope)
        # The defaults, then the annotations that are not a plain type, are read where the
        # function is defined, before it is decorated.
        values = self._reader.bodies.parameter_values(node.args, scope)
        if nested:
            self._reader.bodies.method_known(descriptor, scope.owner, name)
        made_function = self._reader.bodies.closure(node, descriptor, scope)
        generic = scope.types.with_type_parameters(node.type_params)
        written = None if node.returns is None else own_return_type(node.returns, generic)
        applied = self._reader.calls.apply(callees, made_function, scope, function_type(written))
        self._reader.bodies.bind_nested(node.name, applied, scope)
        if not nested and holds_decorated_value(
            node, scope.types.lookup, self._state.context.index
        ):
            # `f = dec(f)` (design 2026-11-06-reading-decorators §3e): the name is a field of
            # the module or the class, written from the outermost decorator's result.
            self._decorated_name(node, applied, scope)
        if not nested and not in_class:
            self._reader.module_types.module_write(node.name, applied, scope)
        receiver_taken = in_class and not is_static
        self._state.symbol(
            descriptor,
            kind,
            scope.owner,
            node.lineno,
            node.end_lineno or node.lineno,
            signature=_wire_signature(
                self.signature(node, generic, skip_first=receiver_taken, values=values), generic
            ),
            type_parameters=type_parameters(node.type_params, generic),
            modifiers={
                "abstract": abstract,
                "static": not receiver_taken or is_class_method,
                "varargs": node.args.vararg is not None,
                # An `async def` (U9): its call gives a coroutine whose awaited value is the
                # written return.
                **({"async": True} if isinstance(node, ast.AsyncFunctionDef) else {}),
            },
        )
        # A method's body reads the module's names, not its class body's.
        self._reader.bodies.read_function(
            node,
            descriptor,
            scope,
            name=name,
            receiver_taken=receiver_taken,
            class_receiver=is_class_method,
            has_body=not stub and not ((abstract or scope.protocol) and is_stub_body(node.body)),
            types=replace(generic, class_names={}),
        )

    def _decorated_name(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, applied: CallArgument, scope: Scope
    ) -> None:
        descriptor = f"{scope.owner}{node.name}."
        if descriptor not in scope.fields:
            scope.fields.add(descriptor)
            # The type the decorators' written signatures give what the name holds
            # (`functools/_lru_cache_wrapper[Session]`, U4): another file's call of the name
            # reads its `__call__`.
            held = known_type(applied, scope)
            self._state.symbol(
                descriptor,
                ConstructKind.FIELD,
                scope.owner,
                node.lineno,
                node.end_lineno or node.lineno,
                signature=None
                if held is None
                else Signature(returns=wire_projected(held, scope.types)),
                modifiers={"static": True},
            )
        self._state.facts.append(
            FieldWriteFact(
                document_id=self._state.context.document_id,
                field=descriptor,
                value=applied,
                written_by=scope.body.caller,
                guards=list(scope.guards) or None,
                replaceable=self._reader.stores.replaceable(descriptor),
            )
        )

    def signature(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        types: TypeScope,
        *,
        skip_first: bool,
        values: ParameterValues | None = None,
    ) -> Signature:
        """The signature a `def` or a `lambda` is written with."""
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
                UNANNOTATED
                if argument.annotation is None
                else written_type(argument.annotation, types)
            )
            # A type variable erases to `Any`, as a JVM one erases to its bound. A type the
            # file does not name keeps its written text: it is not `Any`.
            unnamed = (
                argument.annotation is not None and type_ref(argument.annotation, types) is None
            )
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
        returned = (
            node.returns if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else None
        )
        # `Self` in a method's return is kept as written (D00 §5a): it is the class the call
        # was made through, which the resolver reads per path, never the defining class.
        read_as = replace(types, self_type=SELF) if types.self_type is not None else types
        returns = written_type(returned, read_as) if returned is not None else None
        return Signature(parameters=parameters, returns=returns)


def _wire_signature(signature: Signature, types: TypeScope) -> Signature:
    """A signature as it is written to the facts: every type with its wire type (D00 §5b),
    read in the scope the signature was read in."""
    return signature.model_copy(
        update={
            "parameters": [
                p.model_copy(update={"type": wire_projected(p.type, types)})
                for p in signature.parameters
            ],
            "returns": None
            if signature.returns is None
            else wire_projected(signature.returns, types),
        }
    )
