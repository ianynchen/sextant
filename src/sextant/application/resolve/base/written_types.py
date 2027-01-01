"""The written-type readers of the value walk (`values/`): what a type the code writes (a
return, a parameter, a field, the overloads of a type header) names, read by the scanner's rules
(`type_solving`) over what a `Code` holds and the type headers state (`declared_types.py`). Each
reads these alone, never the state of a walk (no memo, path, budget or depth of `Walk`)."""

import json
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any

from sextant.application.resolve.base.argument_slots import (
    UNFILLED,
    parameter_slots,
)
from sextant.application.resolve.base.class_names import class_names
from sextant.application.resolve.base.declared_types import (
    GET,
    class_parameters,
    descriptor_tables,
    generic_bases,
    holds_no_none,
)
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.type_arguments import (
    TypeArguments,
    left_open,
    names_one_of,
    substituted,
)
from sextant.application.resolve.base.value_index import (
    INIT,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Code,
)
from sextant.domain.facts import TypeRef
from sextant.domain.symbols import (
    TYPE_OF_TYPE,
    bare_descriptor,
    is_type_descriptor,
    method_descriptor,
    packages_of,
)
from sextant.domain.type_solving import (
    AWAITABLES,
    CALLABLE_TYPE,
    TYPED_DICTS,
    solve_type_variables,
)

# The written types that name no one class (D00 §5a): a union's members are each a type,
# `Any` is every type, and `None` has no method.
_UNION = "typing/Union#"
_ANY = "typing/Any#"
_NONE = "builtins/None#"
# The class of a value the code writes out, by its call-argument kind (a number's is its own).
_WRITTEN_VALUES = {
    "string": "builtins/str#",
    "concat": "builtins/str#",
    "boolean": "builtins/bool#",
    "null": _NONE,
}
# A return written `Self` (D00 §5a): the class the call was made through.
SELF = "Self"

# What `await` runs on its operand (`is_awaitable`).
AWAIT = "__await__"


@lru_cache(maxsize=4096)
def _parsed(text: str) -> Mapping[str, Any]:
    """A type argument as `Answer.arguments` holds it (JSON text), read back."""
    parsed: Mapping[str, Any] = json.loads(text)
    return parsed


def _written(typed: TypeRef) -> str:
    """A type argument as `declared_classes` writes it."""
    return json.dumps(typed.model_dump(mode="json"), sort_keys=True)


def type_argument(symbol: str, arguments: Sequence[str] = ()) -> str:
    """A type argument an `Answer` holds: the class `symbol` with its own type `arguments`."""
    given = [TypeRef.model_validate(_parsed(one)) for one in arguments]
    return _written(TypeRef(symbol=symbol, arguments=given))


def _given(
    parameters: Sequence[str], arguments: Sequence[Mapping[str, Any]]
) -> dict[str, Mapping[str, Any]]:
    """Each of a class's type parameters with the argument written for it, by position. Only a
    tuple is written with more: `tuple[A, B]` holds an `A` and a `B`, so an item read from it with
    no position is one of the two."""
    if len(parameters) == 1 and len(arguments) > 1:
        held = [
            one
            for written in arguments
            for one in (written["arguments"] if written.get("symbol") == _UNION else [written])
        ]
        nullable = any(bool(written.get("nullable")) for written in arguments)
        return {parameters[0]: {"symbol": _UNION, "arguments": held, "nullable": nullable}}
    return dict(zip(parameters, arguments, strict=False))


def same_type(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two written types name the same type, type arguments and all."""
    if one.get("symbol") != other.get("symbol"):
        return False
    first, second = one.get("arguments") or [], other.get("arguments") or []
    return len(first) == len(second) and all(
        same_type(a, b) for a, b in zip(first, second, strict=True)
    )


def declared_classes(
    written: Mapping[str, Any],
    dispatch: Dispatch | None,
    packages: Mapping[str, bool] | None = None,
) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
    """The classes a declared type reference (`TypeRef`, as a fact writes it) names: itself,
    or each member of a union, `None` aside, each with whether the value IS the class: a
    `type[X]`, kept as the scanner writes it (A11), so a call syntax makes on it reads the
    class object, and a plain `X` is an object of it; and with the type arguments written on
    it, as JSON text (A12, `Answer.arguments`). Empty where one names no class the
    workspace knows: `Any`, the root type every value is, a type variable, a type the file
    did not name, or a name no class of the module or type header carries (an alias another
    file assigns, `Logger = structlog.stdlib.BoundLogger`, is a field, not a class). A type of a
    package none of which was read (`_not_read`, by the `packages` that were: a library that is
    not installed) is the class it is written as: no code says otherwise."""
    if dispatch is None:
        return ()

    def members(one: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        if one.get("symbol") != _UNION:
            return [one]
        return [m for m in one.get("arguments") or [] if isinstance(m, Mapping)]

    def given(one: Mapping[str, Any]) -> tuple[str, ...]:
        return tuple(
            json.dumps(argument, sort_keys=True)
            for argument in one.get("arguments") or []
            if isinstance(argument, Mapping)
        )

    named: list[tuple[str, bool, tuple[str, ...]]] = []
    for member in members(written):
        held = member.get("arguments") or []
        if member.get("symbol") == TYPE_OF_TYPE and len(held) == 1 and isinstance(held[0], Mapping):
            named.extend((str(one.get("symbol")), True, given(one)) for one in members(held[0]))
        else:
            named.append((str(member.get("symbol")), False, given(member)))
    named = [one for one in named if one[0] != _NONE]
    if not named or not all(
        is_type_descriptor(m)
        and m not in (_ANY, dispatch.root)
        and (
            m in dispatch.scanned
            or m in dispatch.headers
            or (bool(packages) and _not_read(m, packages or {}))
        )
        for m, _, _ in named
    ):
        return ()
    return tuple(dict.fromkeys(named))


def _read_packages(dispatch: Dispatch) -> dict[str, bool]:
    """Each package a class was read of, here or below it, with whether the package holds one
    itself. A module's own functions are read under its name (`a/b#`), which is no class of `a`
    where `a/b` holds others. The module's own code is read whole, so its first package counts
    as one that holds a class."""
    read = {one for one in (*dispatch.scanned, *dispatch.headers) if is_type_descriptor(one)}
    found = {package: False for type_ in read for package in packages_of(type_)}
    modules = {f"{package}#" for package in found}
    found.update({packages_of(one)[-1]: True for one in read - modules})
    found.update({packages_of(module)[0]: True for module in dispatch.own_modules})
    return found


def _not_read(type_: str, packages: Mapping[str, bool]) -> bool:
    """Whether nothing was read of the library that holds `type_`. Libraries can share a folder
    that holds no class itself (`google/`): then the folder below it says."""
    for package in packages_of(type_):
        holds = packages.get(package)
        if holds is not False:
            return holds is None
    return False


def bound_owner(answer: Answer) -> str | None:
    """The type a receiver answer binds a call to (spec 2026-11-06 §3b): a `symbol` literal
    naming a TYPE — the class a value was built from, or the class itself — and nothing
    else. A symbol naming a member is no owner."""
    if answer.kind != LITERAL or answer.literal_kind != SYMBOL:
        return None
    named = str(answer.value)
    return named if is_type_descriptor(named) else None


class TypeReads:
    """What the types a module writes name. A fold of `Code`: it reads nothing a binding round
    changes, so its answers stay for as long as the `Code`. Every table of the type headers is
    empty for a JVM module, for which none is read (`CallRules.type_headers`)."""

    def __init__(self, code: Code) -> None:
        self._dispatch = code.dispatch
        self._sites = code.calls.sites
        self._edges = code.edges
        self._declared = code.declared
        workspace, headers = code.workspace, code.rules.type_headers
        tables = descriptor_tables(workspace) if headers else {}
        # Python's attribute lookup (task 9c re-review N1): each class that declares `__get__`,
        # a module class's or a header-read library class's, to what its `__get__` is written to
        # return and whether its constructor takes a callable; the module types, whose
        # attributes no descriptor reads; and each function's written return by `(owner, name)`,
        # a library class's off its type header too. Read by `bindings._through_descriptors`.
        self.descriptors: Mapping[str, tuple[Mapping[str, Any] | None, bool]] = tables.get(
            "descriptors", {}
        )
        self.module_types: frozenset[str] = tables.get("module_types", frozenset())
        self.function_returns: Mapping[tuple[str, str], Mapping[str, Any]] = tables.get(
            "function_returns", {}
        )
        # Each library method's overloads its type header lists, `(owner, name)`, as written:
        # each `(parameters, returns)`, the receiver taken, each parameter as the `method` symbol
        # fact writes it (`overload`, A12).
        self.header_overloads: Mapping[
            tuple[str, str], tuple[tuple[tuple[Any, ...], Mapping[str, Any] | None], ...]
        ] = tables.get("header_overloads", {})
        # Each method a library class's type header lists, `(owner, name)`, its body read or not:
        # a method the class defines, which a stated entry on an ancestor does not reach past
        # (`StatedValues._stated_on_ancestor`, OI-521).
        self.header_methods: frozenset[tuple[str, str]] = tables.get("header_methods", frozenset())
        # The library classes whose type header read their body (`methods` written, even empty):
        # what they declare is known, `__get__` among it (`plain_attribute`).
        self.header_bodies: frozenset[str] = tables.get("header_bodies", frozenset())
        # Each class's type parameters by name, in order (D00 §5a `type_parameters`), and its
        # written parents with their type arguments (`supertype`, `generic_interfaces`), by bare
        # class symbol: what a generic class's parameters are on a subclass
        # (`class ProductRepository(RepositoryBase[Product])`), across files (`TypeArguments`).
        written = class_parameters(workspace) if headers else {}
        self.class_parameters: Mapping[str, tuple[str, ...]] = {
            class_: tuple(listed) for class_, listed in written.items()
        }
        # What a type variable of the class is at least (`class Box[T: Item]`), where it says so.
        self._limits = {
            class_: limits
            for class_, listed in written.items()
            if (limits := {name: limit for name, limit in listed.items() if limit is not None})
        }
        self._arguments = TypeArguments(
            self.class_parameters,
            generic_bases(workspace) if headers else {},
            self._dispatch,
            self._limits,
        )
        # Which names another file imports are classes (`argument_type`).
        self._class_names = class_names(workspace) if headers else None
        self._packages = (
            _read_packages(self._dispatch) if headers and self._dispatch is not None else None
        )
        # `declared_classes_of`'s answers, by the written reference's identity (the reference kept
        # beside its answer, so an identity is never read for another).
        self._classes_of: dict[int, tuple[Any, tuple[tuple[str, bool, tuple[str, ...]], ...]]] = {}
        # `at_limits`' answers, kept the same way.
        self._at_limits: dict[tuple[int, str], tuple[Any, Mapping[str, Any]]] = {}

    def argument_type(self, method: str, argument: Mapping[str, Any]) -> TypeRef | None:
        """The type of an argument of a call in `method` as it is written there, for filling the
        callee's own type variables (`solved`): an object constructed (`Session()`, also
        the static call that names another file's class, read as the construction it is); a
        class named, of the file itself (`class` kind) or imported from another (a read of that
        file's name, `class_names`), as the class object it is, `type[X]`
        (A11: `type[T]` given it fills `T` with `X`, and a plain `T` holds the class); a
        function, as the callable it is (`Callable[R]`,
        `R` its written return); a list or tuple display of objects of one class, as that
        container of it; a parameter or the result of a function of the module, as the type
        written for it; an attribute no `__get__` reads, as the type written for it; a literal, as
        its builtin class. None for any other value."""
        kind, symbol = argument.get("kind"), argument.get("symbol")
        if kind in _WRITTEN_VALUES:
            return TypeRef(symbol=_WRITTEN_VALUES[kind])
        if kind == "number":
            return TypeRef(symbol=f"builtins/{type(argument.get('value')).__name__}#")
        if kind == "field" and isinstance(symbol, str) and self._class_names is not None:
            named = self._class_names.named(bare_descriptor(symbol))
            if named is None:
                kept = self._declared.declared_fields.get(bare_descriptor(symbol))
                plain = kept is not None and self.plain_attribute(str(kept.get("symbol")))
                return TypeRef.model_validate(kept) if plain else None
            kind, symbol = "class", named
        if kind == "class" and isinstance(symbol, str) and is_type_descriptor(symbol):
            return TypeRef(symbol=TYPE_OF_TYPE, arguments=[TypeRef(symbol=symbol)])
        if kind == "instance" and isinstance(symbol, str) and is_type_descriptor(symbol):
            return TypeRef(symbol=symbol)
        source = argument.get("source")
        if kind == UNRESOLVED and source is not None:
            made = self._edges.producers.get((method, int(str(source))), ())
            row = self._sites.get((method, min(made))) if made else None
            if (
                row is not None
                and row["name"] == INIT
                and row.get("invoke_kind") == "special"
                and row.get("owner") is not None
            ):
                return TypeRef(symbol=str(row["owner"]))
            return None if row is None else self._function_return(row)
        if kind == "parameter" and argument.get("value") is not None:
            written = self._declared.declared_parameters.get((method, int(str(argument["value"]))))
            return None if written is None else TypeRef.model_validate(written)
        if kind == "lambda" and isinstance(symbol, str):
            returned = self._declared.declared_returns.get(bare_descriptor(symbol))
            if returned is None:
                return None
            return TypeRef(symbol=CALLABLE_TYPE, arguments=[TypeRef.model_validate(returned)])
        if kind == "array" and isinstance(symbol, str):
            held = {
                None if typed is None or typed.arguments else typed.symbol
                for typed in (self.argument_type(method, e) for e in argument.get("elements") or [])
            }
            if len(held) == 1 and None not in held:
                return TypeRef(symbol=symbol, arguments=[TypeRef(symbol=str(held.pop()))])
        return None

    def _function_return(self, row: Mapping[str, Any]) -> TypeRef | None:
        """The written return of the module's function the static call `row` names, where no
        decorator replaced the name."""
        owner, name = str(row.get("owner")), str(row["name"])
        if row.get("invoke_kind") != "static" or f"{owner}{name}." in self._declared.static_fields:
            return None
        written = self._declared.declared_returns.get(
            method_descriptor(owner, name, str(row["descriptor"]))
        )
        return None if written is None else TypeRef.model_validate(written)

    def receiver_arguments(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        """The type arguments written on the parameter or the attribute the call `row` is made
        on, as `Answer.arguments` holds them (`def f(repo: Repo[User])`: `repo.get()` gives a
        `User`), where a class written there is the class the call names."""
        position, field = row.get("receiver_parameter"), row.get("receiver_field")
        if field is not None:
            written = self._declared.declared_fields.get(str(field))
        elif position is not None:
            at = (str(row["caller"]), int(str(position)))
            written = self._declared.declared_parameters.get(at)
        else:
            return ()
        held = () if written is None else self.declared_classes_of(written)
        # `kind()` with `kind: type[Rows[One]]` makes a `Rows[One]`.
        made = row.get("name") == INIT
        named = [given for one, is_, given in held if one == row.get("owner") and is_ == made]
        return named[0] if len(named) == 1 else ()

    def declared_classes_of(
        self, written: Mapping[str, Any]
    ) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
        """`declared_classes` over the module's dispatch, kept per written reference: the type
        reader asks it of one declaration on every path through it."""
        held = self._classes_of.get(id(written))
        if held is not None and held[0] is written:
            return held[1]
        found = declared_classes(written, self._dispatch, self._packages)
        self._classes_of[id(written)] = (written, found)
        return found

    def narrower_classes(
        self, answer: Answer, written: tuple[Answer, ...], *, subclasses: bool = True
    ) -> tuple[Answer, ...]:
        """The classes a written return names (`written`) where each is a strict subclass of
        the declared class `answer` names (unless `subclasses` is False), or that class with
        its type arguments where `answer` leaves them open (`list[T]` with `T` unfilled
        against a written `list[Model]`); empty where one is neither."""
        dispatch = self._dispatch
        held = bound_owner(answer)
        if dispatch is None or held is None:
            return ()
        below = {
            named
            for one in written
            if (named := bound_owner(one)) not in (None, held)
            and held in dispatch.order_through_headers(str(named))[0]
        }
        open_arguments = self._open_arguments(answer, dispatch)
        if not written or not all(
            one.class_object == answer.class_object
            and (
                (subclasses and bound_owner(one) in below)
                or (bound_owner(one) == held and open_arguments and bool(one.arguments))
            )
            for one in written
        ):
            return ()
        return written

    def leaves_open(self, answer: Answer) -> bool:
        """Whether `answer` is an object of a generic class whose type arguments it does not
        say (`Hub[T]`, `Hub` of `class Hub(Generic[T])`): another value may say them."""
        return (
            self._dispatch is not None
            and bool(self.class_parameters.get(bound_owner(answer) or ""))
            and self._open_arguments(answer, self._dispatch)
        )

    @staticmethod
    def _open_arguments(answer: Answer, dispatch: Dispatch) -> bool:
        # An argument is open where it names no class: a type variable, written bare (`T`) or,
        # imported from another module, as a symbol of it (`sqlalchemy/engine/_result_cy/_R#`).
        return not answer.arguments or any(
            not is_type_descriptor(named := str(_parsed(one).get("symbol")))
            or (named not in dispatch.scanned and named not in dispatch.headers)
            for one in answer.arguments
        )

    def admits_no_none(self, callee: str) -> bool:
        """Whether `callee` writes a return type that holds no `None` (not `X | None`)."""
        return holds_no_none(self._declared.declared_returns.get(bare_descriptor(callee)))

    def solved(
        self, written: Mapping[str, Any], row: Mapping[str, Any], callee: str
    ) -> Mapping[str, Any]:
        """`written`, the return `callee` declares, with the function's own type variables
        filled by the types of the call's arguments (A5, `type_solving`, the scanner's rule):
        `def first[T](xs: list[T]) -> T` called with `[Session()]` gives a `Session`. An
        argument's type is what it is written as here (`argument_type`)."""
        if is_type_descriptor(str(written.get("symbol"))) and not written.get("arguments"):
            return written
        parameters = self._declared.call_parameters.get(callee)
        arguments = row.get("arguments") or []
        if not parameters or not arguments:
            return written
        written_parameters: list[TypeRef] = []
        actual: list[TypeRef] = []
        for position, slot in enumerate(parameter_slots(arguments, parameters)):
            declared = self._declared.declared_parameters.get((callee, position))
            typed = (
                None
                if slot == UNFILLED
                else self.argument_type(str(row["caller"]), arguments[slot])
            )
            if declared is not None and typed is not None:
                written_parameters.append(TypeRef.model_validate(declared))
                actual.append(typed)
        solved = self.type_variables(written_parameters, actual)
        if not solved:
            return written
        return substituted(
            written, {name: typed.model_dump(exclude_none=True) for name, typed in solved.items()}
        )

    def type_variables(
        self, written: Sequence[TypeRef], actual: Sequence[TypeRef]
    ) -> Mapping[str, TypeRef]:
        """`solve_type_variables`, a class read as each class of its lookup order."""
        return solve_type_variables(written, actual, as_base=self.as_base)

    def as_base(self, actual: TypeRef, base: str) -> TypeRef | None:
        """`actual` as the class `base` of its lookup order, `base`'s type parameters filled
        through `actual`'s written parents (`TypeArguments`) and its own type arguments; None where
        `base` is not one of them or a parameter is left unfilled."""
        if actual.symbol == base:
            return actual
        mappings = self._arguments.mapping(actual.symbol)
        through = None if mappings is None else mappings.get(base)
        parameters = self.class_parameters.get(base, ())
        own_parameters = self.class_parameters.get(actual.symbol, ())
        if through is None or not parameters or len(own_parameters) != len(actual.arguments):
            return None
        own = {
            name: typed.model_dump(exclude_none=True)
            for name, typed in zip(own_parameters, actual.arguments, strict=True)
        }
        filled = [substituted(through[p], own) if p in through else None for p in parameters]
        if any(f is None for f in filled):
            return None
        return TypeRef(symbol=base, arguments=[TypeRef.model_validate(f) for f in filled])

    def arguments_as(self, answer: Answer, owner: str) -> tuple[str, ...]:
        """The type arguments `answer` has as an `owner`: its own, or those the parents of its
        class state (a `Low` of `class Low(Rows[One])` is a `Rows[One]`); none where not said."""
        held = bound_owner(answer)
        if held is None or held == owner:
            return answer.arguments if held else ()
        given = [TypeRef.model_validate(_parsed(one)) for one in answer.arguments]
        base = self.as_base(TypeRef(symbol=held, arguments=given), owner)
        return () if base is None else tuple(_written(one) for one in base.arguments)

    def mapped(
        self,
        written: Mapping[str, Any],
        owner: str,
        declaring: str | None,
        arguments: tuple[str, ...] = (),
        *,
        self_type: str | None = None,
        own_object: bool = False,
    ) -> Mapping[str, Any] | None:
        """`written`, declared on `declaring`, as it reads on an `owner` (`Self` as the `owner`
        with its type `arguments`, or as `self_type`, where the object is of another class): each type variable
        of `declaring` replaced by what `owner`'s written parents give it (`TypeArguments`), and
        `owner`'s own type variables by the receiver's type `arguments` (A12: `dict[str,
        Client]` gives `dict`'s `_VT` `Client`, by position as `TypeArguments.mapping` gives a parent's, the
        first ones where fewer are written). None where two parents give one variable two
        types: no one answer. `own_object`: read by a method on its own object, where a type
        variable nothing fills is its limit (on another object, its type arguments
        may say more)."""
        held = [_parsed(text) for text in arguments]
        limits = self._limits.get(owner, {}) if own_object else {}
        given = {**limits, **_given(self.class_parameters.get(owner, ()), held)}
        itself = {"symbol": owner, "arguments": held}
        own = {SELF: itself if self_type is None else {"symbol": self_type}}
        if declaring is None or declaring == owner:
            return substituted(written, {**given, **own})
        mappings = self._arguments.mapping(owner, limited=own_object)
        if mappings is None:
            return None
        through = {
            name: substituted(held, given) for name, held in (mappings.get(declaring) or {}).items()
        }
        return substituted(written, {**through, **own})

    def at_limits(self, written: Mapping[str, Any], owner: str) -> Mapping[str, Any]:
        """`written` on a parameter of a method of `owner`, each type variable of the class its
        limit, as `mapped` reads what the method's own object holds."""
        limits = self._limits.get(owner)
        if limits is None:
            return written
        held = self._at_limits.get((id(written), owner))
        if held is None or held[0] is not written:
            held = self._at_limits[id(written), owner] = (written, substituted(written, limits))
        return held[1]

    def is_awaitable(self, owner: str) -> bool | None:
        """Whether `await` runs on an `owner`: a type of its lookup order is one of
        `type_solving.AWAITABLES` or lists or defines `__await__`; None where the order is not
        all read (a header with no body read, a parent not read). An awaitable class is never
        what an awaited call gives (`awaited`, U8), nor a one-class answer for a call that is
        not awaited (`_one_class`; fix round 5)."""
        dispatch = self._dispatch
        assert dispatch is not None
        order, unread = dispatch.order_through_headers(owner)
        if unread is not None or any(
            type_ not in self.header_bodies and type_ not in dispatch.scanned for type_ in order
        ):
            return None
        return any(
            type_ in AWAITABLES
            or (type_, AWAIT) in self.header_methods
            or AWAIT in dispatch.declared_names.get(type_, ())
            for type_ in order
        )

    def own_variables(self, owner: str) -> tuple[str, ...]:
        """The type variables of the class `owner`, as `Answer.arguments` holds them: a call on
        the class itself (`Rows.of(kind)`) states none of them, and its arguments may fill them."""
        return tuple(json.dumps({"symbol": one}) for one in self.class_parameters.get(owner, ()))

    def names_variable_of(self, owner: str | None, arguments: tuple[str, ...]) -> bool:
        """Whether a type of `arguments` names a type variable of the class `owner`."""
        names = self.class_parameters.get(owner or "", ())
        return bool(names) and any(names_one_of(_parsed(one), names) for one in arguments)

    def filled(self, written: Mapping[str, Any], owner: str, declaring: str) -> bool:
        """Whether `written`, declared on `declaring`, names a type variable of it that an `owner`
        fills (`data: T` on a `Live(Base[Reading])`, not on a `Live(Base)`)."""
        parameters = self.class_parameters.get(declaring, ())
        if owner == declaring or not names_one_of(written, parameters):
            return False
        mapped = self.mapped(written, owner, declaring)
        if mapped is None or mapped == left_open(written, parameters):
            return False
        return not names_one_of(mapped, (*parameters, *self.class_parameters.get(owner, ())))

    def descriptor_of(self, held: str) -> tuple[Mapping[str, Any] | None, bool] | None:
        """The `__get__` of the first class of `held`'s lookup order declaring one (`held` first),
        None where none does."""
        declaring = self._declares_get(held)
        return None if declaring is None else self.descriptors[declaring]

    def object_read(
        self, held: str, arguments: tuple[str, ...], reader: str, on_class: bool = False
    ) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
        """The classes a read of an attribute declared `held` gives on an object of the class
        `reader`, or on that class itself (`on_class`), which has no `instance`: what `held`'s `__get__` overloads (its type header's) state for one, the first
        whose `instance` a `reader` is, its type variables filled by `held`'s type `arguments`
        (Python's lookup: `Link[C, C]` read on an `Order` is a `C`). Empty where which one runs
        is not known, or it names no class."""
        declaring = self._declares_get(held)
        dispatch = self._dispatch
        if declaring is None or dispatch is None:
            return ()
        order, unread = dispatch.order_through_headers(reader)
        for parameters, returns in self.header_overloads.get((declaring, GET), ()):
            instance = (parameters[0].get("type") or {}) if parameters else {}
            symbol = instance.get("symbol")
            if symbol == _NONE and not on_class:
                continue
            if symbol not in (
                (_NONE, _ANY, dispatch.root) if on_class else (_ANY, dispatch.root, *order)
            ):
                if on_class:
                    continue
                if unread is not None or not is_type_descriptor(str(symbol)):
                    return ()
                continue
            given = None if returns is None else self.mapped(returns, held, declaring, arguments)
            return () if given is None else declared_classes(given, dispatch, self._packages)
        return ()

    def _declares_get(self, held: str) -> str | None:
        dispatch = self._dispatch
        seen: set[str] = set()
        # The lookup order first, then what is above a class it ends at.
        pending = [held] if dispatch is None else [held, *dispatch.order_through_headers(held)[0]]
        while pending:
            current = pending.pop(0)
            if current in seen:
                continue
            seen.add(current)
            if current in self.descriptors:
                return current
            if dispatch is not None:
                pending.extend(parent for parent, _, _ in dispatch.ancestors.get(current, []))
        return None

    def plain_attribute(self, declared: str) -> bool:
        """Whether reading an attribute declared `declared` gives a `declared`, by the
        scanner's rule on a direct read (`WrittenReturns._is_descriptor`): every type of its lookup
        order, placed through the type headers, had what it declares read (a class of the
        module, or a library class whose header read its body), and none defines `__get__`.
        A descriptor's read runs `__get__` (SQLAlchemy's `Mapped[T]` gives a `T`), and a type
        whose body is not read may be one. An object of a `TypedDict` is a plain `dict`."""
        dispatch = self._dispatch
        if dispatch is None:
            return False
        order, unread = dispatch.order_through_headers(declared)
        if unread is not None and unread not in TYPED_DICTS:
            return False
        return all(
            (type_ in TYPED_DICTS or type_ in dispatch.scanned or type_ in self.header_bodies)
            and GET not in dispatch.declared_names.get(type_, ())
            and (type_, GET) not in self.header_methods
            for type_ in order
        )
