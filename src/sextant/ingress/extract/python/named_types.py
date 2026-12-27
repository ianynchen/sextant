"""The library types that a module's own facts name, each of which gets a header."""

from collections.abc import Iterable

from sextant.domain.facts import (
    CallArgument,
    CallSiteFact,
    Fact,
    FieldWriteFact,
    MethodReturnFact,
    SymbolFact,
    TypeRef,
)
from sextant.domain.symbols import bare_descriptor, field_type, is_type_descriptor, member_type


def referenced_types(facts: Iterable[Fact]) -> set[str]:
    """Every type symbol, bare, that the module's own facts name: a call's owner, a class
    or an instance argument, a written base, a parameter or return type, each with its type
    arguments. The JVM scanner reads the same from a class file's constant pool."""
    found: set[str] = set()
    for fact in facts:
        if isinstance(fact, SymbolFact):
            for parent in [fact.superclass, *fact.interfaces]:
                if parent is not None:
                    found.add(parent)
            for base in [fact.supertype, *fact.generic_interfaces]:
                if base is not None:
                    _type_symbols(base, found)
            if fact.signature is not None:
                for parameter in fact.signature.parameters:
                    _type_symbols(parameter.type, found)
                    if parameter.erased_symbol is not None:
                        found.add(parameter.erased_symbol)
                if fact.signature.returns is not None:
                    _type_symbols(fact.signature.returns, found)
            for type_parameter in fact.type_parameters:
                for bound in type_parameter.bounds:
                    _type_symbols(bound, found)
        elif isinstance(fact, CallSiteFact):
            if fact.target.owner is not None:
                found.add(fact.target.owner)
            for argument in fact.arguments:
                _argument_symbols(argument, found)
        elif isinstance(fact, MethodReturnFact | FieldWriteFact) and fact.value is not None:
            _argument_symbols(fact.value, found)
    return {bare for bare in map(bare_descriptor, found) if is_type_descriptor(bare)}


def called_types(facts: Iterable[Fact]) -> set[str]:
    """The class each static call of the module's own facts may name: `fastapi/applications#`
    called `FastAPI` names `fastapi/applications/FastAPI#` where that is a class (ruling R17).
    A file writes the call on the module, as it cannot see what the name is, and calling a
    class constructs it: the class gets a header so the resolver can read the construction.
    So does the class a module name a call is made on may hold (`TemplateView.as_view()`,
    written on the field `django/views/generic/base#TemplateView.`), so the resolver can bind
    the call to it; and the class such a name handed to a call may hold (`get(Note)`, written
    `def get(kind: type[T]) -> T`), which says what the call gives."""
    found: set[str] = set()
    for fact in facts:
        if not isinstance(fact, CallSiteFact):
            continue
        for argument in fact.arguments:
            _named_fields(argument, found)
        named = None
        if (
            fact.invoke_kind == "static"
            and fact.target.owner is not None
            and fact.target.name is not None
        ):
            named = member_type(fact.target.owner, fact.target.name)
        elif fact.receiver_field is not None:
            named = field_type(fact.receiver_field)
        if named is not None:
            found.add(bare_descriptor(named))
    return found


def _named_fields(argument: CallArgument, into: set[str]) -> None:
    named = field_type(argument.symbol) if argument.kind == "field" and argument.symbol else None
    if named is not None:
        into.add(bare_descriptor(named))
    for nested in [*(argument.candidates or []), *(argument.elements or [])]:
        _named_fields(nested, into)


def written_symbols(written: TypeRef | None) -> list[str]:
    """Each type symbol `written` names, in order."""
    found: set[str] = set()
    if written is not None:
        _type_symbols(written, found)
    return sorted(found)


def _type_symbols(written: TypeRef, into: set[str]) -> None:
    into.add(written.symbol)
    for argument in written.arguments:
        _type_symbols(argument, into)


def _argument_symbols(argument: CallArgument, into: set[str]) -> None:
    if argument.kind in ("class", "instance") and argument.symbol is not None:
        into.add(argument.symbol)
    for nested in [*(argument.candidates or []), *(argument.elements or [])]:
        _argument_symbols(nested, into)
