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

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import CallArgument, FieldWriteFact, Signature
from sextant.domain.symbols import PY_SIGNATURE, method_descriptor
from sextant.ingress.extract.python.call_sites import CallSites
from sextant.ingress.extract.python.calls import INIT
from sextant.ingress.extract.python.class_heads import type_parameters
from sextant.ingress.extract.python.class_objects import function_type
from sextant.ingress.extract.python.declared_types import SETTER_SUFFIX, is_setter
from sextant.ingress.extract.python.frames import Scope, callable_type, known_type
from sextant.ingress.extract.python.function_bodies import FunctionBodies
from sextant.ingress.extract.python.imports import binds_as, holds_decorated_value, is_typing
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.reachability import is_stub_body
from sextant.ingress.extract.python.reading import FileState
from sextant.ingress.extract.python.signatures import signature
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.type_refs import BUILTINS
from sextant.ingress.extract.python.typing_rules import (
    TypeScope,
    own_return_type,
    wire_projected,
)


class FunctionDeclarations:
    """Writes the symbol facts of what each `def` of one file's reading defines: its method, with
    the field its name is where that name holds a decorator's result (`_decorated_name`)."""

    def __init__(
        self,
        state: FileState,
        module_types: ModuleTypes,
        stores: Stores,
        calls: CallSites,
        bodies: FunctionBodies,
    ) -> None:
        self._state = state
        self._module_types = module_types
        self._stores = stores
        self._calls = calls
        self._bodies = bodies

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
            name = self._bodies.nested_name(node, scope)
        elif in_class and name == "__init__":
            name, kind = INIT, ConstructKind.CONSTRUCTOR
        elif in_class and is_setter(node):
            name = name + SETTER_SUFFIX
        descriptor = method_descriptor(scope.owner, name, PY_SIGNATURE)
        callees = self._calls.decorators(node, scope)
        # The defaults, then the annotations that are not a plain type, are read where the
        # function is defined, before it is decorated.
        values = self._bodies.parameter_values(node.args, scope)
        if nested:
            self._bodies.method_known(descriptor, scope.owner, name)
        made_function = self._bodies.closure(node, descriptor, scope)
        generic = scope.types.with_type_parameters(node.type_params)
        written = None if node.returns is None else own_return_type(node.returns, generic)
        applied = self._calls.apply(callees, made_function, scope, function_type(written))
        self._bodies.bind_nested(node.name, applied, scope)
        if not (nested or stub) and holds_decorated_value(
            node, scope.types.lookup, self._state.context.index
        ):
            # `f = dec(f)` (design 2026-11-06-reading-decorators §3e): the name is a field of
            # the module or the class, written from the outermost decorator's result.
            self._decorated_name(node, applied, scope)
        if not nested and not in_class:
            self._module_types.module_write(node.name, applied, scope)
        receiver_taken = in_class and not is_static
        self._state.symbol(
            descriptor,
            kind,
            scope.owner,
            node.lineno,
            node.end_lineno or node.lineno,
            signature=_wire_signature(
                signature(node, generic, skip_first=receiver_taken, values=values), generic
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
        self._bodies.read_function(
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
            # reads its `__call__`, or what calling it gives where it is a plain callable
            # (`contextmanager`'s `Callable[P, _GeneratorContextManager[T]]`).
            held = known_type(applied, scope) or callable_type(applied, scope)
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
                replaceable=self._stores.replaceable(descriptor),
            )
        )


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
