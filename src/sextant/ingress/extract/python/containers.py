"""Types the containers a literal or a comprehension builds."""

import ast

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import member_name, owner_of
from sextant.ingress.extract.python.calls import STRING, UNPACKED_POSITIONAL
from sextant.ingress.extract.python.class_objects import TYPE_OF, type_of
from sextant.ingress.extract.python.frames import UNKNOWN, Part, Scope, part
from sextant.ingress.extract.python.guards import Guards
from sextant.ingress.extract.python.module_types import ModuleTypes
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.names import Names
from sextant.ingress.extract.python.narrowing import Narrowing, hold, kept
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState, Reading
from sextant.ingress.extract.python.stores import Stores
from sextant.ingress.extract.python.type_refs import (
    ANY,
    LITERAL_CLASSES,
    NONE,
    constant_type,
    one_class,
    union_of,
)
from sextant.ingress.extract.python.typing_rules import type_symbol

# The class a comprehension builds (OI-324 part 2).
_COMPREHENSION_CLASSES: dict[type[ast.expr], str] = {
    ast.ListComp: "builtins/list#",
    ast.SetComp: "builtins/set#",
    ast.DictComp: "builtins/dict#",
}
# What a generator expression makes: its elements, and no value sent in or returned.
_GENERATOR = "types/GeneratorType#"


class Containers:
    """Types each list, tuple, set and dict one file's reading builds."""

    def __init__(
        self,
        state: FileState,
        reading: Reading,
        module_types: ModuleTypes,
        names: Names,
        protocols: Protocols,
        stores: Stores,
        guards: Guards,
        narrowing: Narrowing,
    ) -> None:
        self._state = state
        self._reading = reading
        self._module_types = module_types
        self._names = names
        self._protocols = protocols
        self._stores = stores
        self._guards = guards
        self._narrowing = narrowing

    def sum(self, parts: list[ast.expr], scope: Scope) -> CallArgument:
        """`a + b` with no text in it. Where one operand is known to be a list (written as
        one, or a module-level name of this file every write of which is one or that this
        body last wrote as one), every operand
        is: `list.__add__` takes a list alone, so code where one is not raises. The value is
        then the list it makes (D00 §5 `array`): a written list's elements in place, each
        other operand as its own entry marked `*`, unpacked there. Any other sum is unread."""
        values = [self._reading.value(term, scope) for term in parts]
        if not any(self._is_list(value, scope) for value in values):
            return UNKNOWN
        elements: list[CallArgument] = []
        for term, value in zip(parts, values, strict=True):
            if isinstance(term, ast.List) and value.kind == "array":
                elements.extend(value.elements or [])
            else:
                elements.append(value.model_copy(update={"keyword": UNPACKED_POSITIONAL}))
        found = Part(kind="array", elements=elements, symbol=LITERAL_CLASSES[ast.List])
        found._typed = TypeRef(symbol=LITERAL_CLASSES[ast.List])
        return found

    def _is_list(self, value: CallArgument, scope: Scope) -> bool:
        typed = type_of(value, scope)
        if typed is None and value.kind == "field" and value.symbol is not None:
            read = str(value.symbol)
            if read in self._state.lists:
                # The module-level name was last written as a list in this body.
                return True
            if owner_of(read) == type_symbol(Target(self._state.context.here)):
                typed = self._module_types.module_answer(member_name(read))
        if isinstance(typed, TypeRef) and typed.symbol != TYPE_OF:
            typed = typed.symbol
        return typed == LITERAL_CLASSES[ast.List]

    def comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp, scope: Scope
    ) -> CallArgument:
        """A comprehension runs in the method that holds it (PEP 709). Its own names
        hold one element at a time, and are gone after it. What is read past an `if` of it is
        under that test, as the body of an `if` is."""
        frame = scope.frame
        flow = scope.flow
        outside = scope.guards
        saved = (
            (dict(frame.values), set(frame.local_names), dict(frame.fields))
            if frame is not None
            else None
        )
        # Each `for` is a loop; an `if` that is false takes its next element. A generator
        # expression runs its elements when it is consumed, possibly after this body ended.
        lazy = isinstance(node, ast.GeneratorExp)
        loops = []
        for generator in node.generators:
            asynchronous = bool(generator.is_async)
            iterator = self._protocols.iterate(generator.iter, scope, asynchronous=asynchronous)
            loops.append(flow.loop())
            if lazy and len(loops) == 1:
                # Its `iter()` runs now; every `next()` runs when it is consumed, so none
                # of them is on this body's way to its end.
                flow.loop_tested(loops[-1])
                flow.defer(True)
                element = self._protocols.step(iterator, scope, asynchronous)
            else:
                element = self._protocols.step(iterator, scope, asynchronous)
                flow.loop_tested(loops[-1])
            self._stores.store(generator.target, element, scope, evaluate=False)
            for condition in generator.ifs:
                self._reading.value(condition, scope)
                flow.loop_test(loops[-1])
                guard = self._guards.guard(condition, True, scope)
                types = self._narrowing.of(condition, scope)
                if guard is not None:
                    scope.guards = (*scope.guards, guard)
                if frame is not None and types is not None:
                    hold(types[0], frame)
        written = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        made = [(one, self._reading.value(one, scope)) for one in written]
        typed = [self._element_type(one, value, scope) for one, value in made]
        scope.guards = outside
        if lazy:
            flow.defer(False)
        # An exhausted inner loop takes the outer loop's next element.
        for loop in reversed(loops):
            flow.loop_body_end(loop)
        flow.loop_end(loops[0])
        if frame is not None and saved is not None:
            frame.values, frame.local_names, fields_before = saved
            frame.fields = kept(frame, fields_before)
        if lazy:
            asynchronous = any(generator.is_async for generator in node.generators)
            if asynchronous or None in typed:
                return UNKNOWN
            nothing = TypeRef(symbol=NONE)
            held = [p for p in typed if p is not None]
            return part(TypeRef(symbol=_GENERATOR, arguments=[*held, nothing, nothing]))
        # The object it builds is its class, with the type of what each pass adds.
        symbol = _COMPREHENSION_CLASSES[type(node)]
        if any(one is None for one in typed):
            return part(TypeRef(symbol=symbol))
        return part(TypeRef(symbol=symbol, arguments=[p for p in typed if p is not None]))

    def literal_type(
        self,
        node: ast.List | ast.Tuple | ast.Set,
        written: list[ast.expr],
        elements: list[CallArgument],
        scope: Scope,
    ) -> TypeRef:
        """The type a list, tuple or set literal builds: its class, with its elements'
        types where every one is known. Several types are their union (a closed list, never
        one of them); a tuple keeps them by position. A starred element `*xs` adds what one
        pass over `xs` gives. An empty literal, a tuple with a starred element or an element
        of no known type gives the class alone."""
        symbol = LITERAL_CLASSES[type(node)]
        starred = any(isinstance(element, ast.Starred) for element in written)
        if not written or (starred and isinstance(node, ast.Tuple)):
            return TypeRef(symbol=symbol)
        found = [self._element_type(w, e, scope) for w, e in zip(written, elements, strict=True)]
        types = [typed for typed in found if typed is not None]
        if len(types) < len(found):
            return TypeRef(symbol=symbol)
        if isinstance(node, ast.Tuple):
            return TypeRef(symbol=symbol, arguments=types)
        joined = union_of([*one_class(types)])
        return TypeRef(symbol=symbol, arguments=[] if joined is None else [joined])

    def dict_type(
        self,
        node: ast.Dict,
        keys: list[CallArgument | None],
        values: list[CallArgument],
        scope: Scope,
    ) -> TypeRef:
        """A dict literal's type: `dict[K, V]` where every key and value has a known type,
        each the union of what is written; an unpacked `**mapping` or an unknown one gives
        `dict` alone."""
        dict_type = TypeRef(symbol=LITERAL_CLASSES[ast.Dict])
        if not keys or any(key is None for key in keys):
            return dict_type
        key_types = [
            self._element_type(w, k, scope)
            for w, k in zip(node.keys, keys, strict=True)
            if w is not None and k is not None
        ]
        value_types = [
            self._element_type(w, v, scope) for w, v in zip(node.values, values, strict=True)
        ]
        known = [[t for t in types if t is not None] for types in (key_types, value_types)]
        if len(known[0]) < len(key_types) or len(known[1]) < len(value_types):
            return dict_type
        joined = [union_of([*one_class(types)]) for types in known]
        if any(j is None for j in joined):
            return dict_type
        return dict_type.model_copy(update={"arguments": [j for j in joined if j is not None]})

    def _element_type(self, node: ast.expr, value: CallArgument, scope: Scope) -> TypeRef | None:
        """The type of one element the code writes: a literal's own class, else what the
        scanner knows of the value (`Names.typed`). None where it is not known."""
        if isinstance(node, ast.Constant):
            return constant_type(node)
        if isinstance(node, ast.Starred):
            return self._item_type(self._names.typed(node.value, value, scope))
        if value.kind in ("string", "concat"):
            return TypeRef(symbol=STRING)
        return self._names.typed(node, value, scope)

    def _item_type(self, typed: TypeRef | None) -> TypeRef | None:
        """The type of one item of a `typed` that is iterated: what `list(xs)` holds. None
        where the libraries do not say."""
        libraries = self._state.context.index.libraries
        if typed is None or libraries is None:
            return None
        made = libraries.construct(LITERAL_CLASSES[ast.List], [UNKNOWN], [typed])
        item = made.arguments[0] if made is not None and made.arguments else None
        return None if item is None or item.symbol == ANY else item
