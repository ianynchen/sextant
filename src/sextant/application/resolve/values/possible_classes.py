"""The classes an object of a written type can be of: its class and each class below it, but none
that is an object of another type (`Live(Base[Reading])` is no `Base[Order]`)."""

from sextant.application.resolve.base.value_index import Code
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.domain.symbols import bare_descriptor, owner_of


class PossibleClasses:
    """A fold of `Code`: it reads nothing a binding round changes."""

    def __init__(self, code: Code) -> None:
        self._types = code.fold(TypeReads)
        self._classes = code.fold(ClassReads)
        self._found: dict[tuple[str, tuple[str, ...]], frozenset[str]] = {}

    def of(self, owner: str, arguments: tuple[str, ...]) -> frozenset[str]:
        """The classes an `owner` with the type `arguments` (`Answer.arguments`) can be of."""
        below = self._classes.type_and_below(owner)
        if not arguments or len(below) == 1:
            return below
        found = self._found.get((owner, arguments))
        if found is None:
            found = frozenset(one for one in below if self._may_be(one, owner, arguments))
            self._found[owner, arguments] = found
        return found

    def runs(self, body: str, owner: str, arguments: tuple[str, ...]) -> bool:
        """Whether a call on an `owner` with the type `arguments` can run `body`, a method: not
        the override of a class below that the object cannot be of."""
        declaring = owner_of(bare_descriptor(body))
        return (
            not arguments
            or declaring in self.of(owner, arguments)
            or declaring not in self._classes.type_and_below(owner)
        )

    def _may_be(self, below: str, owner: str, arguments: tuple[str, ...]) -> bool:
        """Whether an `owner` with the type `arguments` can be a `below`: not where that class
        fills a type variable of `owner` with an unrelated class. One that names no class says
        nothing against it."""
        if below == owner:
            return True
        for name in self._types.class_parameters.get(owner, ())[: len(arguments)]:
            stated = self._classes_of(name, owner, owner, arguments)
            filled = self._classes_of(name, below, owner)
            if stated and filled and not any(self._related(a, b) for a in filled for b in stated):
                return False
        return True

    def _classes_of(
        self, name: str, reader: str, owner: str, arguments: tuple[str, ...] = ()
    ) -> list[str]:
        """The classes `owner`'s type variable `name` is on a `reader`."""
        written = self._types.mapped({"symbol": name}, reader, owner, arguments)
        held = () if written is None else self._types.declared_classes_of(written)
        return [one for one, _, _ in held]

    def _related(self, one: str, other: str) -> bool:
        below = self._classes.type_and_below
        return one in below(other) or other in below(one)
