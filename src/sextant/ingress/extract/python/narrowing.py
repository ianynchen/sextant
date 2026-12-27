"""The narrowing `statements.py` and `expressions.py` read off a test (U6, U7, R33): the type an
`isinstance` test or an exact-type test (`type(x) is C`) gives a local or an attribute of the
receiver in each branch, by elimination in the other, inside an `and`, and where the branches
join."""

import ast
from collections.abc import Callable

from pydantic import PrivateAttr

from sextant.domain.facts import CallArgument, TypeRef
from sextant.ingress.extract.python.class_objects import class_of
from sextant.ingress.extract.python.frames import RECEIVER, Frame, Part, Scope, known_type
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.type_refs import BUILTINS, UNION, union_of
from sextant.ingress.extract.python.typing_rules import type_ref


class Narrowed(Part):
    """A local's value inside a branch an `isinstance` test chose: the same value, every
    field as it was (so every fact reads as before), with the type the test gives it."""

    # The value the test narrowed, which the name holds again where the arms join (R33).
    _base: CallArgument | None = PrivateAttr(default=None)


def narrowed(value: CallArgument, typed: TypeRef) -> CallArgument:
    found = Narrowed(**dict(value))
    found._typed = typed
    found._base = value
    return found


def hold(types: dict[str, TypeRef], frame: Frame) -> list[tuple[str, CallArgument, CallArgument]]:
    """Give each name a test told the type of (`Narrowing.of`) that type from here on: a local
    in its value, an attribute of the receiver in `Frame.fields`. Each local's name, its value
    now and the one it held before."""
    made: list[tuple[str, CallArgument, CallArgument]] = []
    for name, typed in types.items():
        held = frame.values.get(name)
        if "." in name:
            frame.fields[name.partition(".")[2]] = typed
        elif held is not None and held is not RECEIVER:
            frame.values[name] = narrowed(held, typed)
            made.append((name, frame.values[name], held))
    return made


class _Eliminated(TypeRef):
    """What is left of a type past an exact-type test that failed (`type(x) is C`, U7): the
    type, with the classes the test ruled out (D00 §5 `narrowed_exact`)."""

    _exact: tuple[str, ...] = PrivateAttr(default=())


def ruled_out_exactly(typed: TypeRef | None) -> tuple[str, ...]:
    """The classes an exact-type test ruled out of `typed`."""
    return typed._exact if isinstance(typed, _Eliminated) else ()


def unnarrow(scope: "Scope") -> None:
    """A call on the receiver may write any of its attributes: none stays narrowed."""
    if scope.frame is not None:
        scope.frame.fields = {}


def kept(frame: "Frame", before: dict[str, TypeRef]) -> dict[str, TypeRef]:
    """The attribute types of `before` the frame still holds: a block that may end anywhere
    (a handler, a loop's last pass) keeps only what held before it and was not ended."""
    return {name: typed for name, typed in before.items() if frame.fields.get(name) == typed}


def unended(frame: "Frame", body: list[ast.stmt]) -> dict[str, TypeRef]:
    """`frame`'s attribute types that `body` neither writes nor ends with a call on the
    receiver (or through `super()`): what holds at the start of each pass of a loop over it."""
    me = frame.self_name
    written: set[str] = set()
    for node in ast.walk(ast.Module(body=body, type_ignores=[])):
        if isinstance(node, ast.Call):
            called = node.func.value if isinstance(node.func, ast.Attribute) else node.func
            if (isinstance(called, ast.Name) and called.id == me) or (
                isinstance(called, ast.Call)
                and isinstance(called.func, ast.Name)
                and called.func.id == "super"
            ):
                return {}
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store | ast.Del)
            and isinstance(node.value, ast.Name)
            and node.value.id == me
        ):
            written.add(node.attr)
    return {name: typed for name, typed in frame.fields.items() if name not in written}


def unnarrowed(value: CallArgument) -> CallArgument:
    """The value a narrowing was made from, before any test narrowed it."""
    while isinstance(value, Narrowed) and value._base is not None:
        value = value._base
    return value


def common_base(values: list[CallArgument]) -> CallArgument | None:
    """The nearest value every one of `values` was narrowed from (itself included), where
    one of them is a narrowing; None where they share none."""
    if not any(isinstance(value, Narrowed) for value in values):
        return None

    def chain(value: CallArgument) -> list[CallArgument]:
        found = [value]
        while isinstance(value, Narrowed) and value._base is not None:
            value = value._base
            found.append(value)
        return found

    others = [chain(value) for value in values[1:]]
    for candidate in chain(values[0]):
        if all(any(one is candidate for one in other) for other in others):
            return candidate
    return None


def _tested_classes(written: ast.expr) -> list[ast.expr]:
    """The classes the second argument of `isinstance` writes: a tuple `(A, B)` or a union
    `A | B` (U6), each read as one class, nested forms flattened; else the one expression."""
    if isinstance(written, ast.Tuple):
        return [one for element in written.elts for one in _tested_classes(element)]
    if isinstance(written, ast.BinOp) and isinstance(written.op, ast.BitOr):
        return _tested_classes(written.left) + _tested_classes(written.right)
    return [written]


def classes_of_union(typed: TypeRef | None) -> tuple[str, ...] | None:
    """The classes a union an `isinstance` test gives names, each one a class; None for any
    other type (U6)."""
    if typed is None or typed.symbol != UNION:
        return None
    found = tuple(class_of(member) for member in typed.arguments)
    if len(found) < 2 or any(one is None for one in found):
        return None
    return tuple(dict.fromkeys(str(one) for one in found))


def one_of(classes: tuple[str, ...] | None) -> CallArgument | None:
    """An object of one of `classes`, as the value a call is made on (D00 §5
    `receiver_value`)."""
    if classes is None:
        return None
    objects = [CallArgument(kind="instance", symbol=one) for one in classes]
    return CallArgument(kind="merge", candidates=objects)


class Narrowing:
    """The narrowing the expression and statement readers share. `Names` answers what a name
    targets and whether it is the receiver; `FileState.hierarchy` gives a class's lookup order
    (the `Hierarchy` changes per file)."""

    def __init__(
        self,
        targets: Callable[[ast.expr, Scope], tuple[Target, ...] | None],
        is_self: Callable[[ast.expr, Scope], bool],
        order: Callable[[str], list[TypeRef] | None],
    ) -> None:
        self._targets = targets
        self._is_self = is_self
        self._order = order

    def of(self, test: ast.expr, scope: Scope) -> list[dict[str, TypeRef]] | None:
        """The types an `if` test gives local names in its two bodies (the typing
        specification's `isinstance` narrowing): `isinstance(x, C)` makes `x` a `C` in the
        body, `not isinstance(x, C)` in the `else`, and `a and b` gives the body both. A tuple
        of classes is their union, a closed list. An attribute of the receiver is narrowed
        too, keyed `self.s` (`Frame.fields`). A class the file does not name, a name that is
        not a local, or anything else narrows nothing."""
        frame = scope.frame
        if frame is None:
            return None
        positive = not (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not))
        tested = test if positive else test.operand  # type: ignore[attr-defined]
        conjuncts = (
            list(tested.values)
            if positive and isinstance(tested, ast.BoolOp) and isinstance(tested.op, ast.And)
            else [tested]
        )
        found: dict[str, TypeRef] = {}
        exact: set[str] = set()
        for part in conjuncts:
            narrowed = self._type_test(part, scope)
            if narrowed is not None:
                found[narrowed[0]] = narrowed[1]
                if narrowed[2]:
                    exact.add(narrowed[0])
        if not found:
            return None
        # By elimination (R33): where the test is one `isinstance`, the other body has the
        # name's type minus the tested classes. Two tests joined by `and` rule out neither.
        ruled_out: dict[str, TypeRef] = {}
        if len(conjuncts) == 1:
            for name, typed in found.items():
                left = self._without(name, typed, scope, exact=name in exact)
                if left is not None:
                    ruled_out[name] = left
        return [found, ruled_out] if positive else [ruled_out, found]

    def _without(
        self, name: str, tested: TypeRef, scope: Scope, *, exact: bool = False
    ) -> TypeRef | None:
        """The type `name` has where an `isinstance` test for `tested` failed (R33, the typing
        specification's narrowing by elimination): its union, from the test that narrowed it
        or its written annotation, without each member that is a tested class or below one.
        None where it is no union of classes, or where nothing is left. Past an `exact` test
        (`type(x) is C`, U7) only C itself is left out, and what is left names C
        (`_Eliminated`, with every class an earlier exact test ruled out), which a subclass
        of C would put back."""
        frame = scope.frame
        if frame is None:
            return None
        if "." in name:
            current = frame.fields.get(name.partition(".")[2])
        else:
            held = frame.values.get(name)
            current = (
                held._typed
                if isinstance(held, Narrowed)
                else frame.declared.get(name)
                or (None if held is None or held is RECEIVER else known_type(held, scope))
            )
        members = classes_of_union(current)
        classes = (
            {tested.symbol}
            if tested.symbol != UNION
            else {str(member.symbol) for member in tested.arguments}
        )
        if members is None or current is None:
            return None
        # The written members, type arguments and all (`Iterable[str]` keeps its element).
        left = [
            member
            for member in current.arguments
            if (named := class_of(member)) not in classes
            and (
                exact or not any(entry.symbol in classes for entry in self._order(str(named)) or ())
            )
        ]
        if not left or len(left) == len(current.arguments):
            return None
        joined = union_of(list(left))
        # A class an earlier exact test ruled out is still named: an object of a subclass of it
        # fails that test and reaches here too.
        ruled_out = {*ruled_out_exactly(current), *(classes if exact else ())}
        if not ruled_out or joined is None:
            return joined
        eliminated = _Eliminated(**dict(joined))
        eliminated._exact = tuple(sorted(ruled_out))
        return eliminated

    def _type_test(self, test: ast.expr, scope: Scope) -> tuple[str, TypeRef, bool] | None:
        """An `isinstance` test, or an exact-type test (`type(x) is C`, `type(x) == C`, U7),
        as the name it tests, the type it gives it, and whether it is exact."""
        found = self._isinstance_test(test, scope)
        if found is not None:
            return (*found, False)
        if not (
            isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Is | ast.Eq)
            and isinstance(test.left, ast.Call)
            and isinstance(test.left.func, ast.Name)
            and len(test.left.args) == 1
            and not test.left.keywords
            and isinstance(test.comparators[0], ast.Name | ast.Attribute)
            and self._targets(test.left.func, scope) == (Target(BUILTINS, "type"),)
        ):
            return None
        name = self._tested_name(test.left.args[0], scope)
        named = type_ref(test.comparators[0], scope.types)
        if name is None or named is None or class_of(named) is None or named.arguments:
            return None
        return name, TypeRef(symbol=named.symbol), True

    def _tested_name(self, tested: ast.expr, scope: Scope) -> str | None:
        """The name a test reads: a local `x`, or an attribute of the receiver as `self.s`."""
        frame = scope.frame
        if isinstance(tested, ast.Attribute):
            if not (isinstance(tested.value, ast.Name) and self._is_self(tested.value, scope)):
                return None
            return f"{tested.value.id}.{tested.attr}"
        if not isinstance(tested, ast.Name):
            return None
        name = tested.id
        if frame is None or name not in frame.local_names or name not in frame.values:
            return None
        return name

    def tested_classes(self, test: ast.expr, scope: Scope) -> tuple[ast.expr, list[str]] | None:
        """The name one `isinstance` test reads and the classes it names (`CallGuard.classes`);
        None for any other expression."""
        found = self._isinstance_test(test, scope) if scope.frame is not None else None
        if found is None or not isinstance(test, ast.Call):
            return None
        typed = found[1]
        named = typed.arguments if typed.symbol == UNION else [typed]
        return test.args[0], [str(one.symbol) for one in named]

    def _isinstance_test(self, test: ast.expr, scope: Scope) -> tuple[str, TypeRef] | None:
        """`isinstance(x, C)` on a local `x`, as `(x, C)`, or on an attribute of the receiver,
        as `("self.s", C)`; a tuple of classes `(A, B)` as their union. None for any other
        expression."""
        if not (
            isinstance(test, ast.Call)
            and len(test.args) == 2
            and not test.keywords
            and isinstance(test.args[0], ast.Name | ast.Attribute)
            and isinstance(test.func, ast.Name)
        ):
            return None
        targets = self._targets(test.func, scope)
        if targets != (Target(BUILTINS, "isinstance"),):
            return None
        name = self._tested_name(test.args[0], scope)
        if name is None:
            return None
        classes = _tested_classes(test.args[1])
        found: list[TypeRef | None] = []
        for one in classes:
            named = (
                type_ref(one, scope.types) if isinstance(one, ast.Name | ast.Attribute) else None
            )
            if named is None or class_of(named) is None or named.arguments:
                return None
            found.append(TypeRef(symbol=named.symbol))
        joined = union_of(found)
        return None if joined is None else (name, joined)

    def narrow_in(
        self, operand: ast.expr, scope: Scope
    ) -> list[tuple[str, CallArgument | TypeRef | None, CallArgument | TypeRef]]:
        """Narrow what an `isinstance` operand of an `and` tests, for the operands after it
        (R33): each name, what it held before, and what it holds now."""
        frame = scope.frame
        tested = self._type_test(operand, scope) if frame is not None else None
        if frame is None or tested is None:
            return []
        name, typed, _ = tested
        if "." in name:
            attribute = name.partition(".")[2]
            held_field = frame.fields.get(attribute)
            frame.fields[attribute] = typed
            return [(name, held_field, typed)]
        held = frame.values.get(name)
        if held is None or held is RECEIVER:
            return []
        made = narrowed(held, typed)
        frame.values[name] = made
        return [(name, held, made)]

    def unnarrow_after(
        self,
        narrowed: list[tuple[str, CallArgument | TypeRef | None, CallArgument | TypeRef]],
        scope: Scope,
    ) -> None:
        """Past the `and`, each name an operand narrowed holds what it held, unless an operand
        wrote it."""
        frame = scope.frame
        if frame is None:
            return
        for name, held, made in reversed(narrowed):
            if "." in name:
                attribute = name.partition(".")[2]
                if frame.fields.get(attribute) is made:
                    if held is None:
                        frame.fields.pop(attribute, None)
                    else:
                        frame.fields[attribute] = held  # type: ignore[assignment]
            elif frame.values.get(name) is made:
                frame.values[name] = held  # type: ignore[assignment]
