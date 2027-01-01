"""What a generic class's type parameters are on a subclass: `class Products(Repository[Product])`
makes `Repository`'s `T` a `Product`, through every class between them."""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.dispatch import Dispatch
from sextant.domain.symbols import bare_descriptor, is_type_descriptor

_UNSTATED = {"symbol": "typing/Any#"}  # a type argument no class states


def substituted(
    written: Mapping[str, Any], mapping: Mapping[str, Mapping[str, Any]]
) -> Mapping[str, Any]:
    """`written` with each type variable in it, at its top or in its type arguments (a
    member of its union, the class of its `type[...]`, the element of an `Iterator[_T]`, A12),
    replaced by what `mapping` gives it; one `mapping` does not fill is left as it is."""
    symbol = str(written.get("symbol"))
    if not is_type_descriptor(symbol) and symbol in mapping:
        return mapping[symbol]
    held = written.get("arguments")
    if not held:
        return written
    filled = [substituted(m, mapping) if isinstance(m, Mapping) else m for m in held]
    # The same reference where nothing changed: `declared_classes_of` keeps its answer by it.
    if all(new is old for new, old in zip(filled, held, strict=True)):
        return written
    return {**written, "arguments": filled}


def left_open(written: Mapping[str, Any], parameters: Sequence[str]) -> Mapping[str, Any]:
    """`written` where no class states any of the type `parameters`."""
    return substituted(written, dict.fromkeys(parameters, _UNSTATED))


def names_a_variable(written: Mapping[str, Any]) -> bool:
    """Whether `written` names a type variable, at its top or in its arguments."""
    return not is_type_descriptor(str(written.get("symbol"))) or any(
        names_a_variable(one) for one in written.get("arguments") or [] if isinstance(one, Mapping)
    )


def names_one_of(written: Mapping[str, Any], parameters: Sequence[str]) -> bool:
    """Whether `written` names one of the type `parameters`, at its top or in its arguments."""
    return left_open(written, parameters) is not written


class TypeArguments:
    """Each class's written parents, read once per class. `parameters`: each class's type
    parameters by name, in order (D00 §5a `type_parameters`); `bases`: its parents written with
    type arguments (`supertype`, `generic_interfaces`), by bare class symbol; `limits`: what each
    class writes its type parameters are at least (`T: Base`)."""

    def __init__(
        self,
        parameters: Mapping[str, Sequence[str]],
        bases: Mapping[str, Sequence[Mapping[str, Any]]],
        dispatch: Dispatch | None,
        limits: Mapping[str, Mapping[str, Mapping[str, Any]]],
    ) -> None:
        self._limits = limits
        self._parameters = parameters
        self._bases = bases
        self._dispatch = dispatch
        self._mappings: dict[tuple[str, bool], dict[str, dict[str, Mapping[str, Any]]] | None] = {}

    def mapping(
        self, owner: str, *, limited: bool = False
    ) -> dict[str, dict[str, Mapping[str, Any]]] | None:
        """What each generic ancestor of `owner`'s type parameters are on an `owner`, by
        the typing specification: a written parent `RepositoryBase[Product]` gives
        `RepositoryBase`'s parameters its arguments by position, read through the mapping of
        the class that writes it, up every written parent. A parent written with no type
        arguments states none for itself (`class C(Base)` is `Base[Any]`), and is walked for
        what its own parents state; an argument one path leaves open (`Any`) is what another
        states. None where two paths state different ones. `limited`: a parameter no class
        states is its limit, the one the class nearest to `owner` writes."""
        memo, key = self._mappings, (owner, limited)
        if key in memo:
            return memo[key]
        found: dict[str, dict[str, Mapping[str, Any]]] = {owner: {}}
        pending = [owner]
        conflict = False
        while pending and not conflict:
            current = pending.pop(0)
            unstated = () if current == owner else self._parameters.get(current, ())
            filled = {**dict.fromkeys(unstated, _UNSTATED), **found[current]}
            for base in self._written_parents(current):
                parent = bare_descriptor(str(base.get("symbol")))
                parameters = self._parameters.get(parent, ())
                arguments = [
                    _UNSTATED if a.get("symbol") == _UNSTATED["symbol"] else substituted(a, filled)
                    for a in base.get("arguments") or []
                    if isinstance(a, Mapping)
                ]
                if arguments and len(parameters) != len(arguments):
                    continue
                least = self._limits.get(parent, {}) if limited else {}
                given = {**least, **dict(zip(parameters, arguments, strict=False))}
                known = found.get(parent)
                stated = {p: a for p, a in (known or {}).items() if a != _UNSTATED}
                merged = {**given, **stated}
                if not limited and any(merged[p] != a for p, a in given.items() if a != _UNSTATED):
                    conflict = True
                    break
                if known != merged:
                    found[parent] = merged
                    pending.append(parent)
        if limited and not conflict:
            # What a class states comes before every limit.
            stated_ones = self.mapping(owner)
            conflict = stated_ones is None
            for parent, given in (stated_ones or {}).items():
                found[parent].update({p: a for p, a in given.items() if a != _UNSTATED})
        memo[key] = None if conflict else found
        return memo[key]

    def _written_parents(self, owner: str) -> list[Mapping[str, Any]]:
        """`owner`'s direct parents, each with the type arguments its class statement writes."""
        generic = self._bases.get(owner, ())
        stated = {bare_descriptor(str(base.get("symbol"))) for base in generic}
        direct = [] if self._dispatch is None else self._dispatch.ancestors.get(owner, [])
        return [*generic, *({"symbol": p} for p, _, _ in direct if p not in stated)]
