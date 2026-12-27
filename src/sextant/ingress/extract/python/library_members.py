"""Names what a library class holds beside its functions and the names its body assigns: what its
methods set on the object they run on, and the classes nested in it. A type header's own facts
write each as a `field` symbol, so a reader can tell a member that exists from one that does not."""

import ast
from collections.abc import Collection, Iterable, Iterator

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import SymbolFact
from sextant.domain.symbols import PY_SIGNATURE, method_descriptor

# Where an object keeps what is set on it: written for a class that sets names worked out when
# the program runs (`setattr(self, name, value)`, `self.__dict__.update(given)`).
ANY_NAME = "__dict__"
_SETTERS = frozenset({"setattr", "__setattr__"})
_FILLERS = frozenset({"update", "setdefault"})


def member_symbols(
    body: Iterable[ast.stmt], owner: str, prefix: str, document_id: str, known: Collection[str]
) -> Iterator[SymbolFact]:
    """A `field` symbol for each such name of the class `owner`, whose statements are `body`,
    that `known` (the names the class's other facts give) does not hold. It is enclosed by the
    method that sets it, as a field a method declares is (ruling R27), and has no type."""
    found: dict[str, tuple[str, int]] = {}
    for each in body:
        if isinstance(each, ast.ClassDef):
            found.setdefault(each.name, (owner, each.lineno))
        elif isinstance(each, ast.FunctionDef | ast.AsyncFunctionDef):
            method = method_descriptor(owner, each.name, PY_SIGNATURE)
            for name, line in _set_in(each):
                found.setdefault(name, (method, line))
    for name, (enclosing, line) in found.items():
        if name not in known:
            yield SymbolFact(
                document_id=document_id,
                symbol=f"{prefix}{owner}{name}.",
                construct_kind=ConstructKind.FIELD,
                enclosing=prefix + enclosing,
                line_start=line,
                line_end=line,
                modifiers={"static": enclosing == owner},
            )


def _set_in(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[str, int]]:
    """What `function` sets on its first parameter, a function nested in it too."""
    parameters = [*function.args.posonlyargs, *function.args.args]
    if not parameters:
        return []
    itself = parameters[0].arg
    found: list[tuple[str, int]] = []
    for node in ast.walk(function):
        match node:
            case ast.Attribute(value=ast.Name(id=held), attr=name, ctx=ast.Store()) if (
                held == itself
            ):
                found.append((name, node.lineno))
            case ast.Call(func=called, args=args) if _named(called) in _SETTERS:
                at = next((i for i, one in enumerate(args) if _is(one, itself)), len(args))
                found.extend((_text(name), node.lineno) for name in args[at + 1 : at + 2])
            # `self.__dict__[name] = value`, `self.__dict__.update(given)`, and the dict held
            # under another name (`held = self.__dict__`).
            case ast.Subscript(value=held, slice=name, ctx=ast.Store()) if _names(held, itself):
                found.append((_text(name), node.lineno))
            case ast.Call(func=ast.Attribute(value=held, attr=name)) if name in _FILLERS and _names(
                held, itself
            ):
                found.append((ANY_NAME, node.lineno))
            case ast.Assign(value=held) if _names(held, itself):
                found.append((ANY_NAME, node.lineno))
    return found


def _names(node: ast.expr, itself: str) -> bool:
    """Whether `node` is the dict of the names the object `itself` holds."""
    match node:
        case ast.Attribute(value=held, attr=name):
            return name == ANY_NAME and _is(held, itself)
        case ast.Call(func=ast.Name(id="vars"), args=[held]):
            return _is(held, itself)
    return False


def _text(name: ast.expr) -> str:
    """The name `name` writes, or that it is worked out when the program runs."""
    match name:
        case ast.Constant(value=str(text)):
            return text
    return ANY_NAME


def _is(node: ast.expr, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _named(node: ast.expr) -> str | None:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None
