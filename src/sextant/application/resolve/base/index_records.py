"""The records the value index holds (`value_index.Code`, `value_index.ValueIndex`): what was
read of a module's calls, value edges, declarations, field writes and returns, what its
catalogs state, and the call edges a binding round changes. Each value is final, a tuple, a
frozenset or a mapping of such: the readers (`values/index_reads.py`) convert, and nothing
writes to a record once it is made."""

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
    # facts name none (`settled_owners`), by `(caller, ordinal)`; beside it `identity._heirs`,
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
    # A setter -> the calls of it that no call edge draws (`attribute_setters`).
    setter_calls: Mapping[str, tuple[tuple[str, int], ...]]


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
    # §5a, N1), as `(default, annotation_value)`: what `parameter_markers.parameter_values`
    # is made of. Empty for a JVM module, whose parameters write neither.
    evaluated: Mapping[tuple[str, int], tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]]
    # The return type each method of a `c3` module declares (`signature.returns`), by bare
    # descriptor, as the fact writes it; a method two facts declare differently has none.
    # Read only by the type reader (`Returns.declared_answers`). Empty for a JVM module, whose
    # calls the facts own.
    declared_returns: Mapping[str, Mapping[str, Any]]
    # The type each field of a `c3` module declares (a class-level annotation, `client:
    # HttpClient`, or a module-level one), by bare field symbol, as the fact writes it
    # (`signature.returns`). Read only by the type reader (`AttributeTypes.declared`).
    declared_fields: Mapping[str, Mapping[str, Any]]
    # The fields the facts mark `static`, as bare descriptors: one value for every reader,
    # so `binding`'s unseen-object rule (OI-222) never applies to them.
    static_fields: frozenset[str]


@dataclass(frozen=True, slots=True)
class FieldWrites:
    """What the `field_writes` say each binding is written with, and how."""

    # `field_writes.value`: a binding -> every CONSTANT written into it, as argument-grammar
    # entries (`OI-138` cause 2), each with the method that wrote it where the fact names
    # one. Separate from `ValueEdges.writers` because there is no crossing to make: the value
    # is in the fact, and `binding` answers with it rather than resolving a parameter in
    # another method's frame. The writer is kept for one question only: whether the write
    # is a constructor's, which every instance gets (`binding`'s unseen-object rule).
    constants: Mapping[str, tuple[tuple[str | None, Mapping[str, Any]], ...]]
    # `field_writes.value` again, for a write whose value is a CALL'S RESULT (CP-33 rows 6-7,
    # 2026-10-26): a binding -> (the writing method, the entry), because the entry's `source`
    # is a value id in THAT method's frame and means nothing anywhere else. `binding`
    # resolves it there, as it would the same entry at a call site in that method.
    produced: Mapping[str, tuple[tuple[str, Mapping[str, Any]], ...]]
    # The value a class body writes for a field each object holds (`url: str = "http://a/"`), with
    # the body that writes it: what an object holds whose construction gives it no other
    # (`GivenFields`). The field is one of `instance_fields`, those a class of a module read by
    # name declares so; both are empty for a JVM module.
    defaults: Mapping[str, tuple[tuple[str, Mapping[str, Any]], ...]]
    instance_fields: frozenset[str]
    # `(writer, value id)` and `(writer, parameter index)` for every field write of that value
    # (`field_writes.value.source`, `field_writes.from_parameter`): once in a field, anything
    # can change it.
    stored: frozenset[tuple[str, int]]
    stored_parameters: frozenset[tuple[str, int]]
    # The names a star import of their module can replace (D00 §5 `field_write.replaceable`,
    # ruling R10 of 2026-11-25): the value a write of one states is not the one value the
    # name holds. Read by the step that decides a test alone (`Answer.replaceable`).
    replaceable: frozenset[str]
    # (field, the class whose constructor writes it) for each write a constructor makes under
    # no test of its own body: an object that constructor runs on holds its own value, which
    # a class attribute of the same name never answers (`ClassReads._class_values`).
    init_writes: frozenset[tuple[str, str | None]]
    # (binding, writing method, parameter) -> the tests that parameter write runs under
    # (`field_writes.guards`), for a write every one of whose rows carries the same: a write
    # under none, or under tests that differ between its rows, is absent and read as one
    # under none.
    writers_under: Mapping[tuple[str, str, int], str]


@dataclass(frozen=True, slots=True)
class MethodReturns:
    """What the `method_returns` say each method hands back."""

    # What each method hands back, one entry per return instruction, in the argument
    # grammar. A void return is dropped: it can only answer a site holding no value.
    values: Mapping[str, tuple[tuple[int, Mapping[str, Any]], ...]]
    # The methods with a `method_return` fact at all, a void one too, by bare symbol
    # (`values.control_flow.never_return`).
    returning: frozenset[str]


@dataclass(frozen=True, slots=True)
class Stated:
    """What the first catalog of the run states, less the words this index leaves out
    (`index_build.value_index`): each word is the same on every catalog of a run, and one left
    out, or a run with no catalog, is empty."""

    # The owner classes whose calls take a value WITHOUT handing it off (`Catalog
    # .not_hand_offs`, the user's ruling of 2026-11-02): a compiler's own null checks, which
    # the compiler rather than the author writes and which only test for null and throw. A
    # call to one is no hand-off and no `nested` one; every other call, to any owner, is.
    not_hand_offs: frozenset[str]
    # The hand-offs whose effect a catalog states (`Catalog.hand_off_effects`, spec 2026-11-02
    # rule 7).
    hand_off_effects: tuple[Mapping[str, Any], ...]
    # The library calls that hand back one of their arguments, read a deployment-set key, or
    # return a new object (`Catalog.returns_arguments`), and the module's config model, as
    # `config.with_config_model` hands it over (plan 3 Task 5).
    returns_arguments: tuple[Mapping[str, Any], ...]
    # Every bean model by its id, and the annotations that configure a value: what each
    # parameter the container fills receives (`Catalog.bean_models`, `.value_annotations`).
    bean_models: Mapping[str, Mapping[str, Any]]
    value_annotations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CallEdges:
    """The `call_edges` the walk crosses, by caller and by callee: the four tables a round of
    the receiver binding changes, which makes a new record of them
    (`receiver_binding._with_new_callers`) and keeps every other one."""

    # `bound_to_parameter`, indexed the way the walk asks it: BACKWARD, from a method's
    # parameter to the call sites that bind it. This is the edge that crosses a method
    # boundary and the one §1c's ruling is about.
    #
    # It carries one more kind of binding than the fact of that name: a lambda's CAPTURE,
    # which binds a synthetic body's leading parameters to the arguments of the site that
    # captured them (`bind_captures`, and `OI-150` for what it cost to be missing). The walk
    # treats the two identically because they ARE identical to it — a parameter, and the
    # sites that hand it a value — and a capture is one calling context like any other.
    # Each entry is `(caller, ordinal, argument)`: the site and WHICH of its arguments is
    # the parameter. For a call that is the parameter's own index; for an instance lambda's
    # capture it is one past it, the site's first argument being the body's `this` (`OI-266`).
    callers: Mapping[tuple[str, int], tuple[tuple[str, int, int], ...]]
    # (caller, ordinal) -> every body `call_edges` resolves the site to, in its own order. A
    # site with none is absent: code this module does not have.
    callees: Mapping[tuple[str, int], tuple[str, ...]]
    # Every method that writes a field -> the call sites that call it, `(caller, ordinal)`,
    # off `call_edges`. A field read on one object answers a setter's write only where the
    # setter was called on that object (`Objects.object_writes`), so it needs the CALLS of a
    # writer, which `callers` holds only for one that binds a parameter: a setter writing a
    # constant (`useDefault() { cron = "…"; }`) has none there.
    called_at: Mapping[str, tuple[tuple[str, int], ...]]
    # The sites where a body was actually read. `call_edges` writes a row per site with a
    # NULL callee at the third-party boundary, and that boundary is what separates
    # `external` (we cannot see the producer) from `not_readable` (we can, and it names
    # no value) — a distinction §1d exists to make and the edge query cannot.
    reached: frozenset[tuple[str, int]]
