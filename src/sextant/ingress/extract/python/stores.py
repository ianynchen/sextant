"""Writes a value to the target a store names.

`self.x = …`, `C.x = …` and `hub.x = …`, `hub` of a known class of the module, are `field_write`s.
A write to an attribute of any other object is not written: `field_write` has no key for its
receiver.

A tuple target takes a `tuple[A, B]` apart by position.
"""

import ast

from sextant.domain.facts import CallArgument, FieldWriteFact, TypeRef
from sextant.domain.symbols import member_name, owner_of
from sextant.ingress.extract.python.calls import UNPACKED_KEYWORDS, UNPACKED_POSITIONAL
from sextant.ingress.extract.python.class_objects import class_of
from sextant.ingress.extract.python.frames import UNKNOWN, Part, Scope, hinted, known_type, part
from sextant.ingress.extract.python.merging import arms
from sextant.ingress.extract.python.names import Names
from sextant.ingress.extract.python.narrowing import Narrowed
from sextant.ingress.extract.python.protocols import Protocols
from sextant.ingress.extract.python.reading import FileState, Keys, Reading
from sextant.ingress.extract.python.type_refs import LITERAL_CLASSES, TUPLE
from sextant.ingress.extract.python.typing_rules import type_symbol
from sextant.ingress.extract.python.written_attributes import WrittenAttributes
from sextant.ingress.extract.python.written_returns import WrittenReturns

# An element store, as the language makes it (`x[i] = v`).
_SETITEM = "__setitem__"


class Stores:
    """Writes each value one file's reading stores."""

    def __init__(
        self,
        state: FileState,
        reading: Reading,
        names: Names,
        protocols: Protocols,
        returns: WrittenReturns,
        attributes: WrittenAttributes,
    ) -> None:
        self._state = state
        self._reading = reading
        self._names = names
        self._protocols = protocols
        self._returns = returns
        self._attributes = attributes

    def capture(self, captured: list[tuple[str, CallArgument]], scope: Scope) -> None:
        """Write each name a `match` pattern captured."""
        for name, value in captured:
            self.store(ast.Name(id=name, ctx=ast.Store()), value, scope)

    def store(
        self, target: ast.expr, value: CallArgument, scope: Scope, *, evaluate: bool = True
    ) -> None:
        """Write `value` to `target`: a local name, a field, or a part this scanner does
        not follow (a subscript, an attribute of another object)."""
        frame = scope.frame
        if isinstance(target, ast.Name):
            if frame is None:
                return
            if target.id in frame.global_names:
                self.write_field(f"{self._state.context.here}#{target.id}.", value, scope)
                return
            frame.local_names.add(target.id)
            frame.imported.pop(target.id, None)
            if target.id in frame.rebound:
                # A nested function rebinds it (`nonlocal`) at a time this body does not
                # order: no one value at any read.
                value = UNKNOWN
            frame.values[target.id] = value
            frame.mutable.discard(target.id)
            if frame.writes:
                frame.writes[-1].setdefault(target.id, []).append(value)
        elif isinstance(target, ast.Tuple | ast.List):
            # Each name takes a part of the value: by position where its type is a tuple of
            # as many (`tuple[A, B]`), else a part this scanner does not split.
            parts = _parts(value, target.elts, scope)
            for position, element in enumerate(target.elts):
                piece = UNKNOWN if parts is None else part(parts[position])
                self.store(element, piece, scope, evaluate=evaluate)
        elif isinstance(target, ast.Starred):
            self.store(target.value, UNKNOWN, scope, evaluate=evaluate)
        elif isinstance(target, ast.Attribute):
            if frame is not None and self._names.is_self(target.value, scope):
                frame.fields.pop(target.attr, None)
            written = self._field_target(target, scope)
            if written is None:
                on = self._reading.value(target.value, scope) if evaluate else UNKNOWN
                written = self._field_of_object(target, on, scope)
                if isinstance(value, Narrowed):
                    # `field_write` has no key for the class an `isinstance` test gives: without
                    # it, the write would hold every class of the value's written type.
                    value = UNKNOWN
            if written is not None:
                self.write_field(written, value, scope)
        elif isinstance(target, ast.Subscript):
            if self.entry_added(target, value, scope):
                return
            # `x[i] = v` is `x.__setitem__(i, v)`; after `x[i] += v`'s read, its object and
            # index are the ones that read took (`Statements._augmented`).
            self._protocols.subscript(target, scope, _SETITEM, value)

    def _field_target(self, target: ast.Attribute, scope: Scope) -> str | None:
        """The field `target` names: an attribute of `self`, or of a module or a class
        this file names. None for an attribute of any other object."""
        if self._names.is_self(target.value, scope):
            return f"{scope.owner}{target.attr}."
        targets = self._names.targets(target.value, scope)
        if targets is not None and len(targets) == 1:
            found = targets[0]
            if found.member is None or found.kind == "class":
                return f"{type_symbol(found)}{target.attr}."
        return None

    def _field_of_object(self, target: ast.Attribute, on: CallArgument, scope: Scope) -> str | None:
        """The field `hub.reg = v` writes, `on` the value `hub`: the one of its written class,
        where that is a class of the module, as a JVM `PUTFIELD` on another object names it."""
        held = self._names.declared(target.value, scope)
        held = held or self._names.typed(target.value, on, scope) or hinted(on, scope)
        if (
            held is None
            and isinstance(target.value, ast.Attribute)
            and self._names.is_self(target.value.value, scope)
        ):
            held = self._attributes.declared_field_on(
                TypeRef(symbol=scope.owner), target.value.attr
            )
        owner = class_of(held)
        if owner is None or self._returns.project_shape(owner) is None:
            return None
        return f"{owner}{target.attr}."

    def write_field(self, written: str, value: CallArgument, scope: Scope) -> None:
        """Write `value` to the field `written`, one `field_write` per arm of a merge."""
        for arm, guards in arms(value, scope.guards):
            arm = self.in_order(written, arm, scope)
            parameter = arm.value if arm.kind == "parameter" else None
            self._state.facts.append(
                FieldWriteFact(
                    document_id=self._state.context.document_id,
                    field=written,
                    from_parameter=parameter if isinstance(parameter, int) else None,
                    value=None if isinstance(parameter, int) else arm,
                    written_by=scope.body.caller,
                    guards=list(guards) or None,
                    replaceable=self.replaceable(written),
                )
            )

    def replaceable(self, written: str) -> bool | None:
        """`field_write.replaceable` of a write to the field `written`: true for a name of a
        module that a star import of that module can replace (ruling R10 of 2026-11-25)."""
        headers, owner = self._state.context.index.headers, owner_of(written)
        if headers is None or owner is None:
            return None
        return headers.replaceable_field(owner, member_name(written)) or None

    def in_order(self, written: str, value: CallArgument, scope: Scope) -> CallArgument:
        """A write to a module-level name, read in the order the body runs: the name is a list
        from here on where the value is a list (`Containers._is_list`, `added`), and is not
        where it is anything else, a tuple too. A list is written with each `*name` in it
        replaced by the elements that name holds AT THIS LINE, where the body has written it in
        order: a copy taken here does not hold what is added to the name later (`a = list(b)`,
        then `b += [...]`). A name written under a test or in a loop has no one value from there
        on, and its `*name` stays a read of the name (every write of it). Another list added
        under a test stays a read of that name too: its members are served only where the test
        holds, which the write's own `guards` say (ruling R1 of 2026-11-25, OI-508)."""
        if scope.frame is not None or scope.class_path is not None:
            return value
        value = _as_map(value)
        once = written not in self._state.maps and self._straight(scope)
        self._state.maps[written] = _keys_of(value) if once else None
        if value.kind != "array" or value.symbol != LITERAL_CLASSES[ast.List]:
            self._state.lists.pop(written, None)
            return value
        elements: list[CallArgument] = []
        for element in value.elements or []:
            other = element.keyword == UNPACKED_POSITIONAL and element.kind == "field"
            # A write under a test holds what it adds, never what a name held before it.
            held = (
                self._state.lists.get(str(element.symbol)) if other and not scope.guards else None
            )
            if held is not None:
                elements.extend(held)
            else:
                elements.append(element)
        self._state.lists[written] = elements if self._straight(scope) else None
        return value.model_copy(update={"elements": elements})

    def _straight(self, scope: Scope) -> bool:
        return not scope.guards and not scope.flow.in_loop()

    def entry_added(self, target: ast.Subscript, value: CallArgument, scope: Scope) -> bool:
        """`S["k"] = v` and `S["a"]["k"] = v` on a module-level name of this file that holds a
        dict without that key: the write `S = {**S, "k": v}`, as `x.append(v)` is one of a list
        (`added`). False for any other store, which stays a call: a key already held, since the
        facts give two writes of it no order, a key that is no written text, and one in a loop."""
        path: list[str] = []
        node: ast.expr = target
        while isinstance(node, ast.Subscript):
            if not isinstance(node.slice, ast.Constant) or not isinstance(node.slice.value, str):
                return False
            path.insert(0, node.slice.value)
            node = node.value
        if (
            not isinstance(node, ast.Name)
            or scope.frame is not None
            or scope.class_path is not None
            or scope.flow.in_loop()
        ):
            return False
        symbol = f"{scope.owner}{node.id}."
        keys = held = self._state.maps.get(symbol)
        for key in path[:-1]:
            held = None if held is None else held.get(key)
        if held is None or path[-1] in held:
            return False
        value = _as_map(value)
        held[path[-1]] = _keys_of(value)
        for key in reversed(path):
            value = _map({key: value})
        own = CallArgument(kind="field", symbol=symbol, keyword=UNPACKED_KEYWORDS)
        made = Part(kind="map", elements=[own, *(value.elements or [])])
        made._typed = TypeRef(symbol=LITERAL_CLASSES[ast.Dict])
        self.write_field(symbol, made, scope)
        self._state.maps[symbol] = keys
        return True

    def added(self, node: ast.Call, scope: Scope) -> bool:
        """`x.append(v)` and `x.extend(vs)` on a module-level name of this file that holds a
        list: the write `x += [v]`, `x += vs` (ruled 2026-11-23). False for any other call."""
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr in ("append", "extend")
            and isinstance(func.value, ast.Name)
            and len(node.args) == 1
            and not node.keywords
            and not isinstance(node.args[0], ast.Starred)
            and scope.frame is None
            and scope.class_path is None
            and f"{scope.owner}{func.value.id}." in self._state.lists
        ):
            return False
        symbol = f"{scope.owner}{func.value.id}."
        added = self._reading.value(node.args[0], scope)
        if func.attr == "append":
            new = [added]
        elif isinstance(node.args[0], ast.List) and added.kind == "array":
            new = list(added.elements or [])
        else:
            new = [added.model_copy(update={"keyword": UNPACKED_POSITIONAL})]
        own = CallArgument(kind="field", symbol=symbol, keyword=UNPACKED_POSITIONAL)
        made = Part(kind="array", elements=[own, *new], symbol=LITERAL_CLASSES[ast.List])
        made._typed = TypeRef(symbol=LITERAL_CLASSES[ast.List])
        self.write_field(symbol, made, scope)
        return True


def _as_map(value: CallArgument) -> CallArgument:
    """`value` as the `map` of its entries where it is a dict literal that holds them."""
    if not isinstance(value, Part) or value._entries is None:
        return value
    made = _map({key: _as_map(entry) for key, entry in value._entries.items()})
    made._typed = value._typed
    return made


def _map(entries: dict[str, CallArgument]) -> Part:
    elements = [entry.model_copy(update={"keyword": key}) for key, entry in entries.items()]
    return Part(kind="map", elements=elements)


def _keys_of(value: CallArgument) -> Keys | None:
    if value.kind != "map":
        return None
    return {str(entry.keyword): _keys_of(entry) for entry in value.elements or []}


def _parts(value: CallArgument, targets: list[ast.expr], scope: Scope) -> list[TypeRef] | None:
    """The types a tuple target's names take by position: those of a `tuple[A, B]` of as
    many parts. None where the value's type says no arity (`tuple[A, ...]`, a list) or a
    name is starred."""
    typed = known_type(value, scope)
    if typed is None and value.kind == "unresolved" and value.source is not None:
        typed = scope.body.declared.get(value.source)
    if (
        typed is None
        or typed.symbol != TUPLE
        or len(typed.arguments) < 2
        or len(typed.arguments) != len(targets)
        or any(isinstance(target, ast.Starred) for target in targets)
    ):
        return None
    return list(typed.arguments)
