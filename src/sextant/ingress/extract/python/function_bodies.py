"""Reads one function or `lambda` as a method of its own.

Every `return` is a `method_return`, plus the implicit `return None` where the end of the
body is reachable. A generator returns a generator object, so its one `method_return` is
`unresolved`; each `yield` it makes is a `method_return` of its own marked `yielded`, the value
yielded (a bare `yield` yields `None`), numbered among the body's returns before the generator
object's (plan 2026-11-08 N10). `yield from` hands on another iterator's values one by one and
is no value here. An `@overload` stub, and an abstract or `Protocol` method whose body is only
`...`, `pass` or a docstring, has no body and no `method_return` (spec §3b).
"""

import ast

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import CallArgument, MethodReturnFact, TypeRef
from sextant.domain.symbols import PY_SIGNATURE, method_descriptor, names_a_type
from sextant.ingress.extract.python.calls import CLINIT, INIT, Callee, ParameterValues, target
from sextant.ingress.extract.python.frames import RECEIVER, UNKNOWN, Frame, Scope
from sextant.ingress.extract.python.imports import bind_names, is_typing
from sextant.ingress.extract.python.merging import arms
from sextant.ingress.extract.python.name_sources import Binding
from sextant.ingress.extract.python.names import Names, reference
from sextant.ingress.extract.python.place_types import (
    expect,
    listed_parameters,
    takes_a_type,
)
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reachability import falls_through, is_stub_body
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.scope_nodes import (
    assigned,
    held,
    own_nodes,
    reads_within,
    rebound_nonlocal,
)
from sextant.ingress.extract.python.signatures import signature
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.type_refs import ANY, BUILTINS, LITERAL_CLASSES, known
from sextant.ingress.extract.python.typing_rules import TypeScope, type_ref

_FUNCTION = "types/FunctionType#"
# The name prefix javac gives a lambda body in a static initializer and in a constructor.
_PREFIXES = {CLINIT: "static", INIT: "new"}


class FunctionBodies:
    """Reads each function and `lambda` of one file's reading."""

    def __init__(
        self, state: FileState, reading: Reading, names: Names, protocols: Protocols, stores: Stores
    ) -> None:
        self._state = state
        self._reading = reading
        self._names = names
        self._protocols = protocols
        self._stores = stores
        # The names each nested function or `lambda` captured, by the id of its node.
        self._closures: dict[int, list[str]] = {}

    def read_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        descriptor: str,
        scope: Scope,
        *,
        name: str,
        receiver_taken: bool,
        has_body: bool,
        types: TypeScope,
        class_receiver: bool = False,
    ) -> None:
        """A function's calls, returns and field writes, in its own method. `class_receiver`:
        the receiver is the class (a `@classmethod`'s `cls`), not an instance."""
        if not has_body:
            return
        frame = self._frame(node.args, node.body, scope, types, name, receiver_taken)
        frame.class_receiver = class_receiver
        self._hold_captured(node, frame)
        inner = Scope(
            owner=scope.owner,
            types=types,
            body=self._state.body(self._state.full(descriptor)),
            class_path=scope.class_path,
            frame=frame,
            super_owner=scope.super_owner if receiver_taken else None,
        )
        returned = None if node.returns is None else type_ref(node.returns, types)
        for one in own_nodes(node.body) if returned is not None else ():
            if isinstance(one, ast.Return) and one.value is not None and takes_a_type(one.value):
                expect(one.value, returned, self._state.expected)
        self._reading.read(node.body, inner)
        if frame.generator:
            self.write_return(UNKNOWN, inner)
        elif self._state.context.stub and is_stub_body(node.body):
            # A type file's `...` body never runs, so it hands back no `None` (fix round 2): what
            # it gives is not written here, and the function's written return answers for it.
            self.write_return(UNKNOWN, inner)
        elif falls_through(node.body):
            self.write_return(CallArgument(kind="null"), inner)
        self.positions(inner)

    def positions(self, scope: Scope) -> None:
        """Each call of the body read, with its place in the body's control flow."""
        for index, fields in scope.flow.positions():
            self._state.facts[index] = self._state.facts[index].model_copy(update=fields)

    def _frame(
        self,
        written: ast.arguments,
        body: list[ast.stmt],
        scope: Scope,
        types: TypeScope,
        name: str,
        receiver_taken: bool,
    ) -> Frame:
        ordered = [*written.posonlyargs, *written.args]
        self_name = ordered[0].arg if receiver_taken and ordered else None
        if self_name is not None:
            ordered = ordered[1:]
        ordered += [a for a in (written.vararg,) if a is not None]
        ordered += written.kwonlyargs
        ordered += [a for a in (written.kwarg,) if a is not None]
        values = {a.arg: CallArgument(kind="parameter", value=i) for i, a in enumerate(ordered)}
        declared = {
            a.arg: stated
            for a in ordered
            if a.annotation is not None
            for stated in (_declared_type(a.annotation, types),)
            if stated is not None
        }
        for gathering, container in ((written.vararg, ast.Tuple), (written.kwarg, ast.Dict)):
            if gathering is not None:
                declared[gathering.arg] = _gathered_type(gathering, container, types)
        own = list(own_nodes(body))
        for node in own:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                annotated = _declared_type(node.annotation, types)
                if annotated is not None:
                    declared[node.target.id] = annotated
        global_names = {n for node in own if isinstance(node, ast.Global) for n in node.names}
        outer = {n for node in own if isinstance(node, ast.Nonlocal) for n in node.names}
        local_names = (assigned(own) | set(values)) - global_names - outer
        rebound = rebound_nonlocal(body) & local_names
        last_write: dict[str, int] = {}
        for node in own:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
                last_write[node.id] = max(last_write.get(node.id, 0), node.lineno)
        for shared in rebound & set(values):
            values[shared] = UNKNOWN
        if self_name is not None:
            values[self_name] = RECEIVER
            local_names.add(self_name)
        return Frame(
            values=values,
            local_names=local_names,
            declared=declared,
            imported={},
            global_names=frozenset(global_names),
            prefix=_PREFIXES.get(name, name),
            enclosing=scope.frame,
            generator=any(isinstance(node, ast.Yield | ast.YieldFrom) for node in own),
            self_name=self_name,
            bindings=self._import_bindings(body, own),
            rebound=frozenset(rebound),
            last_write=last_write,
            parameter_count=len(ordered),
        )

    def _import_bindings(self, body: list[ast.stmt], own: list[ast.AST]) -> dict[str, Binding]:
        if not any(isinstance(node, ast.Import | ast.ImportFrom) for node in own):
            return {}
        context = self._state.context
        return bind_names(body, context.here, is_package=context.is_package, index=context.index)

    def closure(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        descriptor: str,
        scope: Scope,
    ) -> CallArgument:
        """The function value a `def` or a `lambda` makes (D00 §5 `lambda`). Where its body
        reads names of an enclosing function, a `dynamic` site `types/FunctionType#<init>`
        takes their values as they are where the function is made, and the entry counts them
        (`captures`): the body holds them as the parameters after its written ones. A name
        written again after this line, or by a loop the line is in, has no one value here; it is
        `unresolved`."""
        names = self._free_names(node, scope.frame)
        if not names:
            return CallArgument(kind="lambda", symbol=descriptor, captures=0)
        held = []
        for name in names:
            frame = scope.frame
            while frame is not None and name not in frame.local_names:
                frame = frame.enclosing
            # A loop the `def` is in writes its names again on the next pass (OI-535).
            late = frame is not None and (
                frame.last_write.get(name, 0) > node.lineno
                or any(name in jumps.written for jumps in frame.jumps)
            )
            held.append(UNKNOWN if late else self._names.local(name, scope.frame) or UNKNOWN)
        self._closures[id(node)] = names
        produced = self._reading.invoke(
            Callee(target(_FUNCTION, INIT), "dynamic", implementation=descriptor), held, scope
        )
        return CallArgument(
            kind="lambda", symbol=descriptor, captures=len(names), source=produced.source
        )

    def _free_names(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, frame: Frame | None
    ) -> list[str]:
        """The names `node`'s body (a function nested in it too) reads that an enclosing
        function holds as a value, in the order they are first read. A function (the body's
        own name too, which it calls to run again) and a class are named directly, and the
        receiver stays the receiver."""
        if frame is None:
            return []
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        own = held(node)
        loads = sorted((each.lineno, each.col_offset, each.id) for each in reads_within(body))
        found: list[str] = []
        for _, _, name in loads:
            if name in own or name in found or name == getattr(node, "name", None):
                continue
            current: Frame | None = frame
            while current is not None:
                if name in current.global_names:
                    break
                if name in current.local_names:
                    value = current.values.get(name, UNKNOWN)
                    direct = value.kind in ("class", "lambda")
                    if value is not RECEIVER and not direct:
                        found.append(name)
                    break
                current = current.enclosing
        return found

    def _hold_captured(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, frame: Frame
    ) -> None:
        """The body's captured names, after its written parameters."""
        names = self._closures.get(id(node), [])
        frame.captured = {name: frame.parameter_count + at for at, name in enumerate(names)}

    def nested_name(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope) -> str:
        """A function defined inside a function is a method of the same owner, named
        after the function that holds it (`outer$inner`), as kotlinc names a local
        function."""
        assert scope.frame is not None
        return f"{scope.frame.prefix}${node.name}"

    def bind_nested(self, name: str, value: CallArgument, scope: Scope) -> None:
        """A `def` or `class` inside a function binds its name there."""
        if scope.frame is not None:
            self._stores.store(ast.Name(id=name, ctx=ast.Store()), value, scope)

    def method_known(self, descriptor: str, owner: str, name: str) -> None:
        """Keep the owner and name of a nested function or a `lambda`, for a call of it."""
        self._state.methods[descriptor] = (owner, name)

    def write_return(self, value: CallArgument, scope: Scope, yielded: bool = False) -> None:
        """Write what the body returns or yields, one `method_return` per arm of a merge."""
        for arm, guards in arms(value, scope.guards):
            self._state.facts.append(
                MethodReturnFact(
                    document_id=self._state.context.document_id,
                    method=scope.body.caller,
                    ordinal=scope.body.returns,
                    value=arm,
                    yielded=yielded,
                    guards=list(guards) or None,
                )
            )
            scope.body.returns += 1

    def parameter_values(self, written: ast.arguments, scope: Scope) -> ParameterValues:
        """What a `def` or a `lambda` evaluates for its parameters where it is defined, in
        `scope`, the body that runs it (plan 2026-11-08 N1): each default, then each
        annotation that is not a plain type (`annotation_value`), in Python's order. Every
        call in them is written there, and each parameter's value names it."""
        positional = [*written.posonlyargs, *written.args]
        defaults: dict[str, CallArgument] = {}
        # `defaults` fill the last positional parameters; `kw_defaults` is None where a
        # keyword-only parameter has none.
        for argument, default in zip(
            positional[len(positional) - len(written.defaults) :], written.defaults, strict=True
        ):
            defaults[argument.arg] = self._default(argument, default, scope)
        for keyword, given in zip(written.kwonlyargs, written.kw_defaults, strict=True):
            if given is not None:
                defaults[keyword.arg] = self._default(keyword, given, scope)
        annotated: dict[str, CallArgument] = {}
        everyone = [*positional, written.vararg, *written.kwonlyargs, written.kwarg]
        for parameter in everyone:
            if parameter is not None and parameter.annotation is not None:
                value = self.annotation_value(parameter.annotation, scope)
                if value is not None:
                    annotated[parameter.arg] = value
        return ParameterValues(defaults, annotated)

    def _default(self, argument: ast.arg, default: ast.expr, scope: Scope) -> CallArgument:
        if argument.annotation is not None and takes_a_type(default):
            expect(default, type_ref(argument.annotation, scope.types), self._state.expected)
        return self._reading.value(default, scope)

    def annotation_value(self, annotation: ast.expr, scope: Scope) -> CallArgument | None:
        """An annotation's value where it is not a plain type (N2): an `Annotated[...]` is the
        `__class_getitem__` call that makes it; a name bound to a module-level type alias, of
        this file or another file of the module (`DbSession`), is that alias's `field`. None
        for any other annotation, whose value the type already says."""
        if isinstance(annotation, ast.Subscript) and isinstance(
            annotation.value, ast.Name | ast.Attribute
        ):
            targets = self._names.targets(annotation.value, scope)
            if targets is not None and len(targets) == 1 and is_typing(targets[0], "Annotated"):
                return self._protocols.type_form(annotation, scope)
            return None
        if not isinstance(annotation, ast.Name | ast.Attribute):
            return None
        targets = self._names.targets(annotation, scope)
        if targets is None or len(targets) != 1:
            return None
        target = targets[0]
        member = target.member
        if member is None:
            return None
        if target.kind == "type_alias":
            return reference(target)
        headers = self._state.context.index.headers
        if (
            target.kind is None
            and headers is not None
            and self._state.context.index.owns(target.module)
            and headers.names_an_alias(target.module, member)
        ):
            return reference(target)
        return None

    def read_lambda(self, node: ast.Lambda, scope: Scope) -> CallArgument:
        """A `lambda` is a method of its own, named as javac names a lambda body
        (`lambda$<method>$<n>`, numbered per method); its value is its one return."""
        values = self.parameter_values(node.args, scope)
        prefix = scope.frame.prefix if scope.frame is not None else _PREFIXES[CLINIT]
        name = f"lambda${prefix}${scope.body.lambdas}"
        scope.body.lambdas += 1
        descriptor = method_descriptor(scope.owner, name, PY_SIGNATURE)
        self.method_known(descriptor, scope.owner, name)
        # The types its place gives its parameters, which a `lambda` cannot write (`place_types`).
        listed = listed_parameters(self._state.expected.get(id(node)))
        placed = {
            argument.arg: typed
            for argument, typed in zip(
                [*node.args.posonlyargs, *node.args.args], listed, strict=False
            )
            if names_a_type(typed.symbol) and typed.symbol != ANY
        }
        self._state.symbol(
            descriptor,
            ConstructKind.METHOD,
            scope.owner,
            node.lineno,
            node.end_lineno or node.lineno,
            signature=signature(node, scope.types, skip_first=False, values=values, placed=placed),
            modifiers={"abstract": False, "static": True, "varargs": node.args.vararg is not None},
        )
        made = self.closure(node, descriptor, scope)
        frame = self._frame(node.args, [], scope, scope.types, name, receiver_taken=False)
        frame.declared.update(placed)
        self._hold_captured(node, frame)
        inner = Scope(
            owner=scope.owner,
            types=scope.types,
            body=self._state.body(self._state.full(descriptor)),
            class_path=scope.class_path,
            frame=frame,
        )
        self.write_return(self._reading.value(node.body, inner), inner)
        self.positions(inner)
        return made


def _declared_type(annotation: ast.expr, types: TypeScope) -> TypeRef | None:
    """The type a written annotation gives a value: a class, with its type arguments, or a
    union of them. `Any`, a type variable or an unnamed type gives none."""
    found = type_ref(annotation, types)
    if found is None or not names_a_type(found.symbol) or found.symbol == ANY:
        return None
    return found


def _gathered_type(
    parameter: ast.arg, container: type[ast.Tuple | ast.Dict], types: TypeScope
) -> TypeRef:
    """What `*many` or `**named` holds: a tuple or a dict of what its annotation says of each
    argument; the class `Unpack[...]` names for `**named`. The container alone where that says
    none (no annotation, `P.kwargs`, `*Ts`)."""
    gathered = TypeRef(symbol=LITERAL_CLASSES[container])
    written = parameter.annotation
    if written is None or isinstance(written, ast.Starred):
        return gathered
    if isinstance(written, ast.Attribute) and written.attr in ("args", "kwargs"):
        return gathered
    if isinstance(written, ast.Subscript) and any(
        is_typing(one, "Unpack") for one in types.lookup(written.value)
    ):
        unpacked = _declared_type(written.slice, types) if container is ast.Dict else None
        return unpacked or gathered
    each = _declared_type(written, types)
    if each is None:
        return gathered
    keys = [known(f"{BUILTINS}/str#")] if container is ast.Dict else []
    return gathered.model_copy(update={"arguments": [*keys, each]})
