"""The records the value index holds (`value_index.Code`, `value_index.ValueIndex`): what was
read of a module's calls, value edges, declarations, field writes and returns, and the call
edges a binding round changes. Each value is final, a tuple, a frozenset or a mapping of such:
the readers (`values/index_reads.py`) convert, and nothing writes to a record once it is made."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class CallSites:
    """The projected call sites (`effective_call_sites`), keyed by `(method, ordinal)`."""

    # Every call site AS THE ENGINES SEE IT, by (method, ordinal) — the site's identity
    # everywhere in D01, and `effective_call_sites` keeps both columns.
    sites: Mapping[tuple[str, int], Mapping[str, Any]]
    # (method, value id) -> the ordinals of calls made ON that value, for `escapes`.
    receivers: Mapping[tuple[str, int], tuple[int, ...]]
    # (method, parameter index) -> the ordinals of calls made ON that parameter
    # (`receiver_parameter`): the calls a body the value was handed to makes on it.
    parameter_receivers: Mapping[tuple[str, int], tuple[int, ...]]
    # The projected rows themselves, in the query's order: the order `sites` was filled in.
    rows: tuple[Mapping[str, Any], ...]
    # The calls made through a class rather than an instance (`class_receivers_of`): such a
    # call to one of `Declarations.instance_methods` hands `self` as its first argument
    # (`call_slots`).
    class_receivers: frozenset[tuple[str, int]]
    # The call match's rule for "this call is that method" (spec 2026-12-02 §4a), read by
    # `CallIdentity._identity_matches`: the owner the receiver binding gives each call whose
    # facts name none (`settled_owners`), by `(caller, ordinal)`; beside it `ValueIndex.heirs`,
    # the types a call through which runs an owner's method. Read when the index is built and
    # never later: the binding a later read sees can be another than the one the index holds.
    bound_owners: Mapping[tuple[str, int], str]


@dataclass(frozen=True, slots=True)
class ValueEdges:
    """The `value_edges` the walk follows, by kind, and the captures. What binds a parameter
    (`bound_to_parameter`) is `CallEdges.callers`, which a binding round changes."""

    # `produced_by`: (method, value id) -> the ordinals of the sites that produced it.
    producers: Mapping[tuple[str, int], tuple[int, ...]]
    # `returned_by`: (method, value id) -> (site ordinal, callee) — read its returns.
    returns: Mapping[tuple[str, int], tuple[tuple[int, str], ...]]
    # `written_by`: a binding -> the method that wrote it and the PARAMETER it wrote from,
    # one entry per writer. Several entries is several possible values, which §4 of spec
    # 2026-10-18 rules is the exact answer where every writer is in this module rather than
    # an ambiguity to hedge. Keyed on the binding symbol alone, which is what a `field`
    # argument carries and all the walk has to ask with.
    writers: Mapping[str, tuple[tuple[str, int], ...]]
    # (capturing method, capture site ordinal, argument slot) -> (lambda body, its parameter):
    # the capture fold's own mapping (OI-150/OI-266), read forwards (M6).
    captured_as: Mapping[tuple[str, int, int], tuple[str, int]]


@dataclass(frozen=True, slots=True)
class Declarations:
    """What the declarations of the methods, the constructors and the fields state."""

    # Every method's declared PARAMETER NAMES, by symbol — what a hole in a template is
    # named after (`joined`). The compiler records them (`local_variable_names`), the
    # signature carries them, and a position with no recorded name is `None` rather than a
    # guess: a jar compiled without them is a real case and an invented `arg0` would read as
    # a name the author wrote.
    parameters: Mapping[str, tuple[str | None, ...]]
    # Every method's declared parameter types, as erased symbols (`Parameter.erased_symbol`),
    # positionally — the type a parameter value has (M1, M4).
    parameter_types: Mapping[str, tuple[str | None, ...]]
    # Every method's and constructor's parameters as a call fills them, `(name, kind)` in
    # order (D00 §5a `Parameter.kind`), by symbol: what `Code.argument_slots` binds by. A
    # constructor is here as a method is — `Svc(Session())` fills `Svc.__init__`'s `s`.
    call_parameters: Mapping[str, tuple[tuple[str | None, str | None], ...]]
    # The methods and constructors that take a `self` the receiver fills (`modifiers.static`
    # false): a call through a class (`CallSites.class_receivers`) hands it to them.
    instance_methods: frozenset[str]
    # The functions written `async def` (`modifiers.async`, U9): a call of one already gives
    # its written return as the awaited value.
    coroutines: frozenset[str]
    # Each parameter's written type, `(method, index)` (D00 §5 numbering), for a `c3` module:
    # the type reader answers with it on a path the parameter's callers leave open
    # (`Bindings.open_filled`).
    declared_parameters: Mapping[tuple[str, int], Mapping[str, Any]]
    # Each parameter that writes a `default` or an `annotation_value`, `(method, index)` (D00
    # §5a, N1), as `(default, annotation_value)`: what `ValueIndex.parameter_values` is made
    # of. Empty for a JVM module, whose parameters write neither.
    evaluated: Mapping[tuple[str, int], tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]]
    # The return type each method of a `c3` module declares (`signature.returns`), by bare
    # descriptor, as the fact writes it; a method two facts declare differently has none.
    # Read only by the type reader (`Returns.declared_answers`). Empty for a JVM module, whose
    # calls the facts own.
    declared_returns: Mapping[str, Mapping[str, Any]]
    # The type each field of a `c3` module declares (a class-level annotation, `client:
    # HttpClient`, or a module-level one), by bare field symbol, as the fact writes it
    # (`signature.returns`). Read only by the type reader (`Bindings._declared_field`).
    declared_fields: Mapping[str, Mapping[str, Any]]
    # The fields the facts mark `static`, as bare descriptors: one value for every reader,
    # so `binding`'s unseen-object rule (OI-222) never applies to them.
    static_fields: frozenset[str]
