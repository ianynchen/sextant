"""Tests for the backward value walk (`resolve/values/`, spec 2026-09-22 §1b–§1d).

**Hand-built facts, MODULE-PREFIXED, for OI-4's reason** — the one
`test_return_flow.py` and `test_call_edges.py` both state at length: one identity
has two string spellings, a call target composes BARE and a body's symbol carries
its module coordinates, and a join across the two matches nothing on a real module
while passing on a fixture that spells everything alike. The walk crosses that
boundary at every `bound_to_parameter` and every `returned_by` edge, so every
symbol below is spelled the way a real scan spells it.

The two tables the edge query reads are built by the passes that own them
(`record_return_flows`, `record_call_edges`) rather than inserted by hand: a
fixture that wrote `return_flows` itself would prove the walk agrees with the test
author about what a return flow is, which is not the question.

**The M-1 test is first on purpose** (spec §0c). It is why the primitive is a path,
and nothing else in this file would catch a regression to per-position resolution:
every other test here has one slot, and a per-position walk answers those exactly
as a per-path one does.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fixture_module import declared_parameters, write_fixture_module_fact
from resolving import resolve_site, value_index

from flow_facts import straight_line
from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve import values
from sextant.application.resolve.base.effective_calls import effective_call_sites
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import LITERAL, UNRESOLVED, Answer
from sextant.application.resolve.engines import fluent
from sextant.application.resolve.passes import prefix_installers
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.passes.shadow import record_value_resolutions
from sextant.application.resolve.shapes.arguments import channel_of_answer
from sextant.application.resolve.shapes.call_urls import url_of_answer
from sextant.application.resolve.values import (
    CHAIN,
    PRODUCER,
    PRODUCER_CALL,
    PRODUCER_OBJECT,
    REASONS,
    RECEIVER,
    Binding,
    Producer,
    called_function,
    core,
    producer_paths,
    producers_of,
    terms,
)
from sextant.application.resolve.values.walking import Reader
from sextant.domain.closed_sets import ConstructKind, OriginTier
from sextant.domain.factfile import write_fact_file
from sextant.domain.facts import (
    CallArgument,
    CallSiteFact,
    CallTarget,
    Document,
    Fact,
    FieldWriteFact,
    MethodReturnFact,
    ModuleFact,
    Parameter,
    Signature,
    SymbolFact,
    TypeRef,
)
from sextant.domain.symbols import PY_SIGNATURE, disambiguator_of, method_descriptor
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

_MODULE = "sextant-jvm maven com.acme/orders-service 1.0.0 "
_PKG = "com/acme/orders/values/"

# The sink every fixture site calls: deliberately NOT declared, so it is the
# third-party boundary `call_edges` draws with a NULL callee. What the walk
# answers is about the site's ARGUMENTS, and a declared sink would add bodies
# that say nothing about them.
_REGISTRY = _PKG + "Registry#"
_ONE = "(Ljava/lang/String;)V"
_PAIR = "(Ljava/lang/String;Ljava/lang/Class;)V"
_MANY = "([Ljava/lang/String;)V"
_MAKES_STRING = "()Ljava/lang/String;"
_MAKES_OBJECT = "()Ljava/lang/Object;"
_TAKES_STRING = "(Ljava/lang/String;)V"
_TAKES_TWO_STRINGS = "(Ljava/lang/String;Ljava/lang/String;)V"

_REGISTRAR = _PKG + "Registrar#"
_CALLER = _PKG + "Caller#"
_NAMES = _PKG + "Names#"
_PUBLISHER = _PKG + "Publisher#"
_ARRAYS = _PKG + "Arrays#"
_MUTATOR = _PKG + "Mutator#"
_BUFFER = _PKG + "Buffer#"
# `Buffer`'s supertype, as the hierarchy a producer-identity reader hands the walk names it.
_BASE = _PKG + "Base#"
_BUFFER_ANCESTORS = {_BUFFER: [(_BASE, "extends", True)]}
# What the mutation fixtures' producer hands back: a `Buffer`, the type every call made on the
# value is made on — a `String` cannot be changed by any call (spec 2026-11-02 rule 3).
_MAKES_BUFFER = "()L" + _BUFFER[:-1] + ";"
_BINDER = _PKG + "Binder#"
# A binding whose WRITER the facts name — the sixth edge's own shape (spec
# 2026-10-18). `Written#<init>(String)` assigns its parameter to the field, and two
# callers construct it with different literals, so the edge resolves to BOTH.
_WRITTEN = _PKG + "Written#"
# A lambda that CLOSES OVER a value — the seventh edge's own shape (`OI-150`).
# `Closing#install` captures a literal into `Closing#body`, whose parameter 0 is that
# capture; nothing calls `body` directly, so without the edge its parameter is `external`.
_CLOSING = _PKG + "Closing#"
# A binding whose only write is a constant the walk has NO literal kind for — a class
# constant, which `private Class<Order> t = Order.class` produces. The fact is emitted (the
# grammar has a `class` kind); the walk cannot turn it into a value.
# A value that reaches a concat THROUGH a rendering call — javac's own
# `String.valueOf(Object)` around a non-String operand, which is the shape every address
# assembled from an object has (`OI-138` cause 3, CP-39).
_RENDERED = _PKG + "Rendered#"
_UNREADABLE = _PKG + "Unreadable#"
# Bindings that HOLD a list (ruled 2026-11-23: a list held in a name is read when its exact
# values are known): `listed = ["a", "b"]`, `aliased = listed`, `summed = ["a"]` then
# `summed = [*summed, "b"]`, and `partly = ["a", <no name>]`, each read by its own method.
_HELD = _PKG + "Held#"
# Bindings written from a CALL'S RESULT (CP-33 rows 6-7, 2026-10-26). `ProbeKt` is Kotlin's
# file class for a top-level `val client = HttpClient(CIO) { … }` — spelled exactly as the
# CP-54 probe module's bytecode spells it — whose `<clinit>` stores an unscanned factory's
# result with `putstatic`. `Property` is a class whose constructor stores an IN-MODULE call's
# result into its own property with `putfield`.
_PROBE_KT = "probe/ProbeKt#"
_HTTP_CLIENT = (
    "io/ktor/client/HttpClientKt#",
    "HttpClient",
    (
        "(Lio/ktor/client/engine/HttpClientEngineFactory;Lkotlin/jvm/functions/Function1;)"
        "Lio/ktor/client/HttpClient;"
    ),
)
_PROPERTY = _PKG + "Property#"
# A coroutine continuation's spill slot, as kotlinc 2.2 compiles it (CP-54 probe,
# `MainKt$main$1`): `invokeSuspend` writes `this.L$0 = SpillingKt.nullOutSpilledVariable(x)` —
# a library helper whose body is `aconst_null; areturn` — and the slot's REAL value is written
# in `create()` as `other.L$0 = p`, a write into another object that no fact reports.
_SPILL = _PKG + "Spill$1#"
_NULL_OUT = (
    "kotlin/coroutines/jvm/internal/SpillingKt#",
    "nullOutSpilledVariable",
    "(Ljava/lang/Object;)Ljava/lang/Object;",
)
# The PRODUCER reader's own shapes (Task 9): a client the unscanned factory builds and the
# same method uses, one built and handed to another method as an argument, and a binding two
# methods write from two factory calls.
_CLIENTS = _PKG + "Clients#"
_POOLED = _PKG + "Pooled#"
_TAKES_CLIENT = "(Lio/ktor/client/HttpClient;)V"
_FACTORY_IDENTITY = (_HTTP_CLIENT[0], _HTTP_CLIENT[1])
# `val derivedClient = client.config { … }` in the same `<clinit>`: the receiver is a
# `getstatic` of `client`, whose own value id no other fact names (CP-54 probe).
_CONFIG = (
    "io/ktor/client/HttpClient#",
    "config",
    "(Lkotlin/jvm/functions/Function1;)Lio/ktor/client/HttpClient;",
)
_ENTRY = _PKG + "Entry#"
_OUTSIDE = _PKG + "Outside#"
# The identity arm's producer (spec §2): deliberately NOT declared, so every value it
# hands back is `external` until an `identified_by` entry says which of its arguments IS
# that value — which is the real shape, since the producers catalogs write hop
# declarations for live in jars (`jakarta.jms.Session`, `ProjectSubscriptionName`).
_NAME = _PKG + "Name#"
_IDENTIFIED = _PKG + "Identified#"
_UNREAD = _PKG + "Unread#"
_LOOP = _PKG + "Loop#"
_ASSEMBLER = _PKG + "Assembler#"
_PRESERVED = _PKG + "Preserved#"
_AUTHORITY_CHAIN = _PKG + "AuthorityChain#"
_JOINER = _PKG + "Joiner#"
_HALF_JOINER = _PKG + "HalfJoiner#"
_CONFIG_JOINER = _PKG + "ConfigJoiner#"
_TWO_HOLES = _PKG + "TwoHoles#"
_RECEIVING = _PKG + "Receiving#"
_FACTORY = _PKG + "Factory#"
_DEEP = _PKG + "Deep#"
_DIAMOND = _PKG + "Diamond#"

_ORDER_WORKER = _PKG + "OrderWorker#"
_BILLING_WORKER = _PKG + "BillingWorker#"
_REGISTRY_IMPL = _PKG + "RegistryImpl#"
# Capability 9.19 (spec 2026-10-21 merged values): a wrapper that reassigns its parameter on
# one branch before the consuming call, and a class whose merges have no root.
_WRAPPER = _PKG + "Wrapper#"
_FORKED = _PKG + "Forked#"
_SUBSTRING = ("java/lang/String#", "substring", "(I)Ljava/lang/String;")
_PICKS_CLASS = "(Z)Ljava/lang/Class;"


def _symbol(owner: str, name: str, jvm: str) -> str:
    """A method's symbol as a real scan writes it: module coordinates and all."""
    return _MODULE + method_descriptor(owner, name, jvm)


def _document() -> Document:
    return Document(
        document_id="doc_values",
        relative_path="com/acme/orders/values/Registrar.java",
        module_id="com.acme:orders-service",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:v",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )


def _type(owner: str) -> SymbolFact:
    return SymbolFact(
        document_id="doc_values", symbol=_MODULE + owner, construct_kind=ConstructKind.CLASS
    )


def _declared(owner: str, name: str, jvm: str) -> SymbolFact:
    """A method as a real scan declares it: one parameter per descriptor slot, each with the
    erased type the descriptor names — the type a parameter value has to the walk."""
    return SymbolFact(
        document_id="doc_values",
        symbol=_symbol(owner, name, jvm),
        construct_kind=ConstructKind.METHOD,
        enclosing=_MODULE + owner,
        signature=Signature(
            parameters=declared_parameters(jvm),
            returns=TypeRef(symbol="java/lang/String#"),
        ),
    )


def _returns(owner: str, name: str, jvm: str, ordinal: int, value: CallArgument) -> Fact:
    return MethodReturnFact(
        document_id="doc_values",
        method=_symbol(owner, name, jvm),
        ordinal=ordinal,
        value=value,
    )


def _void(owner: str, name: str, jvm: str) -> Fact:
    """The `method_return` fact a method that hands nothing back still carries — one per
    return instruction, D00 §5 — and the reason it matters here: `dispatch` reads this
    table to answer "did we read a body", so a callee without one is indistinguishable
    from a third-party call and binds no parameter at all."""
    return MethodReturnFact(
        document_id="doc_values", method=_symbol(owner, name, jvm), ordinal=0, value=None
    )


def _site(
    caller: str,
    ordinal: int,
    target: tuple[str, str, str],
    *,
    kind: str = "static",
    arguments: list[CallArgument] | None = None,
    result: int | None = None,
    receiver: int | None = None,
    receiver_parameter: int | None = None,
    receiver_field: str | None = None,
) -> Fact:
    owner, name, jvm = target
    return CallSiteFact(
        document_id="doc_values",
        caller=caller,
        target=CallTarget(owner=owner, name=name, descriptor=jvm),
        invoke_kind=kind,
        ordinal=ordinal,
        result=result,
        receiver=receiver,
        receiver_parameter=receiver_parameter,
        receiver_field=receiver_field,
        arguments=arguments or [],
    )


# The identity producer's two overloads, which only a descriptor or an arity separates.
_OF_TWO = "(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/Object;"
_OF_ONE = "(Ljava/lang/String;)Ljava/lang/Object;"
# The VARARGS overload of the same producer, and the empty one. `all_strings` is the only
# rule that reads either: a varargs call carries ONE `array` argument (capability 9.15,
# never N unpacked ones), and a no-argument call is the `absent` that D00 §5 distinguishes
# from an unreadable list.
_OF_VARARGS = "([Ljava/lang/String;)Ljava/lang/Object;"
_OF_NONE = "()Ljava/lang/Object;"
# Its CONSTRUCTORS, which only a descriptor separates — `ContainerProperties(String...)`
# beside `ContainerProperties(Pattern)` is the shipped pair arity cannot tell apart.
_CTOR_ONE = "(Ljava/lang/String;)V"
_CTOR_ARRAY = "([Ljava/lang/String;)V"
_TOUCH = "()V"

_PAIR_TARGET = (_REGISTRY, "pair", _PAIR)
_ONE_TARGET = (_REGISTRY, "one", _ONE)
_MANY_TARGET = (_REGISTRY, "many", _MANY)


def _accessed(name: str, jvm: str, call: str = "contents") -> list[Fact]:
    """`Mutator#<name>`: a produced value, a call `call` on it described by `jvm` whose
    result is written to, then the value used. The call's arguments follow its descriptor."""
    caller = _symbol(_MUTATOR, name, "()V")
    given = [CallArgument(kind="string", value="k")] if not jvm.startswith("()") else []
    return [
        _declared(_MUTATOR, name, "()V"),
        _site(caller, 0, (_NAMES, "one", _MAKES_BUFFER), result=7),
        _site(
            caller,
            1,
            (_BUFFER, call, jvm),
            kind="virtual",
            receiver=7,
            arguments=given,
            result=8,
        ),
        _site(
            caller,
            2,
            (_PKG + "Contents#", "put", _TAKES_STRING),
            kind="virtual",
            receiver=8,
            arguments=[CallArgument(kind="string", value="x")],
        ),
        _site(
            caller,
            3,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=7)],
        ),
    ]


# `Buffer#append(String)`, and an overload of it, each handing back a `Buffer`.
_APPENDS = "(Ljava/lang/String;)L" + _BUFFER[:-1] + ";"
_APPENDS_INT = "(I)L" + _BUFFER[:-1] + ";"


def _configured(name: str, second: str, second_jvm: str = _APPENDS) -> list[Fact]:
    """`Mutator#<name>`: `b = Names.one(); b.append("x").<second>("y"); use(b);
    b.append("z")` — each `Buffer` call hands back a `Buffer`; the second is the overload
    `second_jvm` describes."""
    caller = _symbol(_MUTATOR, name, "()V")

    def call(ordinal: int, method: str, receiver: int, text: str, jvm: str = _APPENDS) -> Fact:
        return _site(
            caller,
            ordinal,
            (_BUFFER, method, jvm),
            kind="virtual",
            receiver=receiver,
            arguments=[CallArgument(kind="string", value=text)],
            result=ordinal + 10,
        )

    return [
        _declared(_MUTATOR, name, "()V"),
        _site(caller, 0, (_NAMES, "one", _MAKES_BUFFER), result=7),
        call(1, "append", 7, "x"),
        call(2, second, 11, "y", second_jvm),
        _site(
            caller,
            3,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=7)],
        ),
        call(4, "append", 7, "z"),
    ]


def _facts() -> list[Fact]:
    """One fact set, one arm per rule the walk implements.

    Every method that is WALKED INTO is declared, because `call_edges` and
    `return_flows` only name a body this workspace read — which is the same
    boundary the walk reports as `external`, and two of the arms below rely on
    a producer that was deliberately left undeclared.
    """
    register = _symbol(_REGISTRAR, "register", _PAIR)
    facts: list[Fact] = [
        _type(owner)
        for owner in (
            _REGISTRAR,
            _CALLER,
            _NAMES,
            _PUBLISHER,
            _ARRAYS,
            _MUTATOR,
            _BINDER,
            _WRITTEN,
            _RENDERED,
            _UNREADABLE,
            _HELD,
            _PROBE_KT,
            _PROPERTY,
            _SPILL,
            _CLIENTS,
            _POOLED,
            _CLOSING,
            _ENTRY,
            _OUTSIDE,
            _IDENTIFIED,
            _UNREAD,
            _LOOP,
            _ASSEMBLER,
            _PRESERVED,
            _AUTHORITY_CHAIN,
            _JOINER,
            _HALF_JOINER,
            _CONFIG_JOINER,
            _TWO_HOLES,
            _RECEIVING,
            _FACTORY,
            _DEEP,
            _DIAMOND,
        )
    ]
    facts += [
        # M-1: one helper, two call sites, two values per call.
        _declared(_REGISTRAR, "register", _PAIR),
        _void(_REGISTRAR, "register", _PAIR),
        _declared(_CALLER, "run", "()V"),
        _site(
            register,
            0,
            _PAIR_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(kind="parameter", value=0),
                CallArgument(kind="parameter", value=1),
            ],
        ),
        _site(
            _symbol(_CALLER, "run", "()V"),
            0,
            (_REGISTRAR, "register", _PAIR),
            arguments=[
                CallArgument(kind="string", value="orders"),
                CallArgument(kind="class", symbol=_ORDER_WORKER),
            ],
        ),
        _site(
            _symbol(_CALLER, "run", "()V"),
            1,
            (_REGISTRAR, "register", _PAIR),
            arguments=[
                CallArgument(kind="string", value="billing"),
                CallArgument(kind="class", symbol=_BILLING_WORKER),
            ],
        ),
        # Several returns in one callee.
        _declared(_NAMES, "pick", _MAKES_STRING),
        _returns(_NAMES, "pick", _MAKES_STRING, 0, CallArgument(kind="string", value="orders")),
        _returns(
            _NAMES, "pick", _MAKES_STRING, 1, CallArgument(kind="string", value="orders-fast")
        ),
        _declared(_NAMES, "one", _MAKES_STRING),
        _returns(_NAMES, "one", _MAKES_STRING, 0, CallArgument(kind="string", value="solo")),
        _declared(_PUBLISHER, "publish", "()V"),
        _site(_symbol(_PUBLISHER, "publish", "()V"), 0, (_NAMES, "pick", _MAKES_STRING), result=5),
        _site(
            _symbol(_PUBLISHER, "publish", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=5)],
        ),
        # The array rule (§1c), both ways round.
        _declared(_ARRAYS, "listed", "()V"),
        _site(
            _symbol(_ARRAYS, "listed", "()V"),
            0,
            _MANY_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="array",
                    elements=[
                        CallArgument(kind="string", value="alpha"),
                        CallArgument(kind="string", value="beta"),
                    ],
                )
            ],
        ),
        _declared(_ARRAYS, "partly", "()V"),
        _site(
            _symbol(_ARRAYS, "partly", "()V"),
            0,
            _MANY_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="array",
                    elements=[
                        CallArgument(kind="string", value="alpha"),
                        CallArgument(kind="unresolved"),
                    ],
                )
            ],
        ),
        # A value handed to a method that might mutate it, and the same shape
        # with nothing in between.
        _declared(_MUTATOR, "escaped", "()V"),
        _site(_symbol(_MUTATOR, "escaped", "()V"), 0, (_NAMES, "one", _MAKES_BUFFER), result=7),
        _site(
            _symbol(_MUTATOR, "escaped", "()V"),
            1,
            (_BUFFER, "append", _TAKES_STRING),
            kind="virtual",
            receiver=7,
            arguments=[CallArgument(kind="string", value="x")],
        ),
        _site(
            _symbol(_MUTATOR, "escaped", "()V"),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=7)],
        ),
        # A call ON the value that takes nothing and hands back ANOTHER object, which is
        # then written to (`detail.getJobDataMap().put(k, v)`, `list.listIterator().set(x)`),
        # and its near-misses: the receiver's own type, a supertype of it, an argument, a
        # primitive and an array.
        *_accessed("accessed", "()L" + _PKG + "Contents;"),
        *_accessed("viewed", "()Ljava/util/ListIterator;", call="listIterator"),
        *_accessed("fluent", "()L" + _BUFFER[:-1] + ";"),
        *_accessed("widened", "()L" + _BASE[:-1] + ";"),
        *_accessed("given", "(Ljava/lang/String;)L" + _PKG + "Contents;"),
        *_accessed("counted", "()I"),
        *_accessed("listed", "()[Ljava/lang/String;"),
        _declared(_MUTATOR, "kept", "()V"),
        _site(_symbol(_MUTATOR, "kept", "()V"), 0, (_NAMES, "one", _MAKES_STRING), result=7),
        _site(
            _symbol(_MUTATOR, "kept", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=7)],
        ),
        # A value configured over several statements by calls that return it (ruling 4):
        # `b = one(); b.append("x").append("y"); use(b); b.append("z")`, and the same with
        # one call on the returned value that is not declared to return it.
        *_configured("configured", "append"),
        *_configured("reconfigured", "reset"),
        *_configured("overloaded", "append", _APPENDS_INT),
        # A binding whose WRITER is reported: the field is assigned from the
        # constructor's parameter 0, and two callers construct it with different
        # literals. The sixth edge crosses to both (spec 2026-10-18 §4 case 1 —
        # a closed set, so both ARE the answer).
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(_WRITTEN, "<init>", _TAKES_STRING),
            # A CONSTRUCTOR, not a method: `dispatch` resolves a `<init>` target against the
            # construct kind, so a constructor declared as a method is a body `call_edges`
            # cannot reach and `bound_to_parameter` never crosses into.
            construct_kind=ConstructKind.CONSTRUCTOR,
            enclosing=_MODULE + _WRITTEN,
            signature=Signature(
                parameters=[Parameter(name="value", type=TypeRef(symbol="java/lang/String#"))],
                returns=TypeRef(symbol="void#"),
            ),
            visibility="public",
        ),
        FieldWriteFact(
            document_id="doc_values",
            field=_WRITTEN + "held.",
            from_parameter=0,
            written_by=_symbol(_WRITTEN, "<init>", _TAKES_STRING),
        ),
        _declared(_WRITTEN, "send", "()V"),
        _site(
            _symbol(_WRITTEN, "send", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_WRITTEN + "held.")],
        ),
        # A binding read.
        _declared(_BINDER, "read", "()V"),
        _site(
            _symbol(_BINDER, "read", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_BINDER + "name.")],
        ),
        # A parameter nothing in this module binds.
        _declared(_ENTRY, "handle", _TAKES_STRING),
        _site(
            _symbol(_ENTRY, "handle", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        # A value from a body this workspace never read.
        _declared(_OUTSIDE, "use", "()V"),
        _site(
            _symbol(_OUTSIDE, "use", "()V"),
            0,
            (_PKG + "Third#", "make", _MAKES_STRING),
            kind="virtual",
            result=9,
        ),
        _site(
            _symbol(_OUTSIDE, "use", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=9)],
        ),
        # The identity arm (spec §2, §0b): a producer this workspace never read, whose
        # own argument is what the value it handed back IS. Four methods, because the
        # entry that answers and the entries that must NOT are different facts.
        _declared(_IDENTIFIED, "use", "()V"),
        _site(
            _symbol(_IDENTIFIED, "use", "()V"),
            0,
            (_NAME, "of", _OF_TWO),
            arguments=[
                CallArgument(kind="string", value="a-project"),
                CallArgument(kind="string", value="raw-notify"),
            ],
            result=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "use", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=1)],
        ),
        # The same producer under a ONE-argument overload, which `arity` is the only
        # thing that tells from the two-argument one once owner and name agree.
        _declared(_IDENTIFIED, "overload", "()V"),
        _site(
            _symbol(_IDENTIFIED, "overload", "()V"),
            0,
            (_NAME, "of", _OF_ONE),
            arguments=[CallArgument(kind="string", value="sole")],
            result=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "overload", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=1)],
        ),
        # The SAME producer spelled as a varargs call, which is the other half of how a
        # topic list reaches the walk: `Subscriptions.topics("a", "b")` and
        # `Arrays.asList("a", "b")` compile to ONE array argument, where `List.of("a", "b")`
        # binds a fixed-arity overload and arrives as two. `all_strings` must answer both
        # alike, and it does it by resolving the one array SLOT and letting `_elements`
        # expand it — so this site is what proves no second expander was written.
        _declared(_IDENTIFIED, "varargs", "()V"),
        _site(
            _symbol(_IDENTIFIED, "varargs", "()V"),
            0,
            (_NAME, "of", _OF_VARARGS),
            arguments=[
                CallArgument(
                    kind="array",
                    elements=[
                        CallArgument(kind="string", value="first-topic"),
                        CallArgument(kind="string", value="second-topic"),
                    ],
                )
            ],
            result=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "varargs", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=1)],
        ),
        # The same producer HALF read, which is the one case where this walk and the
        # engines' shipped reader are known to disagree. No corpus in the estate has one —
        # measured, 0 of 27 — but `test_call_engines.py` pins the engine's answer, so the
        # walk's belongs beside it in writing rather than in a reviewer's head.
        _declared(_IDENTIFIED, "partial", "()V"),
        _site(
            _symbol(_IDENTIFIED, "partial", "()V"),
            0,
            (_NAME, "of", _OF_TWO),
            arguments=[
                CallArgument(kind="string", value="readable-topic"),
                CallArgument(kind="unresolved"),
            ],
            result=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "partial", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=1)],
        ),
        # The same producer called with NOTHING, which D00 §5 says is a fact rather than an
        # ambiguity — "called with no values" is a different statement from "the list could
        # not be read", and answering it `absent` is what keeps the two apart.
        _declared(_IDENTIFIED, "empty", "()V"),
        _site(
            _symbol(_IDENTIFIED, "empty", "()V"),
            0,
            (_NAME, "of", _OF_NONE),
            arguments=[],
            result=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "empty", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=1)],
        ),
        # An identified producer whose OWN identified argument came from another one:
        # two hops, which is one more than any hop declaration could ever express.
        _declared(_IDENTIFIED, "nested", "()V"),
        _site(
            _symbol(_IDENTIFIED, "nested", "()V"),
            0,
            (_NAME, "text", _OF_ONE),
            arguments=[CallArgument(kind="string", value="deep-notify")],
            result=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "nested", "()V"),
            1,
            (_NAME, "of", _OF_TWO),
            arguments=[
                CallArgument(kind="string", value="a-project"),
                CallArgument(kind="unresolved", source=1),
            ],
            result=2,
        ),
        _site(
            _symbol(_IDENTIFIED, "nested", "()V"),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=2)],
        ),
        # A value BUILT here, by a producer the identity table names. Four methods, because
        # what the arm must reach, what it must refuse, and what it must not mistake for a
        # construction are different facts.
        _declared(_IDENTIFIED, "built", "()V"),
        _site(
            _symbol(_IDENTIFIED, "built", "()V"),
            0,
            (_NAME, "<init>", _CTOR_ONE),
            kind="special",
            arguments=[CallArgument(kind="string", value="built-notify")],
            receiver=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "built", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="instance", source=1, symbol=_NAME)],
        ),
        # The same, under the constructor a `descriptor` turns away.
        _declared(_IDENTIFIED, "built_other", "()V"),
        _site(
            _symbol(_IDENTIFIED, "built_other", "()V"),
            0,
            (_NAME, "<init>", _CTOR_ARRAY),
            kind="special",
            arguments=[CallArgument(kind="string", value="other-notify")],
            receiver=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "built_other", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="instance", source=1, symbol=_NAME)],
        ),
        # Built, then written to before it is used.
        _declared(_IDENTIFIED, "mutated", "()V"),
        _site(
            _symbol(_IDENTIFIED, "mutated", "()V"),
            0,
            (_NAME, "<init>", _CTOR_ONE),
            kind="special",
            arguments=[CallArgument(kind="string", value="mutated-notify")],
            receiver=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "mutated", "()V"),
            1,
            (_NAME, "touch", _TOUCH),
            kind="virtual",
            receiver=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "mutated", "()V"),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="instance", source=1, symbol=_NAME)],
        ),
        # A value this method did NOT build — held elsewhere, and merely CALLED here. The
        # `RawJmsBridge` shape: `session.createProducer(session.createQueue("raw-audit"))`.
        _declared(_IDENTIFIED, "borrowed", "()V"),
        _site(
            _symbol(_IDENTIFIED, "borrowed", "()V"),
            0,
            (_NAME, "of", _OF_ONE),
            kind="virtual",
            arguments=[CallArgument(kind="string", value="not-what-the-holder-is")],
            result=2,
            receiver=1,
        ),
        _site(
            _symbol(_IDENTIFIED, "borrowed", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=1)],
        ),
        # **The seventh edge: a lambda's CAPTURE** (`OI-150`). `install` captures a literal
        # into the synthetic `body`, and `body`'s parameter 0 IS that capture. The two facts
        # that say so are the capture site — whose arguments are the captured values, in
        # order — and the `lambda` entry naming the body it created, which carries the value
        # the capture site produced.
        _declared(_CLOSING, "install", "()V"),
        _site(
            _symbol(_CLOSING, "install", "()V"),
            0,
            ("java/lang/invoke/LambdaMetafactory#", "test", _MAKES_OBJECT),
            arguments=[CallArgument(kind="string", value="closed-over")],
            result=5,
        ),
        _site(
            _symbol(_CLOSING, "install", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="lambda",
                    # The entry names the body as the extractor does: BARE, which is the
                    # descriptor half of its real symbol and not a name invented here.
                    symbol=method_descriptor(_CLOSING, "body", _TAKES_STRING),
                    captures=1,
                    source=5,
                )
            ],
        ),
        # The body reads its capture and hands it on. Nothing calls `body`: the framework
        # invokes it, which is exactly why the capture is the only edge that reaches it.
        _declared(_CLOSING, "body", _TAKES_STRING),
        _void(_CLOSING, "body", _TAKES_STRING),
        _site(
            _symbol(_CLOSING, "body", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        # The capture's three shapes javac emits (`OI-266`). An INSTANCE lambda — one that
        # reads `this` — is created by a capture site whose FIRST argument is `this`, which
        # becomes the body's receiver and not its parameter 0 (D00, the `lambda` row:
        # `captures` is the site's argument count minus one for an instance body). Here
        # `installOnThis` closes over two literals beside `this`.
        _declared(_CLOSING, "installOnThis", "()V"),
        _site(
            _symbol(_CLOSING, "installOnThis", "()V"),
            0,
            ("java/lang/invoke/LambdaMetafactory#", "test", _MAKES_OBJECT),
            arguments=[
                CallArgument(kind="unresolved"),
                CallArgument(kind="string", value="first"),
                CallArgument(kind="string", value="second"),
            ],
            result=6,
        ),
        _site(
            _symbol(_CLOSING, "installOnThis", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="lambda",
                    symbol=method_descriptor(_CLOSING, "bodyOnThis", _TAKES_TWO_STRINGS),
                    captures=2,
                    source=6,
                )
            ],
        ),
        _declared(_CLOSING, "bodyOnThis", _TAKES_TWO_STRINGS),
        _void(_CLOSING, "bodyOnThis", _TAKES_TWO_STRINGS),
        _site(
            _symbol(_CLOSING, "bodyOnThis", _TAKES_TWO_STRINGS),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_CLOSING, "bodyOnThis", _TAKES_TWO_STRINGS),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=1)],
        ),
        # A STATIC lambda closing over two values: the capture site's arguments are exactly
        # the captures, so body parameter i is argument i.
        _declared(_CLOSING, "installStatic", "()V"),
        _site(
            _symbol(_CLOSING, "installStatic", "()V"),
            0,
            ("java/lang/invoke/LambdaMetafactory#", "test", _MAKES_OBJECT),
            arguments=[
                CallArgument(kind="string", value="one"),
                CallArgument(kind="string", value="two"),
            ],
            result=4,
        ),
        _site(
            _symbol(_CLOSING, "installStatic", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="lambda",
                    symbol=method_descriptor(_CLOSING, "bodyStatic", _TAKES_TWO_STRINGS),
                    captures=2,
                    source=4,
                )
            ],
        ),
        _declared(_CLOSING, "bodyStatic", _TAKES_TWO_STRINGS),
        _void(_CLOSING, "bodyStatic", _TAKES_TWO_STRINGS),
        _site(
            _symbol(_CLOSING, "bodyStatic", _TAKES_TWO_STRINGS),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_CLOSING, "bodyStatic", _TAKES_TWO_STRINGS),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=1)],
        ),
        # A method reference BOUND to a receiver — `named::target`: the capture site's one
        # argument is the receiver, `captures` is 0, and `target`'s parameter 0 is the
        # interface's own argument, handed in by whoever invokes the function.
        _declared(_CLOSING, "bindReference", "()V"),
        _site(
            _symbol(_CLOSING, "bindReference", "()V"),
            0,
            ("java/lang/invoke/LambdaMetafactory#", "accept", _MAKES_OBJECT),
            arguments=[CallArgument(kind="string", value="the-receiver")],
            result=3,
        ),
        _site(
            _symbol(_CLOSING, "bindReference", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="lambda",
                    symbol=method_descriptor(_CLOSING, "target", _TAKES_STRING),
                    captures=0,
                    source=3,
                )
            ],
        ),
        _declared(_CLOSING, "target", _TAKES_STRING),
        _void(_CLOSING, "target", _TAKES_STRING),
        _site(
            _symbol(_CLOSING, "target", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        # A value rendered into a concat: `Name#of("raw-notify")` produces something an
        # identity entry can name, `String.valueOf` renders it, and the text is joined.
        _declared(_RENDERED, "publish", "()V"),
        _site(
            _symbol(_RENDERED, "publish", "()V"),
            0,
            (_NAME, "of", _OF_ONE),
            arguments=[CallArgument(kind="string", value="raw-notify")],
            result=5,
        ),
        _site(
            _symbol(_RENDERED, "publish", "()V"),
            1,
            ("java/lang/String#", "valueOf", "(Ljava/lang/Object;)Ljava/lang/String;"),
            arguments=[CallArgument(kind="unresolved", source=5)],
            result=9,
        ),
        _site(
            _symbol(_RENDERED, "publish", "()V"),
            2,
            ("java/lang/invoke/StringConcatFactory#", "makeConcatWithConstants", _MAKES_OBJECT),
            arguments=[CallArgument(kind="unresolved", source=9)],
            result=12,
        ),
        _site(
            _symbol(_RENDERED, "publish", "()V"),
            3,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", source=12, value="{}/orders")],
        ),
        # A binding written from a CONSTANT the walk has no literal kind for.
        _declared(_UNREADABLE, "read", "()V"),
        _site(
            _symbol(_UNREADABLE, "read", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_UNREADABLE + "held.")],
        ),
        FieldWriteFact(
            document_id="doc_values",
            field=_UNREADABLE + "held.",
            value=CallArgument(kind="class", symbol="com/acme/orders/values/Order#"),
            written_by=_symbol(_UNREADABLE, "<init>", "()V"),
        ),
        # Lists held in a binding, each read whole as one call argument.
        *(
            _site(
                _symbol(_HELD, name, "()V"),
                0,
                _MANY_TARGET,
                kind="virtual",
                arguments=[CallArgument(kind="field", symbol=_HELD + name + ".")],
            )
            for name in ("listed", "aliased", "summed", "partly")
        ),
        *(_declared(_HELD, name, "()V") for name in ("listed", "aliased", "summed", "partly")),
        *(
            FieldWriteFact(
                document_id="doc_values",
                field=_HELD + name + ".",
                value=CallArgument(kind="array", elements=elements),
                written_by=_symbol(_HELD, "<clinit>", "()V"),
            )
            for name, elements in (
                (
                    "listed",
                    [
                        CallArgument(kind="string", value="a"),
                        CallArgument(kind="string", value="b"),
                    ],
                ),
                ("summed", [CallArgument(kind="string", value="a")]),
                (
                    "summed",
                    [
                        CallArgument(kind="field", symbol=_HELD + "summed.", keyword="*"),
                        CallArgument(kind="string", value="b"),
                    ],
                ),
                (
                    "partly",
                    [CallArgument(kind="string", value="a"), CallArgument(kind="unresolved")],
                ),
            )
        ),
        FieldWriteFact(
            document_id="doc_values",
            field=_HELD + "aliased.",
            value=CallArgument(kind="field", symbol=_HELD + "listed."),
            written_by=_symbol(_HELD, "<clinit>", "()V"),
        ),
        # A STATIC field written from a call's result in the static initialiser: `<clinit>`
        # stores `HttpClient(...)`'s result (value id 11) with `putstatic`, and a function
        # elsewhere in the file reads the field as a call argument.
        _declared(_PROBE_KT, "<clinit>", "()V"),
        _site(_symbol(_PROBE_KT, "<clinit>", "()V"), 0, _HTTP_CLIENT, result=11),
        FieldWriteFact(
            document_id="doc_values",
            field=_PROBE_KT + "client.",
            value=CallArgument(kind="unresolved", source=11),
            written_by=_symbol(_PROBE_KT, "<clinit>", "()V"),
        ),
        # `client.config { … }` right after it, on the field read back with `getstatic`
        # (value id 9, the read's own index): `receiver_field` names the field.
        _site(
            _symbol(_PROBE_KT, "<clinit>", "()V"),
            1,
            _CONFIG,
            kind="virtual",
            receiver=9,
            receiver_field=_PROBE_KT + "client.",
            result=12,
        ),
        # The same call where the facts name only the read's id — what every scan wrote
        # before `receiver_field`.
        _declared(_PROBE_KT, "unnamed", "()V"),
        _site(
            _symbol(_PROBE_KT, "unnamed", "()V"),
            0,
            _CONFIG,
            kind="virtual",
            receiver=9,
            result=12,
        ),
        _declared(_PROBE_KT, "clientGet", "()V"),
        _site(
            _symbol(_PROBE_KT, "clientGet", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_PROBE_KT + "client.")],
        ),
        # A PROPERTY written from an in-module call's result in the constructor: value id 5 in
        # `<init>` is `Names#one()`, which returns `solo`. The READER holds a value id 5 of its
        # own — `Names#pick()`, which returns `orders` and `orders-fast` — so a walk that
        # resolved the write's `source` in the reader's frame instead of the writer's would
        # answer those.
        _declared(_PROPERTY, "<init>", "()V"),
        _site(_symbol(_PROPERTY, "<init>", "()V"), 0, (_NAMES, "one", _MAKES_STRING), result=5),
        FieldWriteFact(
            document_id="doc_values",
            field=_PROPERTY + "made.",
            value=CallArgument(kind="unresolved", source=5),
            written_by=_symbol(_PROPERTY, "<init>", "()V"),
        ),
        _declared(_PROPERTY, "send", "()V"),
        _site(_symbol(_PROPERTY, "send", "()V"), 0, (_NAMES, "pick", _MAKES_STRING), result=5),
        _site(
            _symbol(_PROPERTY, "send", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_PROPERTY + "made.")],
        ),
        # The spill slot: the only REPORTED write is the null-out helper's result (value id 9
        # in `invokeSuspend`); `create` is where the real value comes from — `Names#one()`,
        # which returns `solo` — and it stores it with `other.L$0 = …`, so no fact says so.
        _declared(_SPILL, "invokeSuspend", _MAKES_OBJECT),
        _site(_symbol(_SPILL, "invokeSuspend", _MAKES_OBJECT), 0, _NULL_OUT, result=9),
        FieldWriteFact(
            document_id="doc_values",
            field=_SPILL + "L$0.",
            value=CallArgument(kind="unresolved", source=9),
            written_by=_symbol(_SPILL, "invokeSuspend", _MAKES_OBJECT),
        ),
        _site(
            _symbol(_SPILL, "invokeSuspend", _MAKES_OBJECT),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_SPILL + "L$0.")],
        ),
        _declared(_SPILL, "create", _MAKES_OBJECT),
        _site(
            _symbol(_SPILL, "create", _MAKES_OBJECT), 0, (_NAMES, "one", _MAKES_STRING), result=4
        ),
        # The PRODUCER reader's shapes (Task 9). `Clients#local` builds a client with the
        # unscanned factory (value id 1) and uses it in the same method; `Clients#caller` builds
        # one (value id 2) and hands it to `Clients#use`, which uses its parameter 0.
        _declared(_CLIENTS, "local", "()V"),
        _site(_symbol(_CLIENTS, "local", "()V"), 0, _HTTP_CLIENT, result=1),
        _site(
            _symbol(_CLIENTS, "local", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=1)],
        ),
        _declared(_CLIENTS, "use", _TAKES_CLIENT),
        _void(_CLIENTS, "use", _TAKES_CLIENT),
        _site(
            _symbol(_CLIENTS, "use", _TAKES_CLIENT),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _declared(_CLIENTS, "caller", "()V"),
        _site(_symbol(_CLIENTS, "caller", "()V"), 0, _HTTP_CLIENT, result=2),
        _site(
            _symbol(_CLIENTS, "caller", "()V"),
            1,
            (_CLIENTS, "use", _TAKES_CLIENT),
            arguments=[CallArgument(kind="unresolved", source=2)],
        ),
        # A binding with TWO writers, each storing its own factory call's result: the
        # constructor (value id 3) and a public `reset` (value id 4).
        _declared(_POOLED, "<init>", "()V"),
        _site(_symbol(_POOLED, "<init>", "()V"), 0, _HTTP_CLIENT, result=3),
        FieldWriteFact(
            document_id="doc_values",
            field=_POOLED + "client.",
            value=CallArgument(kind="unresolved", source=3),
            written_by=_symbol(_POOLED, "<init>", "()V"),
        ),
        _declared(_POOLED, "reset", "()V"),
        _site(_symbol(_POOLED, "reset", "()V"), 0, _HTTP_CLIENT, result=4),
        FieldWriteFact(
            document_id="doc_values",
            field=_POOLED + "client.",
            value=CallArgument(kind="unresolved", source=4),
            written_by=_symbol(_POOLED, "reset", "()V"),
        ),
        _declared(_POOLED, "send", "()V"),
        _site(
            _symbol(_POOLED, "send", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_POOLED + "client.")],
        ),
        # Values the grammar names nothing for.
        _declared(_UNREAD, "use", "()V"),
        _site(
            _symbol(_UNREAD, "use", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved")],
        ),
        _site(
            _symbol(_UNREAD, "use", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(kind="lambda", symbol=_UNREAD + "body(sig_0).", captures=0, source=3)
            ],
        ),
        _site(
            _symbol(_UNREAD, "use", "()V"),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="null")],
        ),
        # An array the extractor could NOT read end to end: no element list at all, which
        # is the other half of D00 §5's sentence and stays a reason.
        _declared(_ARRAYS, "unread", "()V"),
        _site(
            _symbol(_ARRAYS, "unread", "()V"),
            0,
            _MANY_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="array")],
        ),
        # A value produced by a site whose body WAS read and whose returns answer for
        # nothing: a dispatch the bootstrap names, which `return_flows` refuses outright.
        _declared(_UNREAD, "body", _MAKES_STRING),
        _returns(_UNREAD, "body", _MAKES_STRING, 0, CallArgument(kind="string", value="made")),
        _declared(_UNREAD, "made", "()V"),
        CallSiteFact(
            document_id="doc_values",
            caller=_symbol(_UNREAD, "made", "()V"),
            target=CallTarget(
                owner="java/util/function/Supplier#",
                name="get",
                descriptor="()Ljava/lang/Object;",
            ),
            invoke_kind="dynamic",
            ordinal=0,
            result=61,
            implementation=method_descriptor(_UNREAD, "body", _MAKES_STRING),
        ),
        _site(
            _symbol(_UNREAD, "made", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=61)],
        ),
        # A value MUTATED inside the callee before the `return`, and its twin that is not.
        _declared(_NAMES, "built", _MAKES_STRING),
        _site(
            _symbol(_NAMES, "built", _MAKES_STRING), 0, (_NAMES, "one", _MAKES_BUFFER), result=21
        ),
        _site(
            _symbol(_NAMES, "built", _MAKES_STRING),
            1,
            (_BUFFER, "append", _TAKES_STRING),
            kind="virtual",
            receiver=21,
            arguments=[CallArgument(kind="string", value="x")],
        ),
        _returns(_NAMES, "built", _MAKES_STRING, 0, CallArgument(kind="unresolved", source=21)),
        _declared(_NAMES, "passed", _MAKES_STRING),
        _site(
            _symbol(_NAMES, "passed", _MAKES_STRING), 0, (_NAMES, "one", _MAKES_STRING), result=41
        ),
        _returns(_NAMES, "passed", _MAKES_STRING, 0, CallArgument(kind="unresolved", source=41)),
        _declared(_MUTATOR, "reads", "()V"),
        _site(_symbol(_MUTATOR, "reads", "()V"), 0, (_NAMES, "built", _MAKES_STRING), result=31),
        _site(
            _symbol(_MUTATOR, "reads", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=31)],
        ),
        _declared(_MUTATOR, "quiet", "()V"),
        _site(_symbol(_MUTATOR, "quiet", "()V"), 0, (_NAMES, "passed", _MAKES_STRING), result=51),
        _site(
            _symbol(_MUTATOR, "quiet", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=51)],
        ),
        # A zero-length varargs call: the empty element list is the FACT (D00 §5).
        _declared(_ARRAYS, "none", "()V"),
        _site(
            _symbol(_ARRAYS, "none", "()V"),
            0,
            _MANY_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="array", elements=[])],
        ),
        # Two methods that hand each other the same parameter.
        _declared(_LOOP, "ping", _TAKES_STRING),
        _void(_LOOP, "ping", _TAKES_STRING),
        _declared(_LOOP, "pong", _TAKES_STRING),
        _void(_LOOP, "pong", _TAKES_STRING),
        _site(
            _symbol(_LOOP, "ping", _TAKES_STRING),
            0,
            (_LOOP, "pong", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_LOOP, "ping", _TAKES_STRING),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_LOOP, "pong", _TAKES_STRING),
            0,
            (_LOOP, "ping", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        # An address the code assembles.
        _declared(_ASSEMBLER, "call", "()V"),
        _site(
            _symbol(_ASSEMBLER, "call", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="/orders/{}", source=4)],
        ),
        # A producer whose identity is an AUTHORITY, joined to a path — the shape ruling 2
        # needs (`OI-142`). The hole is at the start, so the join must say where the
        # authority ends rather than running the two together.
        _declared(_AUTHORITY_CHAIN, "call", "()V"),
        _site(
            _symbol(_AUTHORITY_CHAIN, "call", "()V"),
            0,
            (_NAME, "of", _OF_TWO),
            arguments=[
                CallArgument(kind="string", value="a-project"),
                CallArgument(kind="string", value="one-service"),
            ],
            result=70,
        ),
        # The concat's `source` names the INDY, not the producer — which is the real
        # bytecode shape: javac emits one `invokedynamic` whose own argument is the
        # operand. A fixture pointing the concat straight at the producer made `_joined`
        # read that producer's TWO arguments as two operands against a one-hole template,
        # and the count check refused it. Correct behaviour, wrong fixture.
        _site(
            _symbol(_AUTHORITY_CHAIN, "call", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            result=71,
            arguments=[CallArgument(kind="unresolved", source=70)],
        ),
        _site(
            _symbol(_AUTHORITY_CHAIN, "call", "()V"),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="{}/owners", source=71)],
        ),
        # A producer the table identifies, then a call ON its result that hands back
        # something still standing for the same thing — the `from_receiver` chain
        # (`OI-142`). Two methods: one where the producer's identity is SINGLE-VALUED and
        # one where it ENUMERATES, because the gate between them is the safety argument.
        _declared(_PRESERVED, "single", "()V"),
        _site(
            _symbol(_PRESERVED, "single", "()V"),
            0,
            (_NAME, "of", _OF_TWO),
            arguments=[
                CallArgument(kind="string", value="a-project"),
                CallArgument(kind="string", value="one-service"),
            ],
            result=50,
        ),
        _site(
            _symbol(_PRESERVED, "single", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            receiver=50,
            result=51,
            arguments=[CallArgument(kind="number", value=0)],
        ),
        _site(
            _symbol(_PRESERVED, "single", "()V"),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=51)],
        ),
        _declared(_PRESERVED, "enumerating", "()V"),
        _site(
            _symbol(_PRESERVED, "enumerating", "()V"),
            0,
            (_NAME, "of", _OF_TWO),
            arguments=[
                CallArgument(kind="string", value="topic-a"),
                CallArgument(kind="string", value="topic-b"),
            ],
            result=60,
        ),
        _site(
            _symbol(_PRESERVED, "enumerating", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            receiver=60,
            result=61,
            arguments=[CallArgument(kind="number", value=0)],
        ),
        _site(
            _symbol(_PRESERVED, "enumerating", "()V"),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=61)],
        ),
        # An assembled address whose every operand IS a source literal — the shape
        # ruling 1 (2026-10-17) joins. The producing site is the concat itself, and its
        # own arguments are the operands.
        _declared(_JOINER, "call", "()V"),
        _site(
            _symbol(_JOINER, "call", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            result=40,
            arguments=[CallArgument(kind="string", value="http://host/")],
        ),
        _site(
            _symbol(_JOINER, "call", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="{}orders", source=40)],
        ),
        # Two holes, both literals: the template is filled in ORDER, not by chance.
        _declared(_TWO_HOLES, "call", "()V"),
        _site(
            _symbol(_TWO_HOLES, "call", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            result=41,
            arguments=[
                CallArgument(kind="string", value="alpha"),
                CallArgument(kind="string", value="omega"),
            ],
        ),
        _site(
            _symbol(_TWO_HOLES, "call", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="/{}/middle/{}", source=41)],
        ),
        # One operand a literal, the other a PARAMETER — "anything that changes at
        # runtime" in the ruling's own words, so nothing joins.
        _declared(_HALF_JOINER, "call", _TAKES_STRING),
        _site(
            _symbol(_HALF_JOINER, "call", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            result=42,
            arguments=[
                CallArgument(kind="string", value="http://host/"),
                CallArgument(kind="parameter", value=0),
            ],
        ),
        _site(
            _symbol(_HALF_JOINER, "call", _TAKES_STRING),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="{}orders/{}", source=42)],
        ),
        # A receiver produced by a call, which is a slot like any other.
        _declared(_FACTORY, "make", _MAKES_OBJECT),
        _returns(
            _FACTORY,
            "make",
            _MAKES_OBJECT,
            0,
            CallArgument(kind="instance", symbol=_REGISTRY_IMPL),
        ),
        _declared(_RECEIVING, "use", "()V"),
        _site(_symbol(_RECEIVING, "use", "()V"), 0, (_FACTORY, "make", _MAKES_OBJECT), result=3),
        _site(
            _symbol(_RECEIVING, "use", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            receiver=3,
            arguments=[CallArgument(kind="string", value="x")],
        ),
        # Four methods deep, because there is no cap (§3a).
        _declared(_DEEP, "go", "()V"),
        _declared(_DEEP, "one", _TAKES_STRING),
        _void(_DEEP, "one", _TAKES_STRING),
        _declared(_DEEP, "two", _TAKES_STRING),
        _void(_DEEP, "two", _TAKES_STRING),
        _declared(_DEEP, "three", _TAKES_STRING),
        _void(_DEEP, "three", _TAKES_STRING),
        _site(
            _symbol(_DEEP, "go", "()V"),
            0,
            (_DEEP, "one", _TAKES_STRING),
            arguments=[CallArgument(kind="string", value="deep")],
        ),
        _site(
            _symbol(_DEEP, "one", _TAKES_STRING),
            0,
            (_DEEP, "two", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_DEEP, "two", _TAKES_STRING),
            0,
            (_DEEP, "three", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_DEEP, "three", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        # One position reached through two different wrappers — the shape that makes the
        # memo's KEY observable. `mid` is called by `left` and by `right`, both of which
        # `top` calls, so `top`'s own parameter is resolved twice: once on the path
        # through `left` and once on the path through `right`.
        _declared(_DIAMOND, "start", "()V"),
        _declared(_DIAMOND, "top", _TAKES_STRING),
        _void(_DIAMOND, "top", _TAKES_STRING),
        _declared(_DIAMOND, "left", _TAKES_STRING),
        _void(_DIAMOND, "left", _TAKES_STRING),
        _declared(_DIAMOND, "right", _TAKES_STRING),
        _void(_DIAMOND, "right", _TAKES_STRING),
        _declared(_DIAMOND, "mid", _TAKES_STRING),
        _void(_DIAMOND, "mid", _TAKES_STRING),
        _site(
            _symbol(_DIAMOND, "start", "()V"),
            0,
            (_DIAMOND, "top", _TAKES_STRING),
            arguments=[CallArgument(kind="string", value="alpha")],
        ),
        _site(
            _symbol(_DIAMOND, "top", _TAKES_STRING),
            0,
            (_DIAMOND, "left", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_DIAMOND, "top", _TAKES_STRING),
            1,
            (_DIAMOND, "right", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_DIAMOND, "left", _TAKES_STRING),
            0,
            (_DIAMOND, "mid", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_DIAMOND, "right", _TAKES_STRING),
            0,
            (_DIAMOND, "mid", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_DIAMOND, "mid", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
    ]
    # --- Capability 9.19: a merged value (spec 2026-10-21 merged values) ------------------
    # `Wrapper#send(path)`: `if (path.startsWith("/")) path = path.substring(1); one(path)`.
    # Site 0 is the `substring` call ON the parameter (its result is value 10); site 1 is the
    # consumer, whose argument is the MERGE of the parameter and that result — Apollo's
    # `RetryableRestTemplate#execute`, as the extractor now writes it (CP-41). Two callers
    # hand `send` their literals, one with the slash the wrapper strips and one without.
    # `Forked` holds the two merges that have NO root: two literals, and a parameter beside a
    # call that is not on it.
    facts += [
        _type(_WRAPPER),
        _type(_FORKED),
        _declared(_WRAPPER, "send", _TAKES_STRING),
        _void(_WRAPPER, "send", _TAKES_STRING),
        _site(
            _symbol(_WRAPPER, "send", _TAKES_STRING),
            0,
            _SUBSTRING,
            kind="virtual",
            receiver_parameter=0,
            result=10,
            arguments=[CallArgument(kind="number", value=1)],
        ),
        _site(
            _symbol(_WRAPPER, "send", _TAKES_STRING),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="parameter", value=0),
                        CallArgument(kind="unresolved", source=10),
                    ],
                )
            ],
        ),
        _declared(_WRAPPER, "ledger", "()V"),
        _site(
            _symbol(_WRAPPER, "ledger", "()V"),
            0,
            (_WRAPPER, "send", _TAKES_STRING),
            kind="virtual",
            arguments=[CallArgument(kind="string", value="/a")],
        ),
        _declared(_WRAPPER, "entry", "()V"),
        _site(
            _symbol(_WRAPPER, "entry", "()V"),
            0,
            (_WRAPPER, "send", _TAKES_STRING),
            kind="virtual",
            arguments=[CallArgument(kind="string", value="b")],
        ),
        _declared(_FORKED, "pick", _TAKES_STRING),
        _site(
            _symbol(_FORKED, "pick", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="string", value="/a"),
                        CallArgument(kind="string", value="/b"),
                    ],
                )
            ],
        ),
        _declared(_FORKED, "other", _TAKES_STRING),
        _site(
            _symbol(_FORKED, "other", _TAKES_STRING),
            0,
            (_NAMES, "make", _MAKES_STRING),
            result=20,
        ),
        _site(
            _symbol(_FORKED, "other", _TAKES_STRING),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="parameter", value=0),
                        CallArgument(kind="unresolved", source=20),
                    ],
                )
            ],
        ),
        # Ruling 7 (spec 2026-10-28 quartz §3c): `Class<?> kind(boolean c) { return c ?
        # A.class : B.class; }` read by `use()`, and `String mixed(String s) { one(c ? "x" :
        # s.trim()); }` — a branch whose second candidate is a call, not a literal.
        _declared(_FORKED, "kind", _PICKS_CLASS),
        _returns(
            _FORKED,
            "kind",
            _PICKS_CLASS,
            0,
            CallArgument(
                kind="merge",
                candidates=[
                    CallArgument(kind="class", symbol=_ORDER_WORKER),
                    CallArgument(kind="class", symbol=_BILLING_WORKER),
                ],
            ),
        ),
        _declared(_FORKED, "use", "()V"),
        _site(_symbol(_FORKED, "use", "()V"), 0, (_FORKED, "kind", _PICKS_CLASS), result=40),
        _site(
            _symbol(_FORKED, "use", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=40)],
        ),
        _declared(_FORKED, "mixed", _TAKES_STRING),
        _site(
            _symbol(_FORKED, "mixed", _TAKES_STRING),
            0,
            ("java/lang/String#", "trim", _MAKES_STRING),
            kind="virtual",
            receiver_parameter=0,
            result=50,
        ),
        _site(
            _symbol(_FORKED, "mixed", _TAKES_STRING),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="string", value="x"),
                        CallArgument(kind="unresolved", source=50),
                    ],
                )
            ],
        ),
        # Fix round 1 (M-1): `String p = c ? "/a" : "/b"; one(p + "/x" + p)` — ONE branch
        # read twice — and `pair(c ? "/a" : "/b", d ? Order.class : Billing.class)`, two
        # branches with nothing tying them together.
        _declared(_FORKED, "twice", "()V"),
        _site(
            _symbol(_FORKED, "twice", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            result=60,
            arguments=[
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="string", value="/a"),
                        CallArgument(kind="string", value="/b"),
                    ],
                ),
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="string", value="/a"),
                        CallArgument(kind="string", value="/b"),
                    ],
                ),
            ],
        ),
        _site(
            _symbol(_FORKED, "twice", "()V"),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="{}/x{}", source=60)],
        ),
        _declared(_FORKED, "two", "()V"),
        _site(
            _symbol(_FORKED, "two", "()V"),
            0,
            _PAIR_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="string", value="/a"),
                        CallArgument(kind="string", value="/b"),
                    ],
                ),
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="class", symbol=_ORDER_WORKER),
                        CallArgument(kind="class", symbol=_BILLING_WORKER),
                    ],
                ),
            ],
        ),
        # A branch one of whose candidates is a literal KIND the walk cannot read (a class
        # reference with no symbol), and one whose two candidates are the same value.
        _declared(_FORKED, "unreadable", "()V"),
        _site(
            _symbol(_FORKED, "unreadable", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="string", value="x"),
                        CallArgument(kind="class"),
                    ],
                )
            ],
        ),
    ]
    return facts


@pytest.fixture(scope="module")
def walked(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    """The workspace, with the two derived tables the edge query reads built by
    the passes that own them. Handed back OPEN — every test reads through it."""
    tmp_path = tmp_path_factory.mktemp("values")
    facts = tmp_path / "facts"
    write_fact_file(facts / "values.jsonl", _document(), straight_line(_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


# The canonical compiler-emitted default-argument bridge, from `test_effective_calls.py`'s
# own fixture: an INSTANCE `greet(String, boolean)` plus the static
# `greet$default(Api, String, boolean, int, Object)` the compiler emits beside it. Its own
# workspace, because what it pins is a disagreement between two READINGS of one site, and
# a fixture that also held ordinary sites would let the walk pass on those alone.
_API = _PKG + "Api#"
_GREET = "(Ljava/lang/String;Z)V"
_GREET_BRIDGE = "(Lcom/acme/orders/values/Api;Ljava/lang/String;ZILjava/lang/Object;)V"
_HANDLER = _PKG + "Handler#"
_HANDLE = "(Lcom/acme/orders/values/Api;)V"
# The same bridge shape over a method that HANDS BACK its own parameter, for the forward
# crossing: the walk descends through the bridge site into `label`'s return, and the frame
# it pushes has to be the projected row too.
_LABEL = "(Ljava/lang/String;)Ljava/lang/String;"
_LABEL_BRIDGE = (
    "(Lcom/acme/orders/values/Api;Ljava/lang/String;ILjava/lang/Object;)Ljava/lang/String;"
)
_READ = "()V"


def _bridge_facts(mask: int) -> list[Fact]:
    """`api.greet("y")` as the compiler writes it: the receiver, the arguments the caller
    supplied, the mask saying which were left to their defaults, and the marker."""
    return [
        _type(_API),
        _type(_HANDLER),
        _declared(_API, "greet", _GREET),
        _void(_API, "greet", _GREET),
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(_API, "greet$default", _GREET_BRIDGE),
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _API,
            modifiers={"static": True, "synthetic": True},
            bridge_of="greet",
        ),
        _declared(_HANDLER, "handle", _HANDLE),
        _site(
            _symbol(_HANDLER, "handle", _HANDLE),
            0,
            (_API, "greet$default", _GREET_BRIDGE),
            arguments=[
                # The receiver the caller pushed into slot 0 — a constructed instance, so
                # a walk that reads this slot as parameter 0 answers a TYPE SYMBOL, which
                # is the fabrication the fix-round review measured.
                CallArgument(kind="instance", symbol=_API, source=70),
                CallArgument(kind="string", value="y"),
                CallArgument(kind="boolean", value=False),
                CallArgument(kind="number", value=mask),
                CallArgument(kind="null"),
            ],
        ),
        # `label(String)` hands its own parameter back, called through its own bridge.
        _declared(_API, "label", _LABEL),
        _returns(_API, "label", _LABEL, 0, CallArgument(kind="parameter", value=0)),
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(_API, "label$default", _LABEL_BRIDGE),
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _API,
            modifiers={"static": True, "synthetic": True},
            bridge_of="label",
        ),
        _declared(_HANDLER, "read", _READ),
        _site(
            _symbol(_HANDLER, "read", _READ),
            0,
            (_API, "label$default", _LABEL_BRIDGE),
            result=80,
            arguments=[
                CallArgument(kind="instance", symbol=_API, source=70),
                CallArgument(kind="string", value="z"),
                CallArgument(kind="number", value=0),
                CallArgument(kind="null"),
            ],
        ),
        _site(
            _symbol(_HANDLER, "read", _READ),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=80)],
        ),
        # Two sites inside `greet`, one reading each of its own parameters.
        _site(
            _symbol(_API, "greet", _GREET),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_API, "greet", _GREET),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="parameter", value=1)],
        ),
    ]


@pytest.fixture(scope="module")
def bridged(tmp_path_factory: pytest.TempPathFactory) -> dict[int, DuckDbWorkspace]:
    """One workspace per mask: 0 (the caller supplied both) and 2 (it left the second to
    its default). Both handed back open — the tests read through them."""
    built: dict[int, DuckDbWorkspace] = {}
    for mask in (0, 2):
        tmp_path = tmp_path_factory.mktemp(f"values_bridge_{mask}")
        facts = tmp_path / "facts"
        write_fact_file(facts / "bridge.jsonl", _document(), straight_line(_bridge_facts(mask)))
        write_fixture_module_fact(facts)
        workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
        workspace.load_facts(facts)
        record_return_flows(workspace)
        record_call_edges(workspace)
        built[mask] = workspace
    return built


def _at(workspace: DuckDbWorkspace, method: str, ordinal: int) -> dict[str, Any]:
    rows = [
        row
        for row in workspace.query("call_sites")
        if row["caller"] == method and row["ordinal"] == ordinal
    ]
    assert len(rows) == 1, f"no single site at {method}@{ordinal}"
    return dict(rows[0])


def _bindings(workspace: DuckDbWorkspace, method: str, ordinal: int) -> list[Binding]:
    return resolve_site(workspace, _at(workspace, method, ordinal))


def _reasons(bindings: list[Binding], slot: int | str = 0) -> list[str | None]:
    return [binding.slots[slot].reason for binding in bindings]


def test_a_helper_called_twice_yields_two_paths_not_four_combinations(walked):
    """**Spec §0c M-1, and the reason the primitive is a path.** `register("orders",
    OrderWorker)` and `register("billing", BillingWorker)` reach ONE site inside
    `register`. Resolving its two slots INDEPENDENTLY yields 2x2 = four pairs, two of
    which no code path produces — recorded at `resolved` and indistinguishable from an
    observation, which is the cardinal sin this repository exists not to commit.

    Per path it is two bindings, and each binding's slots agree because they came from
    the same caller. Memoise on the position alone and this test fails with four rows;
    nothing else in this file would notice."""
    bindings = _bindings(walked, _symbol(_REGISTRAR, "register", _PAIR), 0)
    assert [(b.slots[0].value, b.slots[1].value) for b in bindings] == [
        ("orders", _ORDER_WORKER),
        ("billing", _BILLING_WORKER),
    ]


def test_each_binding_names_the_calling_context_it_came_from(walked):
    """§1b: a binding carries the path, so a reader can say WHICH call produced the row
    — and two bindings that differ only in their values would be two rows nobody can
    tell apart when one of them turns out to be wrong."""
    bindings = _bindings(walked, _symbol(_REGISTRAR, "register", _PAIR), 0)
    assert [b.path for b in bindings] == [
        (f"{_symbol(_CALLER, 'run', '()V')}@0",),
        (f"{_symbol(_CALLER, 'run', '()V')}@1",),
    ]


def test_several_returns_in_a_callee_are_several_paths(walked):
    """`method_return` keeps several returns as several facts on the stated ground that
    picking one would be a fact about code that may never run. The walk keeps them as
    several bindings for the same reason (§1c)."""
    bindings = _bindings(walked, _symbol(_PUBLISHER, "publish", "()V"), 1)
    assert sorted(str(b.slots[0].value) for b in bindings) == ["orders", "orders-fast"]
    assert len({b.path for b in bindings}) == 2


def test_an_array_whose_every_element_is_written_branches_into_elements(walked):
    """The enumerable half of §1c's rule — D00's array rule, generalised: every index a
    distinct written constant yields elements, and each element is its own path.

    Paired with the test below on purpose (GUIDELINES §10): a walk that answered
    `non_enumerable` for every array would pass that one and fail this one."""
    bindings = _bindings(walked, _symbol(_ARRAYS, "listed", "()V"), 0)
    assert [b.slots[0].value for b in bindings] == ["alpha", "beta"]


def test_an_array_with_one_unnameable_element_keeps_the_others(walked):
    """**An element with no name costs one trailing unresolved, not the whole array**
    (ruled 2026-10-16). The shape here is the one the facts can state — an array the
    extractor READ whose second element it could not name — so membership is known and
    only the name is missing. `alpha` is read from bytecode, and dropping it would exclude
    a destination on inference (§8, "exclude only on proof").

    `non_enumerable` is about MEMBERSHIP, and the case that still earns it has its own test
    below: an array the extractor could not read at all reports no `elements` and answers
    `non_enumerable`. A loop-built or branch-merged value never arrives as an array either
    — the facts carry no "this was a loop" claim — so it is an unread argument answering
    `not_readable`.

    This pin asserted one bare `non_enumerable` until the ruling. It moved together with
    `_all_arguments`' equivalent, which is what keeps the two spellings of one topic list
    answering alike — and what makes the walk agree with `shapes/arguments.channels_of`,
    whose contract has always been "one tuple per readable element, plus one trailing
    unresolved, never one per failure"."""
    bindings = _bindings(walked, _symbol(_ARRAYS, "partly", "()V"), 0)
    assert [(b.slots[0].value, b.slots[0].reason) for b in bindings] == [
        ("alpha", None),
        (None, "not_readable"),
    ]


def test_a_value_mutated_inside_the_callee_before_its_return_is_unresolved_escapes(walked):
    """**`escapes` has to survive a return crossing** (fix round, 2026-09-23). `built()`
    produces a value, calls a method ON it, and returns it; the caller reads that return.
    Byte for byte this is the shape `_through`'s own docstring names —
    `result.setFilename(x); return result;` — one method along, and skipping the check
    there answered the PRE-mutation literal, which is a stale value asserted at `resolved`.

    A return has no comparable use point (`method_returns.ordinal` numbers return
    instructions, not call sites), so the whole class is refused: any call on the value
    after its producer. MEASURED across every fixture with compiled classes, 112 of 836
    returned values that carry a source — 13.4%, and 33 of 413 on `orders-service`."""
    bindings = _bindings(walked, _symbol(_MUTATOR, "reads", "()V"), 1)
    assert _reasons(bindings) == ["escapes"]


def test_a_value_the_callee_only_passes_through_still_resolves(walked):
    """The positive paired with the class refusal above, and the reason it is worth
    measuring rather than assuming: `passed()` produces the same value and hands it back
    untouched. A refusal for every returned value would pass the near-miss and quietly
    stop resolving anything that crosses a return."""
    bindings = _bindings(walked, _symbol(_MUTATOR, "quiet", "()V"), 1)
    assert [b.slots[0].value for b in bindings] == ["solo"]


def test_an_array_the_extractor_could_not_read_is_non_enumerable_not_absent(walked):
    """The other half of D00 §5's sentence, and the near-miss for `absent`: an array with
    no element list at all could not be read, which is a different statement from "called
    with no values". Without this the two halves collapse into one answer."""
    bindings = _bindings(walked, _symbol(_ARRAYS, "unread", "()V"), 0)
    assert _reasons(bindings) == ["non_enumerable"]


def test_a_value_from_a_body_that_was_read_but_answers_for_nothing_is_not_readable(walked):
    """The `external`/`not_readable` discrimination from the other side, and the one
    `not_readable` branch that real facts reach through the walk rather than through a
    guard: the body IS named — `call_edges` took the hop — but `return_flows` refuses a
    site whose dispatch the bootstrap names, so nothing answers for the value. "We cannot
    see it" and "we can see it and it names no value" must not collapse."""
    bindings = _bindings(walked, _symbol(_UNREAD, "made", "()V"), 1)
    assert _reasons(bindings) == ["not_readable"]
    assert any(
        row["ordinal"] == 0 and row["callee"] is not None
        for row in walked.query("call_edges")
        if row["caller"] == _symbol(_UNREAD, "made", "()V")
    ), "the fixture must name a body, or this tests `external` by accident"


def test_a_value_a_method_might_have_mutated_before_use_is_unresolved_escapes(walked):
    """§1d's `escapes`. Between the call that produced the value and the call that uses
    it there is a call ON the value, and nothing in the facts says what it wrote."""
    bindings = _bindings(walked, _symbol(_MUTATOR, "escaped", "()V"), 2)
    assert _reasons(bindings) == ["escapes"]


def _identity_reader(
    workspace: DuckDbWorkspace, name: str, ancestors: Any = _BUFFER_ANCESTORS
) -> tuple[Producer, ...]:
    """`Mutator#<name>`'s use of the value, asked WHICH CALL built it (`Names#one`), by the
    producer-identity reader: `past_accessors` on, with `Buffer`'s hierarchy."""
    site = _at(workspace, _symbol(_MUTATOR, name, "()V"), 3)
    declared = {(_NAMES, "one")}
    return producers_of(
        value_index(workspace),
        site,
        0,
        replace(PRODUCER, declared=declared, past_accessors=ancestors),
    )


@pytest.mark.pins("values.an-ACCESSOR-is-not-a-write")
def test_an_accessor_on_the_value_leaves_which_call_built_it_to_an_identity_reader(walked):
    """`detail.getJobDataMap().put(k, v)` between `build()` and `scheduleJob`: the accessor
    hands back another object, and nothing done through it changes which call built the
    value. The producer-identity reader is let past it to `Names#one`."""
    [producer] = _identity_reader(walked, "accessed")
    assert (producer.identity, producer.ordinal) == ((_NAMES, "one"), 0)


@pytest.mark.pins("values.past-ACCESSORS-is-a-readers-switch")
def test_a_write_through_a_returned_view_still_escapes_for_a_content_reader(walked):
    """The other side of the switch, and why it is one. `topics = Arrays.asList("a", "b");
    topics.listIterator().set("c"); subscribe(topics)`: the iterator is a live view and
    `set` writes into the list, so a reader asking what the value HOLDS must not answer
    the producer's literals. The value walk, and `producers_of` without the switch, both
    keep refusing."""
    assert _reasons(_bindings(walked, _symbol(_MUTATOR, "viewed", "()V"), 3)) == ["escapes"]
    site = _at(walked, _symbol(_MUTATOR, "viewed", "()V"), 3)
    assert producers_of(
        value_index(walked), site, 0, replace(PRODUCER, declared={(_NAMES, "one")})
    ) == (Producer(reason="escapes"),)


@pytest.mark.pins("values.an-accessor-of-a-SUPERTYPE-is-not-one")
@pytest.mark.parametrize(
    ("name", "shape"),
    [
        ("fluent", "the receiver's own type: the fluent step may hand back the value itself"),
        ("widened", "a supertype of the receiver: an inherited fluent step, the same"),
        ("given", "an argument: what the caller hands it can be written in (`map.put`)"),
        ("counted", "a primitive: how `incrementAndGet()` reports the write it made"),
        ("listed", "an array: `returned_type` names no type for one"),
    ],
)
def test_a_call_that_is_not_an_accessor_still_escapes_for_an_identity_reader(
    walked, name: str, shape: str
):
    """The near-misses on each half of the accessor rule, with the switch ON."""
    assert _identity_reader(walked, name) == (Producer(reason="escapes"),), shape


def test_a_supertype_is_known_only_through_the_hierarchy_handed_in(walked):
    """The supertype half reads `ancestors` and nothing else: handed no hierarchy, `Base`
    is just another type and the call is an accessor — which is why a jar owner, whose
    supertypes this workspace never read, excludes only itself."""
    [producer] = _identity_reader(walked, "widened", ancestors={})
    assert producer.identity == (_NAMES, "one")


def test_the_same_chain_with_nothing_in_between_resolves(walked):
    """The positive paired with `escapes` (GUIDELINES §10): the rule declines above and
    must still fire here, or a walk that answered `escapes` for every produced value
    would look correct all the way down."""
    bindings = _bindings(walked, _symbol(_MUTATOR, "kept", "()V"), 1)
    assert [b.slots[0].value for b in bindings] == ["solo"]


def _chain_reader(
    workspace: DuckDbWorkspace, name: str, configuring: set[tuple[str, str, str]]
) -> tuple[Producer, ...]:
    """`Mutator#<name>`'s use of the value, read by the chain reader with `configuring`."""
    site = _at(workspace, _symbol(_MUTATOR, name, "()V"), 3)
    return producers_of(
        value_index(workspace),
        site,
        0,
        replace(CHAIN, declared={(_NAMES, "one")}, configuring=configuring),
    )


@pytest.mark.pins("values.a-CONFIGURING-call-is-not-an-escape")
def test_calls_that_return_the_value_join_its_chain_in_order(walked):
    """`b = one(); b.append("x").append("y"); use(b); b.append("z")`, with `append`
    declared to return the object it was called on (ruling 4): both calls before the use
    configure `b`, the second on the first's result, so the chain is `one`, `append("x")`,
    `append("y")`. The call after the use never joins."""
    caller = _symbol(_MUTATOR, "configured", "()V")
    [producer] = _chain_reader(walked, "configured", {(_BUFFER, "append", _APPENDS)})
    assert (producer.identity, producer.chain, producer.rooted) == (
        (_NAMES, "one"),
        ((caller, 0), (caller, 1), (caller, 2)),
        True,
    )


def test_an_unflagged_overload_of_a_configuring_call_is_still_an_escape(walked):
    """`b.append("x").append(1)` with only `append(String)` declared to return its receiver:
    the `append(int)` overload is not, so it is a call on the value nothing says the
    effect of, and the read is `escapes` rather than a chain holding it."""
    assert _chain_reader(walked, "overloaded", {(_BUFFER, "append", _APPENDS)}) == (
        Producer(reason="escapes"),
    )
    caller = _symbol(_MUTATOR, "overloaded", "()V")
    [producer] = _chain_reader(
        walked, "overloaded", {(_BUFFER, "append", _APPENDS), (_BUFFER, "append", _APPENDS_INT)}
    )
    assert producer.chain == ((caller, 0), (caller, 1), (caller, 2))


def test_an_unflagged_call_on_the_value_is_still_an_escape(walked):
    """The near-misses: with nothing declared, or another method declared, the calls are
    `escapes` as before; and a call on a configuring call's result that is not declared
    (`b.append("x").reset("y")`) is one too, since it is made on the same object."""
    for configuring in (
        set(),
        {(_BUFFER, "other", _APPENDS)},
        {("other/Buffer#", "append", _APPENDS)},
    ):
        assert _chain_reader(walked, "configured", configuring) == (Producer(reason="escapes"),)
    assert _chain_reader(walked, "reconfigured", {(_BUFFER, "append", _APPENDS)}) == (
        Producer(reason="escapes"),
    )
    assert _reasons(_bindings(walked, _symbol(_MUTATOR, "configured", "()V"), 3)) == ["escapes"]


def test_a_binding_read_whose_writer_nobody_reported_is_unresolved_no_writer(walked):
    """§1d's `no_writer`, and its meaning is NARROWER since the sixth edge landed
    (2026-10-18): not "the walk cannot follow a writer" but "no write of this binding was
    reported". `Binder#name` is assigned nowhere this fact set describes — the remaining
    unreported shapes are a literal, a call's result and a static initialiser (CP-33 rows
    2, 6, 7, 8), plus a container writing the field reflectively, which no bytecode shows.
    """
    bindings = _bindings(walked, _symbol(_BINDER, "read", "()V"), 0)
    assert _reasons(bindings) == ["no_writer"]


@pytest.mark.pins("values.a-field-read-reaches-the-value-written-into-it")
def test_a_binding_read_follows_the_writer_the_facts_name(walked):
    """**THE SIXTH EDGE** (spec `2026-10-18-the-sixth-edge-design.md`). `Written#held` is
    assigned from its constructor's parameter 0, the `field_write` fact names that
    constructor, and the walk now crosses into it instead of stopping.

    **What this pins is the HOP, and the reason word is how it is visible here.** Nothing
    in this fact set calls `Written#<init>`, so the crossing lands on §4's case 2 — the
    user's own words, *"if there is no call to this function, we don't know what are
    possible values"* — and the walk's word for that is `external`. With the edge gone the
    answer is `no_writer`, which says something different: not "the values come from
    outside" but "no write of this binding was reported".

    **Case 1 is pinned on real bytecode instead**, where it belongs:
    `tests/e2e/test_kafka_delivered.py::test_a_destination_held_in_a_constructor_assigned_field_derives_every_value`
    builds `OrderPublisher` twice with different topics and asserts both rows derive
    resolved. A synthetic fact set cannot stand in for that: `call_edges` resolves a
    `<init>` callee from shapes real compilation produces, and a hand-built constructor
    call here links to no body — which is why this test asserts the hop rather than the
    values.
    """
    bindings = _bindings(walked, _symbol(_WRITTEN, "send", "()V"), 0)
    # `external`, not `no_writer`: the writer WAS found and crossed into, and nothing in
    # this fact set calls that constructor — which is the walk's own word for "the values
    # come from outside what was scanned". Without the edge the answer is `no_writer`, a
    # different statement, and that difference is what this test exists to hold.
    assert _reasons(bindings) == ["external"]


@pytest.mark.pins("values.a-lambda-body-reaches-the-values-it-CAPTURED")
def test_a_lambda_body_reaches_the_value_it_closed_over(walked):
    """**THE SEVENTH EDGE** (`OI-150`). A lambda body is a synthetic method whose leading
    parameters are the values the enclosing method closed over, and nothing in the
    `bound_to_parameter` facts binds them — so the walk answered `external` for every
    captured value, however plainly the code stated it.

    Here `install` captures the literal `closed-over` and `body` reads it. The edge is the
    two facts already in the stream: the capture site, whose arguments ARE the captured
    values in order, and the `lambda` entry naming the body and carrying the value that site
    produced. With the edge gone the answer is `external` — "the values come from outside
    what was scanned" — about a literal six lines up.

    **What it cost to be missing**, measured on real bytecode: a prefix declaration holding
    its pattern as a captured `String` parameter resolved nothing, so two controllers
    differing only by their prefix collapsed onto one published path. The e2e row is
    `tests/e2e/test_rest_inbound_delivered.py`'s `/text-api/text/{id}`.
    """
    bindings = _bindings(walked, _symbol(_CLOSING, "body", _TAKES_STRING), 0)
    assert [binding.slots[0].value for binding in bindings] == ["closed-over"]


@pytest.mark.pins("values.a-capture-skips-the-receiver-an-instance-lambda-is-created-with")
def test_an_instance_lambda_binds_each_capture_to_its_own_parameter(walked):
    """**`OI-266`, Critical on real input.** An instance lambda's capture site hands `this`
    FIRST, and `this` becomes the body's receiver, so the body's parameter i is the site's
    argument i + 1. Binding argument i to parameter i read every captured value one
    position off: vertx-examples' `sqlclient` published `POST /products` as answered by
    `handleGetProduct`, at `resolved`, because three captured handlers each took their
    neighbour's value.

    `installOnThis` closes over `first` and `second` beside `this`; each body parameter
    reads its own literal, not `this` and not the neighbour.
    """
    body = _symbol(_CLOSING, "bodyOnThis", _TAKES_TWO_STRINGS)
    assert [b.slots[0].value for b in _bindings(walked, body, 0)] == ["first"]
    assert [b.slots[0].value for b in _bindings(walked, body, 1)] == ["second"]


@pytest.mark.pins("values.a-lambda-body-reaches-the-values-it-CAPTURED")
def test_a_static_lambda_binds_each_capture_to_the_same_position(walked):
    """A static lambda's capture site hands the captures and nothing else, so nothing is
    skipped: parameter i is argument i. Skipping a receiver the site does not have would
    read `two` for parameter 0 and nothing for parameter 1."""
    body = _symbol(_CLOSING, "bodyStatic", _TAKES_TWO_STRINGS)
    assert [b.slots[0].value for b in _bindings(walked, body, 0)] == ["one"]
    assert [b.slots[0].value for b in _bindings(walked, body, 1)] == ["two"]


def test_a_bound_method_reference_binds_no_parameter_to_its_receiver(walked):
    """`named::target` captures only its receiver (`captures` 0): `target`'s parameter 0 is
    the function's own argument, handed in by whoever calls it, so it is `external` — never
    the receiver the capture site was given."""
    bindings = _bindings(walked, _symbol(_CLOSING, "target", _TAKES_STRING), 0)
    assert _reasons(bindings) == ["external"]


# -- a Python body's captures (spec 2026-11-23 §4e, §9a) ------------------------------------


_REGISTER = "def register(h):\n    return None\n"
_PAGE = "def page(request):\n    return None\n"


def _registered(
    tmp_path: Path, source: str, stated: tuple[dict[str, Any], ...] = ()
) -> list[list[str]]:
    """What a CALL of each `register(...)` argument in `a.py` runs, in the order written: the
    bare body each path reaches, or the reason of a path that reaches none (the real scanner,
    no catalogs, `stated` as the value models' `returns_arguments`)."""
    import test_receiver_binding

    workspace = test_receiver_binding._resolved(tmp_path, {"a.py": _REGISTER + _PAGE + source})
    index = value_index(workspace, returns_arguments=stated)
    rows = sorted(
        (row for row in workspace.query("call_sites") if row["name"] == "register"),
        key=lambda row: row["ordinal"],
    )
    found = []
    for row in rows:
        runs = []
        for producer, _ in producer_paths(index, dict(row), 0, PRODUCER_CALL):
            body = None if producer.ended_at is None else called_function(producer.ended_at)
            runs.append(
                str(producer.reason) if body is None else body.split("#", 1)[1].split("(")[0]
            )
        found.append(runs)
    workspace.close()
    return found


def test_a_python_body_reads_its_captured_value_where_the_function_was_made(tmp_path: Path):
    """The captured `f` sits after `w`'s written parameters (spec §2 item 14), and each call of
    `deco` makes its own `w`: each registration runs the function its own call captured."""
    source = (
        "def deco(f):\n"
        "    def w(request, *a, **k):\n"
        "        return f(request, *a, **k)\n"
        "    return w\n"
        "def other(request):\n    return None\n"
        "register(deco(page))\n"
        "register(deco(other))\n"
    )
    assert _registered(tmp_path, source) == [["page"], ["other"]]


def test_a_wrapper_that_only_tests_with_a_captured_function_stands_for_the_one_it_returns(
    tmp_path: Path,
):
    """`if test(request): return view(request)`: the call of `test` is no hand-over (what it
    gives is not returned), so the wrapper stands for `view` alone."""
    source = (
        "def check(request):\n    return True\n"
        "def guard(test, view):\n"
        "    def w(request):\n"
        "        if test(request):\n"
        "            return view(request)\n"
        "        return None\n"
        "    return w\n"
        "register(guard(check, page))\n"
    )
    assert _registered(tmp_path, source) == [["page"]]


def test_a_wrapper_that_hands_its_unpacked_arguments_on_stands_for_the_wrapped(tmp_path: Path):
    source = (
        "def deco(f):\n"
        "    def w(*args):\n"
        "        return f(*args)\n"
        "    return w\n"
        "register(deco(page))\n"
    )
    assert _registered(tmp_path, source) == [["page"]]


def test_a_wrapper_three_levels_down_stands_for_the_function_its_middle_level_took(
    tmp_path: Path,
):
    source = (
        "def a(k):\n"
        "    def b(f):\n"
        "        def c(request):\n"
        "            return f(request) if k else None\n"
        "        return c\n"
        "    return b\n"
        "register(a(1)(page))\n"
    )
    assert _registered(tmp_path, source) == [["page"]]


def test_a_body_that_hands_nothing_on_is_itself_what_runs(tmp_path: Path):
    """`w` reads its captured `name` but calls nothing with the request it was given: a call
    of `w` runs `w`."""
    source = (
        "def deco(name):\n"
        "    def w(request):\n"
        "        return name\n"
        "    return w\n"
        "register(deco('x'))\n"
    )
    assert _registered(tmp_path, source) == [["deco$w"]]


def test_a_wrapper_whose_captured_function_is_not_read_never_names_the_wrapper(tmp_path: Path):
    """`f` is what a library call no value model states made: which function `w` hands the
    request on to is not read, and the answer is a reason, never `w`, which does not answer."""
    source = (
        "from lib import make\n"
        "def deco():\n"
        "    f = make()\n"
        "    def w(request):\n"
        "        return f(request)\n"
        "    return w\n"
        "register(deco())\n"
    )
    # `escapes`: the made value is captured by a body that calls it (`captured_as`).
    assert _registered(tmp_path, source) == [["escapes"]]


def test_a_decorator_a_library_made_in_a_helper_and_applied_in_its_caller_is_its_argument(
    tmp_path: Path,
):
    """`d = factory(t)` in `helper`, `d(page)` in the module: the receiver ends at the call
    that made it, which a value model states returns what its result is applied to."""
    source = (
        "from lib import factory\n"
        "def helper(t):\n"
        "    return factory(t)\n"
        "d = helper(1)\n"
        "register(d(page))\n"
    )
    stated = ({"owner": "lib#", "method": "factory", "form": "result_returns", "arg": 0},)
    assert _registered(tmp_path, source) != [["page"]]
    assert _registered(tmp_path / "stated", source, stated) == [["page"]]


def test_functools_wraps_applied_to_the_inner_function_is_that_function(tmp_path: Path):
    """`@functools.wraps(f) def w` is `functools.wraps(f)(w)`, a `__call__` the scanner types
    on `functools._Wrapper`: the stated `result_returns` of `wraps` makes it `w`, which then
    stands for `f`."""
    source = (
        "import functools\n"
        "def deco(f):\n"
        "    @functools.wraps(f)\n"
        "    def w(request):\n"
        "        return f(request)\n"
        "    return w\n"
        "register(deco(page))\n"
    )
    stated = ({"owner": "functools#", "method": "wraps", "form": "result_returns", "arg": 0},)
    assert _registered(tmp_path, source, stated) == [["page"]]


@pytest.mark.pins("values.an-UNREADABLE-constant-answers-not_readable-never-nothing")
def test_a_constant_the_walk_cannot_read_answers_not_readable_and_keeps_the_site(walked):
    """**An answer, never an absence.** `Unreadable#held` is written from a `class` constant
    — `private Class<Order> t = Order.class`, ordinary code — and the walk has no literal
    kind for one.

    Contributing NOTHING there was a measured defect, found by review before the constant
    read shipped: with no answer and no other writer, `_binding` returned an EMPTY tuple,
    which `resolve_site` reads as "no path answers every slot" and drops **every slot of the
    site**. On real bytecode that cost a `getForObject(url, responseType)` its ADDRESS —
    `url` resolved through the sixth edge and was thrown away because the field beside it
    held a class constant.

    One binding, one `not_readable` answer: the write WAS reported, so `no_writer` would be
    false, and the value is not one this walk can act on.
    """
    bindings = _bindings(walked, _symbol(_UNREADABLE, "read", "()V"), 0)
    assert len(bindings) == 1, bindings
    assert _reasons(bindings) == ["not_readable"]


def test_a_list_held_in_a_field_answers_with_its_members(walked):
    """**A list a name holds is read when its exact values are known** (ruled 2026-11-23):
    `listed = ["a", "b"]` answers its members, each its own path, exactly as the same list
    written in place does (`test_an_array_whose_every_element_is_written_branches_into_elements`).
    Until the ruling it answered one `not_readable`."""
    bindings = _bindings(walked, _symbol(_HELD, "listed", "()V"), 0)
    assert [b.slots[0].value for b in bindings] == ["a", "b"]
    assert len({b.path for b in bindings}) == 2


def test_a_name_for_another_list_is_followed(walked):
    """`aliased = listed`: a write that is another name holds that name's list, so the read
    answers `listed`'s members."""
    bindings = _bindings(walked, _symbol(_HELD, "aliased", "()V"), 0)
    assert [b.slots[0].value for b in bindings] == ["a", "b"]


def test_a_list_summed_onto_itself_holds_every_write(walked):
    """`summed = ["a"]` then `summed = [*summed, "b"]` (what `+=` and `append` are written
    as): `*summed` names the list itself, whose members are the other writes this read
    already answers. Following it would walk back into the same binding: a `cycle`."""
    bindings = _bindings(walked, _symbol(_HELD, "summed", "()V"), 0)
    assert sorted(str(b.slots[0].value) for b in bindings) == ["a", "b"]
    assert "cycle" not in _reasons(bindings)


def test_a_held_list_with_one_unreadable_member_keeps_the_others(walked):
    """The held twin of `test_an_array_with_one_unnameable_element_keeps_the_others`: one
    member with no name costs one trailing `not_readable`, not the whole list."""
    bindings = _bindings(walked, _symbol(_HELD, "partly", "()V"), 0)
    assert [(b.slots[0].value, b.slots[0].reason) for b in bindings] == [
        ("a", None),
        (None, "not_readable"),
    ]


@pytest.mark.pins("values.a-field-written-from-a-CALL-is-followed")
def test_a_static_field_written_from_a_call_is_followed_to_that_call(walked):
    """**A binding written from a CALL'S RESULT is followed to that call** (CP-33 rows 6
    and 7, ruled 2026-10-26: "build both now"). Kotlin's top-level `val client =
    HttpClient(CIO) { … }` compiles to `invokestatic HttpClientKt.HttpClient; putstatic
    ProbeKt.client` in `<clinit>`, and a read anywhere in the file arrives as `{kind: field,
    symbol: probe/ProbeKt#client.}`. Measured on the CP-54 probe module, the walk answered
    `no_writer` there: no fact said the field was written at all.

    The write's value is the call argument a call result already is — `unresolved` with the
    call's `source` in the WRITER's frame — so the walk crosses into `<clinit>` and finds the
    factory. That factory is a jar nobody scanned, so the honest answer for a VALUE is
    `external`; which call produced it is the producer reader's question, not this one's.
    A static field matches its `putstatic` writer by symbol alone: no receiver is checked,
    because a static field has none.
    """
    bindings = _bindings(walked, _symbol(_PROBE_KT, "clientGet", "()V"), 0)
    assert _reasons(bindings) == ["external"]


@pytest.mark.pins("values.a-field-written-from-a-CALL-is-followed")
def test_a_property_written_from_a_call_in_the_constructor_is_followed(walked):
    """`private val made = Names.one()` — `aload_0; invokestatic; putfield` in the
    constructor. The write's `source` is value id 5 IN THE CONSTRUCTOR, where it is the call
    to `Names#one`, which returns `solo`; the reading method happens to hold a value id 5 of
    its own, `Names#pick`, returning `orders` and `orders-fast`. One answer, `solo`, is what
    resolving in the writer's frame gives, and the other two are what reading the id in the
    wrong method would publish — a wrong value at `resolved`.
    """
    bindings = _bindings(walked, _symbol(_PROPERTY, "send", "()V"), 1)
    assert [binding.slots[0].value for binding in bindings] == ["solo"]


def test_a_slot_whose_only_reported_writer_stores_a_helpers_result_stays_unresolved(walked):
    """**The honest answer where the reported write is not the one that matters.** Measured
    on the CP-54 probe: all 41 continuation `L$N` writes the call-result widening added are
    `this.L$N = SpillingKt.nullOutSpilledVariable(x)`, which stores NULL into a slot that is
    dead from then on, and the slot's real value is written in `create()` as `other.L$0 = p`
    — a write into another object, which the fact excludes. Ten probe reads of `L$0`, the
    `HttpClient` argument of `ws$default` among them, reach only the null-out write.

    They stay reported (ruled 2026-10-26): telling the helper apart would mean modelling a
    library method's body or naming it, "one rule, not one parser per method". What makes
    that safe is this answer — the helper is a jar nobody scanned, so the read is `external`
    and never a value; above all never `solo`, the value `create` really stores.
    """
    bindings = _bindings(walked, _symbol(_SPILL, "invokeSuspend", _MAKES_OBJECT), 1)
    assert [binding.slots[0].kind for binding in bindings] == ["unresolved"]
    assert _reasons(bindings) == ["external"]


# --- The PRODUCER reader (Task 9): which call built this value --------------------------
# The walk answers what a value IS; a reader that must read the block a client was built
# with needs the CALL that built it instead. Same crossings, one more stop: a call whose
# `(owner, method)` the caller declares.


def _producers(
    workspace: DuckDbWorkspace,
    method: str,
    ordinal: int,
    slot: int | str,
    declared: set[tuple[str, str]],
) -> tuple[Producer, ...]:
    return producers_of(
        value_index(workspace),
        _at(workspace, method, ordinal),
        slot,
        replace(PRODUCER, declared=declared),
    )


@pytest.mark.pins("values.the-PRODUCER-reader-stops-at-a-declared-call")
def test_a_value_a_declared_factory_built_in_the_same_method_answers_that_call(walked):
    """The plainest shape: `val c = HttpClient(CIO) { … }; c.get(…)`. The value walk
    answers `external` there — the factory is a jar nobody scanned — and the producer reader
    answers the factory call itself, which is where the block the caller wants to read is."""
    local = _symbol(_CLIENTS, "local", "()V")
    assert _reasons(_bindings(walked, local, 1)) == ["external"]
    assert _producers(walked, local, 1, 0, {_FACTORY_IDENTITY}) == (
        Producer(caller=local, ordinal=0, identity=_FACTORY_IDENTITY),
    )


@pytest.mark.pins("values.the-PRODUCER-reader-stops-at-a-declared-call")
def test_a_value_handed_in_as_a_parameter_answers_the_callers_call(walked):
    """`bound_to_parameter`, crossed exactly as the value walk crosses it: `use` reads its
    parameter 0, its one caller passes the result of the factory call it made, so the
    producer is that call, in the CALLER."""
    assert _producers(
        walked, _symbol(_CLIENTS, "use", _TAKES_CLIENT), 0, 0, {_FACTORY_IDENTITY}
    ) == (
        Producer(caller=_symbol(_CLIENTS, "caller", "()V"), ordinal=0, identity=_FACTORY_IDENTITY),
    )


@pytest.mark.pins("values.the-PRODUCER-reader-stops-at-a-declared-call")
def test_a_static_field_written_in_the_static_initialiser_answers_that_call(walked):
    """Task 8's binding crossing, read for the call: a file-level `val client =
    HttpClient(CIO) { … }` is `putstatic` in `<clinit>`, every function in the file reads
    the field, and the producer of each read is the `<clinit>` factory call."""
    assert _producers(
        walked, _symbol(_PROBE_KT, "clientGet", "()V"), 0, 0, {_FACTORY_IDENTITY}
    ) == (
        Producer(
            caller=_symbol(_PROBE_KT, "<clinit>", "()V"), ordinal=0, identity=_FACTORY_IDENTITY
        ),
    )


@pytest.mark.pins("values.a-STATIC-FIELD-receiver-is-followed-to-its-writer")
def test_a_receiver_read_from_a_static_field_answers_the_fields_writer(walked):
    """`val derivedClient = client.config { … }` at file level: `config`'s receiver is a
    `getstatic` of `client`, and `receiver_field` names it, so the receiver is the binding
    `client` — written in `<clinit>` from the factory call — exactly as the same field read
    as an ARGUMENT is. Without the key the read's value id is all the facts carry, and no
    other fact names it: the walk can say nothing (`not_readable`)."""
    clinit = _symbol(_PROBE_KT, "<clinit>", "()V")
    assert _producers(walked, clinit, 1, RECEIVER, {_FACTORY_IDENTITY}) == (
        Producer(caller=clinit, ordinal=0, identity=_FACTORY_IDENTITY),
    )
    assert _reasons(_bindings(walked, clinit, 1), RECEIVER) == ["external"]
    unnamed = _symbol(_PROBE_KT, "unnamed", "()V")
    assert _producers(walked, unnamed, 0, RECEIVER, {_FACTORY_IDENTITY}) == (
        Producer(reason="not_readable"),
    )


@pytest.mark.pins("values.the-PRODUCER-reader-matches-the-declared-OWNER")
def test_a_value_from_an_undeclared_call_gives_no_producer_and_the_walks_reason(walked):
    """The near-misses: the same read with nothing declared, with the method declared under
    another owner, and with the owner declared for another method. Each path ends where the
    value walk ends it, at the unscanned factory, so the record names no call and carries
    the walk's own reason."""
    reader = _symbol(_PROBE_KT, "clientGet", "()V")
    owner, method = _FACTORY_IDENTITY
    for declared in (set(), {("other/Factory#", method)}, {(owner, "OtherClient")}):
        assert _producers(walked, reader, 0, 0, declared) == (Producer(reason="external"),)


@pytest.mark.pins("values.the-PRODUCER-reader-stops-at-a-declared-call")
def test_a_binding_with_two_writers_gives_one_producer_per_writer(walked):
    """Two writers are two paths, and each path ends at its own factory call: the
    constructor's and `reset`'s. The reader hands both back, in the walk's own order."""
    assert _producers(walked, _symbol(_POOLED, "send", "()V"), 0, 0, {_FACTORY_IDENTITY}) == (
        Producer(caller=_symbol(_POOLED, "<init>", "()V"), ordinal=0, identity=_FACTORY_IDENTITY),
        Producer(caller=_symbol(_POOLED, "reset", "()V"), ordinal=0, identity=_FACTORY_IDENTITY),
    )


@pytest.mark.pins("values.the-producer-stop-comes-BEFORE-the-returns")
def test_a_declared_call_with_a_scanned_body_is_where_the_reader_stops(walked):
    """The reader stops AT a declared call and does not follow its body: `Names#one` is in
    this module and returns `solo`, which is what the value walk answers. The property is
    written in the constructor's frame, so the producer is the constructor's call; the
    reader's own value id 5 is `Names#pick`, and naming that call would be the frame
    mistake Task 8 pins for values."""
    declared = {(_NAMES, "one"), (_NAMES, "pick")}
    assert _producers(walked, _symbol(_PROPERTY, "send", "()V"), 1, 0, declared) == (
        Producer(caller=_symbol(_PROPERTY, "<init>", "()V"), ordinal=0, identity=(_NAMES, "one")),
    )
    # Undeclared, the path crosses the body and ends at the literal it returns, kept whole.
    assert _producers(walked, _symbol(_PROPERTY, "send", "()V"), 1, 0, set()) == (
        Producer(ended_at=Answer(kind="literal", value="solo", literal_kind="string")),
    )


@pytest.mark.pins("values.a-declared-CONSTRUCTOR-is-a-producer")
def test_a_declared_constructor_is_a_producer_like_a_factory(walked):
    """`new Name("built-notify")` is a call as much as `Name.of(…)` is, and the walk already
    treats a construction as a value's producer. Undeclared, the path ends at what the value
    walk answers — the type symbol, a literal — and the record says so."""
    built = _symbol(_IDENTIFIED, "built", "()V")
    assert _producers(walked, built, 1, 0, {(_NAME, "<init>")}) == (
        Producer(caller=built, ordinal=0, identity=(_NAME, "<init>")),
    )
    assert _producers(walked, built, 1, 0, set()) == (
        Producer(ended_at=Answer(kind="literal", value=_NAME, literal_kind="symbol")),
    )


def test_a_spill_slot_whose_reported_writer_stores_a_helpers_result_gives_no_producer(walked):
    """The CP-54 coroutine shape Task 8 recorded: the only reported write of `L$0` stores
    `nullOutSpilledVariable(x)`, and the real client arrives through an unreported
    `other.L$0 = p`. The reader must give no producer — never the helper, never a client
    built elsewhere — and the reason is the walk's: the helper is a jar nobody scanned."""
    reader = _symbol(_SPILL, "invokeSuspend", _MAKES_OBJECT)
    assert _producers(walked, reader, 1, 0, {_FACTORY_IDENTITY, (_NAMES, "one")}) == (
        Producer(reason="external"),
    )


def test_a_parameter_no_scanned_caller_binds_is_unresolved_external(walked):
    """§1d's `external`, on the crossing edge: nothing in this module calls
    `Entry#handle`, so whatever it is handed comes from outside what was scanned. That
    is a different statement from "the code branches", and a reader can act on it."""
    bindings = _bindings(walked, _symbol(_ENTRY, "handle", _TAKES_STRING), 0)
    assert _reasons(bindings) == ["external"]


def test_a_value_from_a_body_this_workspace_never_read_is_unresolved_external(walked):
    """§6: it does not cross the module boundary. The producer is a call into a type
    nothing scanned, which `call_edges` records with a NULL callee — 1,411 of 2,065
    value-producing sites on `mall-admin`, so this is the common case, not the corner."""
    bindings = _bindings(walked, _symbol(_OUTSIDE, "use", "()V"), 1)
    assert _reasons(bindings) == ["external"]


# --- The identity table (spec §2, §0b): the MEANING half the walk cannot hold ---------
# A backward walk reaching `session.createQueue("raw-audit")` has a `Queue` object and
# nothing in the facts says what string identifies one — "the correction this design is
# built on, made three times before it stuck". These pin that `identified_by` answers
# exactly there, and that the entries it must pass over are passed over.

_OF_TWO_IDENTITY = {"owner": _NAME, "method": "of", "arg": 1}
_ALL_STRINGS_SPELLING = "all_strings"


def _identified(
    workspace: DuckDbWorkspace, method: str, ordinal: int, identities: list[dict[str, Any]]
) -> list[Binding]:
    return resolve_site(workspace, _at(workspace, method, ordinal), None, identities)


_RENDERING_IDENTITY = {
    "owner": "java/lang/String#",
    "method": "valueOf",
    "arg": 0,
    "arity": 1,
    "preserves": "authority",
}
_ADDRESS_IDENTITY = {"owner": _NAME, "method": "of", "arg": 0, "arity": 1}
_AUTHORITY_IDENTITY = {**_ADDRESS_IDENTITY, "yields": "authority"}


@pytest.mark.pins("values.a-RENDERING-carries-an-authority-and-nothing-else")
def test_a_rendering_carries_an_authority_and_refuses_an_address(walked):
    """**The gate that makes a rendering entry shippable at all** (`OI-138` cause 3, CP-39).

    javac inserts `String.valueOf` around every non-String operand of a concatenation, so
    the walk meets it in every address a module assembles from an object. `OI-142` refused
    an identity entry over it and was right about the danger: read off the platform's own
    bytecode, it returns `arg.toString()`, and for a destination identified as `"raw-notify"`
    that text is a vendor debug string — carrying it would publish an address that never
    existed, at `resolved`.

    So the entry declares `preserves: authority`, and the two directions are:

    * the producer yields an ADDRESS (the default) — the rendering carries nothing, the hole
      stays a hole, and the template says exactly what it said before;
    * the producer yields an AUTHORITY — WHO is called does not change when the value is
      rendered, so it is carried, and the consumer files it under `peer`.
    """
    refused = _identified(
        walked,
        _symbol(_RENDERED, "publish", "()V"),
        3,
        [_ADDRESS_IDENTITY, _RENDERING_IDENTITY],
    )
    assert [binding.slots[0].value for binding in refused] == ["{}/orders"]

    carried = _identified(
        walked,
        _symbol(_RENDERED, "publish", "()V"),
        3,
        [_AUTHORITY_IDENTITY, _RENDERING_IDENTITY],
    )
    assert [binding.slots[0].value for binding in carried] == ["//raw-notify/orders"]


def test_a_producer_nothing_identifies_stays_the_reason_it_was(walked):
    """The negative half, first, because every test below is only worth reading against
    it (GUIDELINES §10): the same position, the same facts, an EMPTY table — and the walk
    answers what it answered before Task 7. An identity arm that fired on the producer
    rather than on the entry would pass every test below and fail this one."""
    bindings = _bindings(walked, _symbol(_IDENTIFIED, "use", "()V"), 1)
    assert _reasons(bindings) == ["external"]


def test_an_identity_entry_answers_with_the_producers_own_argument(walked):
    """§0b's whole example, one framework along: the value is what `Name.of`'s argument 1
    says it is, and only framework knowledge says so. The walk found the producing call;
    the table said which of its arguments is the value (§1e)."""
    bindings = _identified(walked, _symbol(_IDENTIFIED, "use", "()V"), 1, [_OF_TWO_IDENTITY])
    assert [(b.slots[0].kind, b.slots[0].value) for b in bindings] == [("literal", "raw-notify")]


def test_an_identity_entry_with_no_owner_matches_a_free_function(walked):
    """**§5a, and it is a language-neutrality rule rather than a convenience.** Go's
    `nats.Connect(url)` and Python's `boto3.client("sqs")` are free functions, and
    `owner_of` already documents that an ownerless symbol is an answer here, never an
    exception — so requiring `owner` would bake OO into a model the fact grammar does
    not have."""
    bindings = _identified(
        walked, _symbol(_IDENTIFIED, "use", "()V"), 1, [{"method": "of", "arg": 1}]
    )
    assert [b.slots[0].value for b in bindings] == ["raw-notify"]


def test_an_identity_chain_goes_as_deep_as_the_code_does(walked):
    """**The cap that is gone** (§3a: no cap in v1). `Name.of(project, Name.text("deep-
    notify"))` is TWO identified producers in a row, and a hop declaration caps at one by
    construction — `channel_via` says "it is one hop that way" and has no second hop to
    say. The walk has no such limit, and the entries are two facts about two producers."""
    bindings = _identified(
        walked,
        _symbol(_IDENTIFIED, "nested", "()V"),
        2,
        [_OF_TWO_IDENTITY, {"owner": _NAME, "method": "text", "arg": 0}],
    )
    assert [b.slots[0].value for b in bindings] == ["deep-notify"]


# The `from_receiver` form (`OI-142`): an entry saying its call's result stands for
# whatever its RECEIVER stands for. `arg` cannot express it — a discovery chain's
# `.get(0)` names an index and `.getUri()` names nothing — and the gate below is what
# makes an entry on a JDK accessor safe to declare estate-wide.
_PRESERVING = {"owner": _ONE_TARGET[0], "method": _ONE_TARGET[1], "from_receiver": True}


def test_an_authority_joined_to_a_path_is_written_scheme_relative(walked):
    """Ruling 2, granted by the user 2026-10-17: peer and path from separate evidence.

    A service-discovery lookup yields WHO is being called — `one-service`, with no scheme
    and no path. Run together with the template's tail that is `one-service/owners`, which
    CP-2's splitter reads as a relative path, so the peer column is lost and both halves
    end up in `path`.

    `//one-service/owners` is RFC 3986 §4.2's scheme-relative reference — a real URI form
    rather than an invention — and the `//` states exactly where the authority ends.
    `split_url` then separates them with no new shape to learn, which is asserted in
    `tests/application/test_arguments.py` on the string this produces.
    """
    entry = {**_OF_TWO_IDENTITY, "yields": "authority"}
    bindings = _identified(walked, _symbol(_AUTHORITY_CHAIN, "call", "()V"), 2, [entry])
    assert [b.slots[0].value for b in bindings] == ["//one-service/owners"]


def test_an_ADDRESS_identity_joined_to_a_path_is_not_marked(walked):
    """The negative half (GUIDELINES §10), and the one that keeps `/api/v1` safe. An
    identity that yields an ADDRESS — every entry in the table but one — is joined
    verbatim, because a value that is already a whole address says where its own authority
    starts. Marking it would turn a path prefix into a host: `basePath + "/orders"` where
    `basePath` is `/api/v1` has the identical SHAPE, and `//api/v1/orders` would publish
    `api` as the service being called."""
    bindings = _identified(walked, _symbol(_AUTHORITY_CHAIN, "call", "()V"), 2, [_OF_TWO_IDENTITY])
    assert [b.slots[0].value for b in bindings] == ["one-service/owners"]


def test_a_receiver_preserving_entry_hands_on_a_single_valued_identity(walked):
    """The positive half. The producer's identity is ONE value, the call on its result
    says "I still stand for that", and the consuming position answers it.

    This is the user's own argument of 2026-10-17, which is what the entry rests on: an
    element of a list of a service's instances is that same service, because every
    instance of a service IS that service. Measured over the shipped table, the only
    single-valued entry producing a collection is `Collections.singletonList` at
    `arg: 0` — and `singletonList("x").get(0)` IS `x`, so propagating is right there too.
    """
    bindings = _identified(
        walked, _symbol(_PRESERVED, "single", "()V"), 2, [_OF_TWO_IDENTITY, _PRESERVING]
    )
    assert [b.slots[0].value for b in bindings] == ["one-service"]
    assert [b.slots[0].literal_kind for b in bindings] == ["string"]


@pytest.mark.pins("values.an-enumerating-identity-is-not-preserved-through-a-receiver")
def test_a_receiver_preserving_entry_REFUSES_an_enumerating_identity(walked):
    """**The safety half, and the reason the form can be declared on a JDK accessor at
    all.** An `identified_by` entry is read by every catalog at once, over every call in
    the estate — so an entry on element access meets topic lists as well as service
    instances. `List.of("topic-a", "topic-b").get(0)` must NOT answer both topics: that
    is one element reported as every element, a wrong answer at `resolved`, which is the
    single failure spec 2026-09-22 §7 says this family of work risks.

    The gate is the walk's own multiplicity rather than a special case: an enumerating
    identity resolves to SEVERAL answers, and an element of a collection identified as
    many things is one of them, which one being unknowable from the facts. MEASURED over
    the shipped table — 23 entries, three enumerating, and all three are topic lists
    (`List.of`, `Arrays.asList`, `Subscriptions.topics`).
    """
    enumerating = {**_OF_TWO_IDENTITY, "arg": _ALL_STRINGS_SPELLING}
    bindings = _identified(
        walked, _symbol(_PRESERVED, "enumerating", "()V"), 2, [enumerating, _PRESERVING]
    )
    assert _reasons(bindings) == ["not_readable"]
    assert [b.slots[0].value for b in bindings] == [None]


def test_a_receiver_preserving_entry_on_a_static_call_answers_nothing(walked):
    """No receiver, nothing to preserve. `not_readable` rather than `external`: the call
    IS inside what was scanned, and what is missing is the value it was invoked on — a
    distinction §1d draws and a consumer acts on."""
    bindings = _identified(
        walked, _symbol(_PRESERVED, "single", "()V"), 2, [{**_PRESERVING, "method": "of"}]
    )
    assert _reasons(bindings) == ["external"]


@pytest.mark.pins("values.an-identity-entry-with-a-role-is-not-an-identity")
def test_a_roled_identity_entry_is_not_what_this_value_is(walked):
    """**A `role` says something narrower than "this argument IS the value", and reading
    one here would answer one value twice.** `new ProducerRecord(topic, …, payload)`
    hoists as two entries — `role: channel` and `role: payload` — because two positions of
    one constructor are not interchangeable and the CONSUMING row is what selects between
    them (`entry_identities._constructor_identities`). A role-free entry makes the whole claim;
    a roled one makes half of it, and half is not an identity."""
    roled = {**_OF_TWO_IDENTITY, "role": "channel"}
    bindings = _identified(walked, _symbol(_IDENTIFIED, "use", "()V"), 1, [roled])
    assert _reasons(bindings) == ["external"]


def test_the_COUNTING_identity_rule_is_still_passed_over(walked):
    """The negative half first (GUIDELINES §10), and it is the half that did NOT move.
    `last` picks one argument by counting which overload was called — `record_wrappers`'
    descriptor discrimination — and no arm of this walk reads it, so the position answers
    exactly what an empty table leaves it at. The engines read that spelling as they
    always have.

    This test and the one below were ONE test asserting both rules were passed over, and
    splitting them is the whole visible change: `all_strings` moved, `last` did not, and a
    loop over the two could not say so."""
    entry = {**_OF_TWO_IDENTITY, "arg": "last"}
    bindings = _identified(walked, _symbol(_IDENTIFIED, "use", "()V"), 1, [entry])
    assert _reasons(bindings) == ["external"]


def test_the_PLURAL_identity_rule_answers_with_every_argument_of_its_producer(walked):
    """`all_strings` says the producer's result IS the collection of its own arguments, so
    `Name.of("a-project", "raw-notify")` answers TWICE at the position that consumes it.
    §1c's multiplicity is PATHS, and one `element-of` step per argument is what keeps the
    two answers two paths rather than one position carrying a list.

    **Until this arm existed the position answered `external`** — and that answer was wrong
    on its own terms rather than merely incomplete: `external` means "a producer outside
    what was scanned", true of `List.of`'s body, but the value is not in the body. It is in
    arguments the facts already carry at the call site, so the walk was asserting a miss it
    could have read. MEASURED on the shipped estate: three consuming positions answered
    `external` this way — `kafka-consumer`'s `subscribe(List.of(..))`, `kafka-streams`'
    `stream(List.of(..))` and `pekko-connectors-kafka`'s `plainSource(.., topics(..))`.

    The ORDER is the producer's own argument order, which is the order the engines publish
    a topic list in (`all_string_channels`: "in call order")."""
    entry = {**_OF_TWO_IDENTITY, "arg": "all_strings"}
    bindings = _identified(walked, _symbol(_IDENTIFIED, "use", "()V"), 1, [entry])
    assert [binding.slots[0].value for binding in bindings] == ["a-project", "raw-notify"]


def test_the_plural_rule_reads_a_VARARGS_producer_through_the_array_arm(walked):
    """**The two spellings of one topic list answer alike, and this is the half that could
    have needed a second expander and does not.** `Subscriptions.topics("a", "b")` and
    `Arrays.asList("a", "b")` are genuine varargs — ONE `array` argument in the facts
    (capability 9.15), never two positional ones — so `all_strings` resolves that single
    slot and `_elements` expands it, the same arm D00's array rule has always used.

    So nothing in the walk learns what a varargs call is, and the PATH is what shows the
    two arms composing: `argument 0 -> element 0`, the plural identity's step over
    `_elements`' own."""
    entry = {"owner": _NAME, "method": "of", "arg": "all_strings"}
    bindings = _identified(walked, _symbol(_IDENTIFIED, "varargs", "()V"), 1, [entry])
    assert [binding.slots[0].value for binding in bindings] == ["first-topic", "second-topic"]
    assert [binding.path for binding in bindings] == [
        ("argument 0", "element 0"),
        ("argument 0", "element 1"),
    ]


def test_a_HALF_READ_producer_keeps_what_it_read_plus_one_reason(walked):
    """**The readable member survives, and the user ruled it so on 2026-10-16.** A call's
    argument list is fixed, positional and complete at the call site, so
    `of("readable-topic", variable)` is a COMPLETE list of two with one unreadable member —
    not D00's partly-written array, where the MEMBERSHIP itself is uncertain. The readable
    topic is read from bytecode, not inferred, and dropping it would exclude a destination
    on inference (§8, "exclude only on proof") in the direction §8 says is hardest to
    notice: no wrong row is left behind and the reader cannot tell it was ever there.

    ONE trailing unresolved, never one per failed member, matching
    `shapes/arguments.all_string_channels` — and it carries the failing member's OWN
    reason, which is what makes the row actionable. This test asserted
    `["non_enumerable"]` when the arm first landed; both pins moved together with the
    ruling, which is why `test_call_engines.py`'s equivalent still passes untouched.

    The array arm is NOT changed by this: `Arrays.asList(arr)` reaches `_elements` through
    a reference, membership there really is uncertain, and `non_enumerable` still answers.
    """
    entry = {"owner": _NAME, "method": "of", "arg": "all_strings"}
    bindings = _identified(walked, _symbol(_IDENTIFIED, "partial", "()V"), 1, [entry])
    assert [(b.slots[0].value, b.slots[0].reason) for b in bindings] == [
        ("readable-topic", None),
        (None, "not_readable"),
    ]


def test_the_plural_rule_answers_a_producer_called_with_NOTHING_absent(walked):
    """`absent`, not a reason — the same statement `_elements` makes for an empty array and
    for the same reason D00 §5 gives: "called with no values" is the FACT, and it is the one
    place in this grammar where an empty value says something an absent key would not. A
    reason here would contradict the facts it was read from.

    This is also where the walk and the engines' shipped reader are known to differ —
    `all_string_channels` never returns zero rows and answers one unresolved tuple instead.
    MEASURED: 21 of the estate's 27 `all_strings` sites carry no string argument, and NONE
    of them is reached from a position a catalog asks about, so the difference is logged
    rather than reconciled here."""
    entry = {"owner": _NAME, "method": "of", "arg": "all_strings"}
    bindings = _identified(walked, _symbol(_IDENTIFIED, "empty", "()V"), 1, [entry])
    assert [binding.slots[0].kind for binding in bindings] == ["absent"]


def test_an_identity_entrys_arity_tells_two_overloads_apart(walked):
    """`arity` and `descriptor` are part of what an entry MATCHES on, which is what lets a
    discriminated entry and a bare one coexist in one table (`yaml_source.value_model`).
    Here the site is the ONE-argument overload and the entry names the two-argument one,
    so it must not answer — the platform's URI type is the shipped case, where a
    one-string constructor sits beside four whose argument 0 is the SCHEME."""
    discriminated = {**_OF_TWO_IDENTITY, "arity": 2}
    at_one = _symbol(_IDENTIFIED, "overload", "()V")
    assert _reasons(_identified(walked, at_one, 1, [discriminated])) == ["external"]
    assert [
        b.slots[0].value
        for b in _identified(walked, at_one, 1, [{"owner": _NAME, "method": "of", "arg": 0}])
    ] == ["sole"]


_CTOR_IDENTITY = {"owner": _NAME, "method": "<init>", "arg": 0}


def test_a_constructed_value_answers_the_type_symbol_when_nothing_identifies_it(walked):
    """The negative half first (GUIDELINES §10), and it is ruling T-3 itself: a declaration
    reference IS the value, so `new Name(…)` answers the concrete type it was built from —
    as a `symbol`, never as text. Every constructed type in this estate but TWO is this case
    — MEASURED, the constructions `_construction` finds AND an entry claims have exactly two
    producers, `URI`'s one-string constructor (8 values) and `Queue`'s (2); the other two
    reachable initialiser entries match no construction anywhere. Four is the count of
    reachable ENTRIES and not of types. The arm below must leave every other one exactly
    where it is."""
    [binding] = _bindings(walked, _symbol(_IDENTIFIED, "built", "()V"), 1)
    assert (binding.slots[0].literal_kind, binding.slots[0].value) == ("symbol", _NAME)


def test_an_identity_entry_reaches_a_CONSTRUCTOR_and_not_only_a_factory(walked):
    """**The arm could not reach a constructor at all until this test existed** (review
    round 1). `_entry` answered an `instance` argument with its type symbol BEFORE reading
    its `source`, so a constructed value never reached `_value` — and **eleven** of the
    twenty-five shipped identity entries name an initialiser, **four** of them reachable
    here at all (the rest carry a `role` or a rule-valued `arg`, which `_identified` passes
    over). One of the four is `java.net.URI`'s, through which two shipped catalogs publish a
    resolved address today. `new Name("x")` and `Name.of(…, "x")` are one question and must
    answer alike."""
    bindings = _identified(walked, _symbol(_IDENTIFIED, "built", "()V"), 1, [_CTOR_IDENTITY])
    assert [(b.slots[0].literal_kind, b.slots[0].value) for b in bindings] == [
        ("string", "built-notify")
    ]


def test_an_identity_entrys_descriptor_tells_two_constructors_apart(walked):
    """`descriptor` is what separates two one-argument constructors of one type, which
    `arity` cannot — `ContainerProperties(String...)` beside `ContainerProperties(Pattern)`
    is the shipped pair, and both shipped `ContainerProperties`/`ConsumerProperties` entries
    carry one. The entry names the `(String)` form; the site is the `(String[])` one, so it
    must answer the type symbol and not the string that constructor was handed."""
    discriminated = {**_CTOR_IDENTITY, "descriptor": _CTOR_ONE}
    at_array = _symbol(_IDENTIFIED, "built_other", "()V")
    [turned_away] = _identified(walked, at_array, 1, [discriminated])
    assert turned_away.slots[0].literal_kind == "symbol"
    [matched] = _identified(walked, at_array, 1, [{**_CTOR_IDENTITY, "descriptor": _CTOR_ARRAY}])
    assert matched.slots[0].value == "other-notify"


@pytest.mark.pins("values.a-construction-hands-nothing-back")
def test_a_call_that_hands_something_back_is_not_a_construction(walked):
    """**The fabrication this arm nearly shipped, found by measuring the estate rather than
    by reading the code.** `session.createProducer(session.createQueue("raw-audit"))` holds
    its `Session` in a FIELD, so that value has no producer edge either — and the first call
    it is the receiver of is `createQueue`, which an identity entry names. Read as the
    session's construction, the answer was `raw-audit`: a queue name published as the
    identity of a connection, at `resolved`, which is spec §7's one failure.

    A construction hands nothing back — D00 §5's "result is null for a void one", which is
    why `produced_by` carries no edge for one — and `createQueue` hands back a `Queue`. So
    the value stays unread, and the reason is the one the pre-existing rule already gave it:
    a call was made ON it before it was used and nothing says what that call wrote."""
    entry = {"owner": _NAME, "method": "of", "arg": 0}
    bindings = _identified(walked, _symbol(_IDENTIFIED, "borrowed", "()V"), 1, [entry])
    assert _reasons(bindings) == ["escapes"]
    assert [binding.slots[0].value for binding in bindings] == [None]


def test_a_value_written_to_between_its_construction_and_its_use_escapes(walked):
    """§1d's `escapes`, at a constructor — the rule still declines here, which is what makes
    the test above evidence of anything (GUIDELINES §10).

    **And the window opens at the CONSTRUCTION, which it did not before.** `produced_by` is
    read off `call_sites.result` and an initialiser has none, so a constructed value had no
    producer ordinal at all and the window opened before its own construction: every
    `new Thing(x)` later used answered `escapes` on the constructor itself. How many
    positions that moved, and how many of them a catalog asks about, is a measured figure
    and lives in one place — `docs/research/2026-09-23-value-walk-measurement.md` §6.3 —
    which every other site cites rather than copying. *This docstring carried a figure of
    its own until 2026-09-23 and it was the one that round re-derived and retracted.*

    Unidentified, the slot answers the type symbol and never reaches the window at all —
    T-3's answer, and the pairing that shows the refusal below belongs to the arm."""
    site = _symbol(_IDENTIFIED, "mutated", "()V")
    assert [b.slots[0].literal_kind for b in _bindings(walked, site, 2)] == ["symbol"]
    identified = _identified(walked, site, 2, [_CTOR_IDENTITY])
    assert _reasons(identified) == ["escapes"]
    assert [binding.slots[0].value for binding in identified] == [None]


def test_a_value_the_facts_name_nothing_for_is_unresolved_not_readable(walked):
    """§1d's `not_readable`: the producer is there and its value cannot be named. Today
    every miss collapses into one word; this is the one that keeps that meaning, so the
    other five can mean something narrower."""
    bindings = _bindings(walked, _symbol(_UNREAD, "use", "()V"), 0)
    assert _reasons(bindings) == ["not_readable"]


def test_a_lambda_argument_answers_not_readable_rather_than_a_body_symbol(walked):
    """`value_edges.sql` rules on this in its `names_declaration` arm: a lambda names a
    BODY, not a declaration whose value can be identified, and a walk handed that symbol
    would have a method descriptor where it asked for a value."""
    bindings = _bindings(walked, _symbol(_UNREAD, "use", "()V"), 1)
    assert _reasons(bindings) == ["not_readable"]
    assert [b.slots[0].value for b in bindings] == [None]


def test_a_value_the_code_states_is_not_there_is_absent_rather_than_a_miss(walked):
    """`absent` (ruled 2026-09-23): the code STATES there is no value — an explicit null,
    and a zero-length varargs call. D00 §5 draws this line itself for the empty element
    list ("the empty list is the fact ... 'called with no values' is a different statement
    from 'the array could not be read'"), so answering `non_enumerable` there would call a
    known-empty thing ambiguous and contradict the facts it was read from.

    A resolved answer, not a reason: a consumer told `not_readable` would go looking for a
    value that is not there to be found."""
    for method, ordinal in (
        (_symbol(_UNREAD, "use", "()V"), 2),
        (_symbol(_ARRAYS, "none", "()V"), 0),
    ):
        bindings = _bindings(walked, method, ordinal)
        assert [(b.slots[0].kind, b.slots[0].value, b.slots[0].reason) for b in bindings] == [
            ("absent", None, None)
        ], f"{method}@{ordinal}"


def test_a_walk_that_returns_to_a_position_on_its_own_path_is_unresolved_cycle(walked):
    """§1d's `cycle`, which is also the termination proof: `ping` hands its parameter to
    `pong`, `pong` hands it back, and the walk answers rather than running forever."""
    bindings = _bindings(walked, _symbol(_LOOP, "ping", _TAKES_STRING), 1)
    assert _reasons(bindings) == ["cycle"]


def test_an_assembled_address_is_carried_verbatim_and_never_evaluated(walked):
    """§1b's `expression`, and §8.2's line: the template is what the facts carry, so the
    walk hands it back as written. It is never a `literal` — §6 keeps a computed string
    out of this repository — and a consumer reading literals sees nothing here."""
    bindings = _bindings(walked, _symbol(_ASSEMBLER, "call", "()V"), 0)
    assert [(b.slots[0].kind, b.slots[0].value) for b in bindings] == [("expression", "/orders/{}")]
    assert _reasons(bindings) == [None]


def test_a_concat_of_source_literals_joins_into_one_literal(walked):
    """Ruling 1, granted by the user 2026-10-17: *"join them when every single piece is a
    fixed string typed into the source code."*

    Nothing is reverse-engineered. javac emits one `invokedynamic` plus a recipe, the
    extractor already turns that recipe into a template with `{}` per runtime operand
    (and already substitutes the bootstrap's own constants, `\u0002`), and the operands
    are the concat site's OWN arguments — `domain/facts.py`: *"What FILLS the hole is the
    concat site's own call-site fact, reached by `source` -> `result`."* This joins what
    the facts already hold.

    It answers `literal`, not `expression`, because the result IS a fixed string the code
    states — the thing a catalog reading a destination can use."""
    bindings = _bindings(walked, _symbol(_JOINER, "call", "()V"), 1)
    assert [(b.slots[0].kind, b.slots[0].value) for b in bindings] == [
        ("literal", "http://host/orders")
    ]
    assert [b.slots[0].literal_kind for b in bindings] == ["string"]


def test_two_holes_are_filled_in_order(walked):
    """The template is split on its holes and interleaved, never substituted one hole at a
    time: a resolved operand that itself contains `{}` would otherwise be re-scanned and
    the second hole filled from the first operand's text."""
    bindings = _bindings(walked, _symbol(_TWO_HOLES, "call", "()V"), 1)
    assert [b.slots[0].value for b in bindings] == ["/alpha/middle/omega"]


def test_a_concat_fills_the_holes_it_can_and_leaves_the_rest_as_holes(walked):
    """Spec 2026-10-18 §3, replacing an all-or-nothing rule that discarded what WAS read.

    One operand is a source literal and the other a method PARAMETER. Until 2026-10-18
    this answered the template untouched — `{}orders/{}` — on the reasoning that a
    half-filled address is a claim about a string nobody wrote. That reasoning was right
    about the ADDRESS and wrong about the answer: `http://host/orders/{}` claims no
    address, it states the part that was read and prints the part that was not as a hole.

    `OI-143` is what made the difference matter. `apolloconfig/apollo` funnels 64 calls
    into `restTemplate.exchange(parseHost(service) + path, …)`, a template of `{}{}` whose
    host hole never resolves — so all-or-nothing discarded 64 known paths to avoid
    half-stating one address.

    **`expression`, never `literal`, and that is the safety.** A partly-filled template is
    not a value the code states, and `channel_of_answer` refuses an expression — so no
    messaging catalog can read one as a destination. A broker resolves a destination it is
    GIVEN, and half of one is not a destination."""
    bindings = _bindings(walked, _symbol(_HALF_JOINER, "call", _TAKES_STRING), 1)
    assert [(b.slots[0].kind, b.slots[0].value) for b in bindings] == [
        ("expression", "http://host/orders/{}")
    ]


def test_a_receiver_is_a_slot_like_any_other(walked):
    """§1b: one entry point, not two. The receiver is resolved by the same walk as an
    argument — here through the returns of the call that produced it — and a binding
    carries it under the one key that is not an index."""
    bindings = _bindings(walked, _symbol(_RECEIVING, "use", "()V"), 1)
    assert [b.slots[RECEIVER].value for b in bindings] == [_REGISTRY_IMPL]
    assert [b.slots[0].value for b in bindings] == ["x"]


def test_a_declaration_answers_with_a_symbol_that_no_reader_can_mistake_for_a_string(walked):
    """A class reference IS the value (`value_edges.sql`'s `names_declaration` arm), and
    the answer carries the symbol. It must not carry it as a `string` literal: a catalog
    reading a destination out of a slot would take `com/acme/…#` for an address, which is
    a fabrication of exactly the kind §7 says this work's whole risk is."""
    bindings = _bindings(walked, _symbol(_REGISTRAR, "register", _PAIR), 0)
    kinds = {(b.slots[1].kind, b.slots[1].literal_kind) for b in bindings}
    assert kinds == {("literal", "symbol")}
    assert {(b.slots[0].kind, b.slots[0].literal_kind) for b in bindings} == {("literal", "string")}


def test_the_walk_follows_a_chain_as_deep_as_the_code_goes(walked):
    """§3a: no cap in v1, and Task 4's measurement is what decides whether one is ever
    needed. Four methods deep is past every "one hop" this codebase has ever declared —
    seven of them, in eighteen places (§0) — and the value still arrives."""
    bindings = _bindings(walked, _symbol(_DEEP, "three", _TAKES_STRING), 0)
    assert [b.slots[0].value for b in bindings] == ["deep"]
    assert [len(b.path) for b in bindings] == [3]


def test_one_position_reached_two_ways_keeps_the_two_paths_apart(walked):
    """**The memo's key, measured.** `mid` is reached through `left` and through `right`,
    and both wrappers are called by `top` — so `top`'s parameter is resolved twice, on two
    paths that disagree about which call reached `mid`.

    Memoise on the position ALONE and the second walk is handed the first one's answer,
    trail and all: both bindings then claim the path through `left`, which is a row
    asserting that a value arrived by a call it did not arrive by. That is M-1's
    fabrication one level down, and this is the only test here that sees it — the helper
    test above passes under a position-only memo, because there each position is resolved
    exactly once."""
    top = _symbol(_DIAMOND, "top", _TAKES_STRING)
    bindings = _bindings(walked, _symbol(_DIAMOND, "mid", _TAKES_STRING), 0)
    assert [b.path for b in bindings] == [
        (
            f"{_symbol(_DIAMOND, 'start', '()V')}@0",
            f"{top}@0",
            f"{_symbol(_DIAMOND, 'left', _TAKES_STRING)}@0",
        ),
        (
            f"{_symbol(_DIAMOND, 'start', '()V')}@0",
            f"{top}@1",
            f"{_symbol(_DIAMOND, 'right', _TAKES_STRING)}@0",
        ),
    ]
    assert [b.slots[0].value for b in bindings] == ["alpha", "alpha"]


def test_a_bridge_over_an_instance_method_answers_the_siblings_own_parameters(bridged):
    """**The Critical this round found, pinned at the exact shape it was found in.** A
    `bound_to_parameter` edge pairs a PROJECTED callee — the function the bridge stands for
    — with a RAW slot index, so a walk reading raw `call_sites` was handed the bridge's
    leading receiver for the sibling's parameter 0: `com/acme/orders/values/Api#`, a type
    symbol where a string belongs, IN RANGE so nothing caught it. That is the fabrication
    `literal_kind: symbol` exists to prevent, arriving through another door.

    Reading the PROJECTION fixes the correspondence rather than papering over it: the
    callee and the argument list then come from one row, so the callee's parameter *p* is
    that row's slot *p*. The assertion is on both parameters, and on the value NOT being
    the receiver, because a walk that answered a reason here would also pass a test that
    only checked "not the receiver"."""
    bindings = _bindings(bridged[0], _symbol(_API, "greet", _GREET), 0)
    assert [(b.slots[0].kind, b.slots[0].value) for b in bindings] == [("literal", "y")]
    assert [b.slots[0].value for b in bindings] != [_API], "the bridge's receiver, not p0"
    second = _bindings(bridged[0], _symbol(_API, "greet", _GREET), 1)
    assert [(b.slots[0].kind, b.slots[0].value) for b in second] == [("literal", False)]


def test_a_defaulted_parameter_is_a_reason_and_never_the_value_the_bridge_pushed(bridged):
    """The second shape of the same cause. With the mask set, the caller supplied nothing
    for parameter 1 and the projection marks the slot `defaulted`; the RAW row still holds
    the `0`/`false` the bridge pushed, which a walk reading it would publish as the value.
    A parameter that takes its declared default is a reason, not a literal — and not
    `absent` either, which would claim the code states there is no value."""
    bindings = _bindings(bridged[2], _symbol(_API, "greet", _GREET), 1)
    assert [(b.slots[0].kind, b.slots[0].reason) for b in bindings] == [
        ("unresolved", "not_readable")
    ]
    # The parameter the caller DID supply still resolves, so this is a narrow refusal.
    supplied = _bindings(bridged[2], _symbol(_API, "greet", _GREET), 0)
    assert [b.slots[0].value for b in supplied] == ["y"]


def test_a_raw_row_handed_in_at_the_front_door_is_projected_before_it_is_read(bridged):
    """**The Critical, one level out** (fix round 2). The walk's internal reads were fixed
    by reading the projection; `resolve_site` itself still read whatever row it was handed,
    so a caller passing the RAW row for a bridge call got the bridge's receiver as slot 0 —
    `com/acme/orders/values/Api#`, the same fabrication, at the exact function a consumer
    is about to be wired into.

    The fix is to project inside rather than to document a requirement: a rule every future
    caller must remember is a cause left in place. The row handed in names the site; the
    walk resolves the projected row for it, so the raw arity of five collapses to the
    sibling's two and slot 0 is the argument the caller actually wrote."""
    raw = [
        row
        for row in bridged[0].query("call_sites")
        if row["caller"] == _symbol(_HANDLER, "handle", _HANDLE) and row["ordinal"] == 0
    ]
    assert len(raw) == 1 and len(raw[0]["arguments"]) == 5, "the fixture's raw row"
    bindings = resolve_site(bridged[0], dict(raw[0]))
    # The sibling's two parameters plus the receiver the projection lifted OUT of slot 0 —
    # never five slots, and never the receiver standing in for parameter 0.
    assert [set(b.slots) for b in bindings] == [{0, 1, RECEIVER}]
    assert [(b.slots[0].kind, b.slots[0].value) for b in bindings] == [("literal", "y")]
    assert [b.slots[0].value for b in bindings] != [_API], "the bridge's receiver"
    assert [(b.slots[1].kind, b.slots[1].value) for b in bindings] == [("literal", False)]


def test_a_value_returned_through_a_bridge_reads_the_siblings_arguments(bridged):
    """The FORWARD crossing over the same shape, which rests on the same invariant and
    would have carried the same defect. `label` hands its own parameter back, so the walk
    descends into its return and the frame it pushes — the site it descended through — is
    what answers `label`'s parameter 0. That site is a bridge call: read raw, its slot 0 is
    the receiver; read projected, it is the `"z"` the caller wrote."""
    bindings = _bindings(bridged[0], _symbol(_HANDLER, "read", _READ), 1)
    assert [(b.slots[0].kind, b.slots[0].value) for b in bindings] == [("literal", "z")]


def test_the_reasons_are_the_closed_set_the_design_declares(walked):
    """§1d is a CLOSED vocabulary, and §3a keeps `fan_out` and `depth` out of it until a
    measurement asks for them. A seventh word added here without that ruling is the thing
    this test exists to fail on."""
    assert set(REASONS) == {
        "not_readable",
        "non_enumerable",
        "escapes",
        "no_writer",
        "external",
        "cycle",
    }


def test_an_index_built_once_answers_what_a_fresh_one_answers(walked):
    """§8.7: the walk reads five queries to build its index, and a caller resolving many
    positions builds it once. The two paths must answer identically, or the fast one is a
    different operation wearing the same name."""
    index = value_index(walked)
    site = _at(walked, _symbol(_REGISTRAR, "register", _PAIR), 0)
    assert resolve_site(walked, site, index) == resolve_site(walked, site)


def test_every_hand_built_symbol_is_module_prefixed():
    """OI-4's own remedy, asserted rather than trusted: a fixture that spelled a caller
    or a callee bare would exercise a join this walk does not actually perform."""
    for fact in _facts():
        for symbol in (getattr(fact, "symbol", None), getattr(fact, "caller", None)):
            if symbol is not None:
                assert str(symbol).startswith(_MODULE)


def test_the_fixture_is_loaded_at_all(walked: DuckDbWorkspace, tmp_path: Path):
    """The OI-4 count check `test_return_flow.py` puts first: a join that matched nothing
    would leave every assertion above vacuously green."""
    assert walked.query("value_edges")
    assert {str(row["kind"]) for row in walked.query("value_edges")} >= {
        "produced_by",
        "returned_by",
        "read_from_binding",
        "bound_to_parameter",
        "names_declaration",
    }


# ---------------------------------------------------------------------------
# Shadow mode (spec §7a) and the `value_resolutions` table (§3d)
# ---------------------------------------------------------------------------

# One catalog, asking about one slot of one method — the smallest thing that is a real
# ask. `Registry#one` is called from eight of the fixture's arms above, and between them
# they answer a literal, several literals on several paths, and four of §1d's six reasons,
# so the shadow rows this produces exercise both outcomes without a catalog invented to
# produce each.
_ASKING = Catalog(
    id="values-probe",
    style="single_call",
    protocol="jms",
    direction="outbound",
    requires=(),
    matches={"methods": [{"owner": "com.acme.orders.values.Registry", "method": "one", "arg": 0}]},
    source=Path("values-probe.yml"),
)

# The three tables §3c diffs, and the three §7a promises shadow mode does not move.
_PUBLISHED = ("endpoints", "endpoint_metadata", "shapes")


def _shadow_rows(workspace: DuckDbWorkspace) -> list[dict[str, Any]]:
    record_value_resolutions(Resolve(workspace, [_ASKING], shadow=True))
    return [dict(row) for row in workspace.query("value_resolutions")]


def test_shadow_mode_records_what_it_would_resolve_and_publishes_nothing(walked):
    """**Spec §7a, and the test that is the point of the task.** The whole risk of this
    work is that a conversion is a new ASSERTION — §3c's diff catches movement and not
    wrongness, because a wrong address looks exactly like a right one in a diff. Shadow
    mode makes every candidate reviewable as data before a row changes, which is worth
    nothing unless it is true that no row changes.

    Both halves are asserted together deliberately. A recorder that wrote its rows by
    deriving them would pass the first assertion and fail the second, and a recorder that
    ran nothing would pass the second and fail the first.
    """
    before = {name: walked.query(name) for name in _PUBLISHED}
    rows = _shadow_rows(walked)
    assert {row["outcome"] for row in rows} == {"would_resolve", "unresolved"}
    for name in _PUBLISHED:
        assert walked.query(name) == before[name], name


def test_a_would_resolve_row_carries_the_value_it_would_publish(walked):
    """§7a's "reviewable as data" is the whole deliverable, and a row saying only THAT a
    position would resolve is not reviewable: the reviewer's question is whether the
    address is right. `Publisher#publish`@1 reads a value returned by a callee with two
    `return` statements, so it is two paths and two candidate claims — the multiplicity
    §1c keeps rather than picking one of."""
    rows = [
        row
        for row in _shadow_rows(walked)
        if row["caller"] == _symbol(_PUBLISHER, "publish", "()V") and row["ordinal"] == 1
    ]
    assert [(row["outcome"], row["answer_kind"], row["value"]) for row in rows] == [
        ("would_resolve", "literal", "orders"),
        ("would_resolve", "literal", "orders-fast"),
    ]
    assert {row["literal_kind"] for row in rows} == {"string"}
    assert [row["path"] for row in rows] == [
        f"{_symbol(_NAMES, 'pick', _MAKES_STRING)} returns 0",
        f"{_symbol(_NAMES, 'pick', _MAKES_STRING)} returns 1",
    ]


def test_an_unresolved_row_carries_the_reason_and_no_value(walked):
    """§1d's vocabulary is decoration unless something records it (§3d), and this table is
    the something. Four of the six reasons are reachable from this one catalog's ask, each
    naming a different thing a reader can act on: "we cannot see the jar" is not "the code
    branches", and today both collapse into one word."""
    rows = [row for row in _shadow_rows(walked) if row["outcome"] == "unresolved"]
    assert {row["reason"] for row in rows} >= {"external", "not_readable", "escapes", "no_writer"}
    assert {row["value"] for row in rows} == {None}
    assert {row["answer_kind"] for row in rows} == {"unresolved"}


def test_the_table_is_bounded_by_what_catalogs_ask_not_by_the_facts(walked):
    """**§3d's bound, and the thing that makes the table readable at all.** What the bound
    is worth estate-wide is measured in
    `docs/research/2026-09-23-value-walk-measurement.md` §2 and is cited rather than
    repeated here — this test asserts the bound's SHAPE, not its estate-wide size. Here the
    one catalog asks about slot 0 of `Registry#one` and nothing else, so every row names
    that method — a writer that had lost the bound and emitted a row per fact would fail
    this on the fixture's other sixty-odd argument positions."""
    rows = _shadow_rows(walked)
    assert rows
    assert {row["slot"] for row in rows} == {"0"}
    assert {row["catalog"] for row in rows} == {"values-probe"}
    asked = {
        (str(site["caller"]), int(str(site["ordinal"])))
        for site in effective_call_sites(walked)
        if str(site["owner"]) == _REGISTRY and str(site["name"]) == "one"
    }
    assert {(row["caller"], row["ordinal"]) for row in rows} == asked


def test_shadow_rows_do_not_survive_an_ordinary_analysis(walked):
    """The reset is unconditional, and that is not tidiness. A workspace analysed once
    with `--shadow` and again without it would otherwise keep the first run's review list
    — rows describing a walk this analysis did not run, against sites it may have moved.
    `reachability` shipped without its reset and doubled every row on a second analyze;
    this is the same defect, caught before it shipped."""
    assert _shadow_rows(walked)
    record_value_resolutions(Resolve(walked, [_ASKING], shadow=False))
    assert walked.query("value_resolutions") == []


def test_shadow_mode_asks_about_a_position_no_catalog_names_and_records_nothing(walked):
    """The bound, from the other side: a catalog that asks about nothing this workspace
    calls writes no row at all. An empty table is the honest answer, not a defect — the
    same shape §3b names as its precedent (eight catalogs declared `metadata_from` on
    `orders-quarkus` and zero annotation walks ran)."""
    asks_nothing = Catalog(
        id="asks-nothing",
        style="single_call",
        protocol="jms",
        direction="outbound",
        requires=(),
        matches={"methods": [{"owner": "com.acme.nowhere.Absent", "method": "gone", "arg": 0}]},
        source=Path("asks-nothing.yml"),
    )
    record_value_resolutions(Resolve(walked, [asks_nothing], shadow=True))
    assert walked.query("value_resolutions") == []


# --- Capability 9.19: a merged value with a common root (spec 2026-10-21) ---------------


@pytest.mark.pins("values.a-MERGE-is-read-not-skipped")
@pytest.mark.pins("values.a-rooted-merge-is-INEXACT-never-exact")
def test_a_merge_of_a_parameter_and_a_call_on_it_resolves_to_every_caller_inexactly(walked):
    """§3b. `send`'s consumer sees the parameter OR `substring`'s result, and `substring`'s
    own site says its receiver IS that parameter — so both candidates are the same value,
    possibly re-rendered. The walk answers the parameter, crosses to both callers (ruling
    1's multiplicity: two bindings, one literal each) and marks every answer INEXACT,
    because what `substring` did to the text was never read. Nothing here knows what
    `substring` is; the same facts with `trim` in its place answer identically."""
    bindings = _bindings(walked, _symbol(_WRAPPER, "send", _TAKES_STRING), 1)
    answers = sorted((str(b.slots[0].value), b.slots[0].inexact) for b in bindings)
    assert answers == [("/a", True), ("b", True)]
    assert all(b.slots[0].kind == "literal" for b in bindings)


@pytest.mark.pins("values.a-merge-without-a-ROOT-is-never-picked-from")
@pytest.mark.pins("values.a-BRANCH-between-literals-is-narrowed")
def test_a_merge_of_two_literals_has_no_root_and_picks_neither(walked):
    """Ruling 1, held: two literals on two branches are two possible values and no single
    one, so the walk picks neither. Re-pinned by ruling 7 (2026-10-29): it now LISTS both,
    each `narrowed` — one of these runs, which one is not known — where it answered
    `non_enumerable` with the candidates left in the fact."""
    bindings = _bindings(walked, _symbol(_FORKED, "pick", _TAKES_STRING), 0)
    assert sorted((b.slots[0].value, b.slots[0].narrowed) for b in bindings) == [
        ("/a", True),
        ("/b", True),
    ]


@pytest.mark.pins("values.a-BRANCH-between-literals-is-narrowed")
def test_a_branch_between_two_class_literals_is_narrowed(walked):
    """Ruling 7: `return c ? A.class : B.class` answers both symbols, each `narrowed`, on
    the one path through `kind`'s return — D00's word for "one of these runs", the same
    word `dispatch.py` uses for several bodies. Neither is exact and neither is dropped."""
    bindings = _bindings(walked, _symbol(_FORKED, "use", "()V"), 1)
    answers = sorted(
        (b.slots[0].kind, b.slots[0].literal_kind, b.slots[0].value, b.slots[0].narrowed)
        for b in bindings
    )
    assert answers == [
        ("literal", "symbol", _BILLING_WORKER, True),
        ("literal", "symbol", _ORDER_WORKER, True),
    ]
    # One path through `kind`'s return, told apart only by WHICH candidate it took (fix
    # round 1): the branch is a choice the path records, like a caller or a return.
    assert sorted(b.path[0] for b in bindings) == ["branch 0", "branch 1"]
    assert len({b.path[1:] for b in bindings}) == 1


@pytest.mark.pins("values.a-BRANCH-is-one-choice-per-path")
@pytest.mark.pins("values.a-template-filled-from-a-branch-is-NARROWED")
def test_one_branch_read_twice_is_never_paired_with_itself_crosswise(walked):
    """M-1 for branches: `p + "/x" + p` with `p = c ? "/a" : "/b"` is `/a/x/a` or
    `/b/x/b`. `/a/x/b` would pair two choices of ONE branch that no run makes together;
    the branch is a crossing on the path, so `_combine` refuses it. Each template is
    `narrowed`: it was filled from a branch, and which one runs is not known."""
    bindings = _bindings(walked, _symbol(_FORKED, "twice", "()V"), 1)
    assert sorted((b.slots[0].kind, b.slots[0].value, b.slots[0].narrowed) for b in bindings) == [
        ("literal", "/a/x/a", True),
        ("literal", "/b/x/b", True),
    ]


def test_two_independent_branches_on_one_site_pair_every_way(walked):
    """`pair(c ? "/a" : "/b", d ? Order.class : Billing.class)`: two branches with different
    candidates, and nothing in the facts says they test the same condition, so all four
    pairings survive — each slot `narrowed`, never `resolved`. Were they the same branch
    (the test above), only the two coherent pairings would."""
    bindings = _bindings(walked, _symbol(_FORKED, "two", "()V"), 0)
    assert sorted(
        (b.slots[0].value, b.slots[1].value, b.slots[0].narrowed, b.slots[1].narrowed)
        for b in bindings
    ) == [
        ("/a", _BILLING_WORKER, True, True),
        ("/a", _ORDER_WORKER, True, True),
        ("/b", _BILLING_WORKER, True, True),
        ("/b", _ORDER_WORKER, True, True),
    ]


@pytest.mark.pins("values.a-BRANCH-with-an-unreadable-candidate-stays-non-enumerable")
def test_a_branch_whose_candidate_reads_no_literal_stays_non_enumerable(walked):
    """A candidate of a literal KIND that answers no literal — `class` with no symbol, here
    `not_readable` — leaves the set incomplete, so the merge is ONE `non_enumerable` and
    never a `narrowed` list carrying an unresolved member."""
    bindings = _bindings(walked, _symbol(_FORKED, "unreadable", "()V"), 0)
    assert [(b.slots[0].kind, b.slots[0].reason, b.slots[0].narrowed) for b in bindings] == [
        ("unresolved", "non_enumerable", False)
    ]


def test_a_branch_with_a_non_literal_stays_non_enumerable(walked):
    """Ruling 7 is about literals only: `c ? "x" : s.trim()` has a call on one branch and
    no root (`"x"` is not what `trim` was called on), so it stays ONE `non_enumerable`."""
    bindings = _bindings(walked, _symbol(_FORKED, "mixed", _TAKES_STRING), 1)
    assert [(b.slots[0].kind, b.slots[0].reason) for b in bindings] == [
        ("unresolved", "non_enumerable")
    ]


def test_a_shared_root_merge_is_still_inexact(walked):
    """`x` or `f(x)` is unchanged by ruling 7: the root, through every caller, `inexact`
    and never `narrowed` — the branch is one value possibly re-rendered, not several."""
    bindings = _bindings(walked, _symbol(_WRAPPER, "send", _TAKES_STRING), 1)
    assert sorted(
        (str(b.slots[0].value), b.slots[0].inexact, b.slots[0].narrowed) for b in bindings
    ) == [("/a", True, False), ("b", True, False)]


def test_a_merge_with_a_call_that_is_not_on_the_root_has_no_root(walked):
    """The root check reads the producing site's receiver and arguments and nothing else:
    `make()` takes nothing and is called on nothing, so its result is not a rendering of
    the parameter beside it, and the merge is a genuine fork."""
    assert _reasons(_bindings(walked, _symbol(_FORKED, "other", _TAKES_STRING), 1)) == [
        "non_enumerable"
    ]


_INEXACT = Answer(kind="literal", value="/billing/ledger", literal_kind="string", inexact=True)
_EXACT = Answer(kind="literal", value="/billing/ledger", literal_kind="string")
_NARROWED = Answer(kind="literal", value="/billing/ledger", literal_kind="string", narrowed=True)


@pytest.mark.pins("shapes.an-INEXACT-address-publishes-at-partial")
def test_an_inexact_address_publishes_at_partial():
    """What `inexact` does downstream (§3b): a url reader publishes the text at `partial`
    — the word the resolution set has for "part of this address was read" — where the same
    text read exactly publishes at `resolved`."""
    assert url_of_answer(_INEXACT) == (None, "/billing/ledger", "partial")
    assert url_of_answer(_EXACT) == (None, "/billing/ledger", "resolved")


@pytest.mark.pins("shapes.an-INEXACT-channel-is-refused")
def test_an_inexact_channel_is_refused():
    """A channel reader refuses an inexact literal, because a broker resolves a destination
    it is GIVEN and a name some call may have re-rendered is not one."""
    assert channel_of_answer(_INEXACT) == (None, None, "unresolved")
    assert channel_of_answer(_EXACT) == (None, "/billing/ledger", "resolved")


@pytest.mark.pins("shapes.a-NARROWED-address-publishes-at-narrowed")
def test_a_narrowed_url_is_published_at_narrowed():
    """Ruling 7 downstream: a url read off one branch of several literals is published at
    `narrowed` — the candidate set is complete, which one is sent is not known — never at
    `resolved`."""
    assert url_of_answer(_NARROWED) == (None, "/billing/ledger", "narrowed")


@pytest.mark.pins("shapes.a-NARROWED-channel-publishes-at-narrowed")
def test_a_narrowed_channel_is_published_at_narrowed():
    """A channel read off one branch of several is published as a url is: the names are all
    known, which one is sent is not, so `narrowed` and never `resolved`."""
    assert channel_of_answer(_NARROWED) == (None, "/billing/ledger", "narrowed")
    assert channel_of_answer(_expression("${orders.topic}", narrowed=True)) == (
        None,
        "${orders.topic}",
        "narrowed",
    )


def _expression(value: str, **marks: bool) -> Answer:
    return Answer(kind="expression", value=value, **marks)


@pytest.mark.parametrize("key", ["${orders.topic}", "${T:-orders}", "${ENV}-orders"])
def test_a_channel_the_deployment_sets_is_its_key(key):
    """A `@Value("${orders.topic}")` field and an environment read are one value: published
    whole, as `url_of_answer` publishes an address read so."""
    assert channel_of_answer(_expression(key)) == (None, key, "resolved")


@pytest.mark.parametrize(
    "answer",
    [
        _expression("${ENV}-{x}"),
        _expression("orders-{}"),
        _expression("${orders.topic}", inexact=True),
    ],
    ids=["a part not read", "no key", "inexact"],
)
def test_a_channel_key_not_known_whole_is_refused(answer):
    assert channel_of_answer(answer) == (None, None, "unresolved")


@pytest.mark.pins("path_prefix.a-NARROWED-prefix-is-refused")
def test_a_narrowed_path_prefix_is_refused():
    """A prefix table maps ONE prefix to a pattern; "one of these" is not one, so a narrowed
    key is refused as the `non_enumerable` it replaced was (ruling 7)."""
    assert prefix_installers._text(_EXACT) == "/billing/ledger"
    assert prefix_installers._text(_NARROWED) is None


@pytest.mark.pins("fluent.a-NARROWED-assembled-address-is-never-resolved")
def test_a_narrowed_assembled_address_is_never_resolved():
    """`fluent` hands on a single `resolved` text as the chain's whole address; a narrowed
    one is a branch of several and says `narrowed` (ruling 7)."""
    assert fluent.urls._assembled_text(_EXACT) == (None, "/billing/ledger", "resolved")
    assert fluent.urls._assembled_text(_NARROWED) == (None, "/billing/ledger", "narrowed")


# --- OI-222: a field read on an object from outside what was scanned ------------------------
# `Row` holds `cron` (written only by its setter) and `zone` (written `"UTC"` by its
# constructor, and by its setter). `Defaults#make` builds its OWN row and sets both;
# `Reader#read(Row)` reads both off a row nobody in the module hands it.
_ROW = _PKG + "Row#"
_DEFAULTS = _PKG + "Defaults#"
_READER = _PKG + "Reader#"
_TAKES_ROW = "(Lcom/acme/orders/values/Row;)V"
_DEFAULT_CRON = "0 0 0 * * ?"
_LISTED_CRON = "0 * * * * ?"
_STATIC_ENDPOINT = "http://billing/"


def _setter(name: str, field: str) -> list[Fact]:
    """`void <name>(String v) { this.<field> = v; }` on `Row`."""
    return [
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(_ROW, name, _TAKES_STRING),
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _ROW,
            signature=Signature(
                parameters=[Parameter(name="v", type=TypeRef(symbol="java/lang/String#"))],
                returns=TypeRef(symbol="void#"),
            ),
            visibility="public",
        ),
        _void(_ROW, name, _TAKES_STRING),
        FieldWriteFact(
            document_id="doc_values",
            field=_ROW + field + ".",
            from_parameter=0,
            written_by=_symbol(_ROW, name, _TAKES_STRING),
        ),
    ]


def _unseen_facts() -> list[Fact]:
    init = _symbol(_ROW, "<init>", "()V")
    make = _symbol(_DEFAULTS, "make", "()V")
    read = _symbol(_READER, "read", _TAKES_ROW)
    facts: list[Fact] = [
        _type(_ROW),
        _type(_DEFAULTS),
        _type(_READER),
        _type(_REGISTRY),
        SymbolFact(
            document_id="doc_values",
            symbol=init,
            construct_kind=ConstructKind.CONSTRUCTOR,
            enclosing=_MODULE + _ROW,
            signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
            visibility="public",
        ),
        _void(_ROW, "<init>", "()V"),
        FieldWriteFact(
            document_id="doc_values",
            field=_ROW + "zone.",
            value=CallArgument(kind="string", value="UTC"),
            written_by=init,
        ),
        *_setter("setCron", "cron"),
        *_setter("setZone", "zone"),
    ]
    for getter, field in (("getCron", "cron"), ("getZone", "zone")):
        facts += [
            _declared(_ROW, getter, _MAKES_STRING),
            _returns(
                _ROW,
                getter,
                _MAKES_STRING,
                0,
                CallArgument(kind="field", symbol=_ROW + field + "."),
            ),
        ]
    # `Row row = new Row(); row.setCron(DEFAULT); row.setZone("PST"); one(row.getCron());`
    facts += [
        _declared(_DEFAULTS, "make", "()V"),
        _void(_DEFAULTS, "make", "()V"),
        _site(make, 0, (_ROW, "<init>", "()V"), kind="special", receiver=1),
        _site(
            make,
            1,
            (_ROW, "setCron", _TAKES_STRING),
            kind="virtual",
            receiver=1,
            arguments=[CallArgument(kind="string", value=_DEFAULT_CRON)],
        ),
        _site(
            make,
            2,
            (_ROW, "setZone", _TAKES_STRING),
            kind="virtual",
            receiver=1,
            arguments=[CallArgument(kind="string", value="PST")],
        ),
        _site(make, 3, (_ROW, "getCron", _MAKES_STRING), kind="virtual", receiver=1, result=5),
        _site(
            make,
            4,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=5)],
        ),
    ]
    # `Row r = new Row(); r.setCron("0 * * * * ?"); one(List.of(r).get(0).getCron());` — the
    # row passes through a library call this module did not scan (review, Major 1).
    listed = _symbol(_DEFAULTS, "listed", "()V")
    facts += [
        _declared(_DEFAULTS, "listed", "()V"),
        _void(_DEFAULTS, "listed", "()V"),
        _site(listed, 0, (_ROW, "<init>", "()V"), kind="special", receiver=1),
        _site(
            listed,
            1,
            (_ROW, "setCron", _TAKES_STRING),
            kind="virtual",
            receiver=1,
            arguments=[CallArgument(kind="string", value=_LISTED_CRON)],
        ),
        _site(
            listed,
            2,
            ("java/util/List#", "of", "(Ljava/lang/Object;)Ljava/util/List;"),
            arguments=[CallArgument(kind="unresolved", source=1)],
            result=2,
        ),
        _site(
            listed,
            3,
            ("java/util/List#", "get", "(I)Ljava/lang/Object;"),
            kind="interface",
            receiver=2,
            result=3,
        ),
        _site(listed, 4, (_ROW, "getCron", _MAKES_STRING), kind="virtual", receiver=3, result=5),
        _site(
            listed,
            5,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=5)],
        ),
    ]
    # `static String endpoint;` set by `static void configure(String v)`, which `boot()` calls
    # with a literal, and read through an instance getter on a row nobody passes in (review,
    # Major 2): a static field is one value for every reader.
    configure = _symbol(_ROW, "configure", _TAKES_STRING)
    boot = _symbol(_DEFAULTS, "boot", "()V")
    facts += [
        SymbolFact(
            document_id="doc_values",
            symbol=_MODULE + _ROW + "endpoint.",
            construct_kind=ConstructKind.FIELD,
            enclosing=_MODULE + _ROW,
            modifiers={"static": True},
        ),
        SymbolFact(
            document_id="doc_values",
            symbol=configure,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _ROW,
            signature=Signature(
                parameters=[Parameter(name="v", type=TypeRef(symbol="java/lang/String#"))],
                returns=TypeRef(symbol="void#"),
            ),
            visibility="public",
            modifiers={"static": True},
        ),
        _void(_ROW, "configure", _TAKES_STRING),
        FieldWriteFact(
            document_id="doc_values",
            field=_ROW + "endpoint.",
            from_parameter=0,
            written_by=configure,
        ),
        _declared(_ROW, "getEndpoint", _MAKES_STRING),
        _returns(
            _ROW,
            "getEndpoint",
            _MAKES_STRING,
            0,
            CallArgument(kind="field", symbol=_ROW + "endpoint."),
        ),
        _declared(_DEFAULTS, "boot", "()V"),
        _void(_DEFAULTS, "boot", "()V"),
        _site(
            boot,
            0,
            (_ROW, "configure", _TAKES_STRING),
            arguments=[CallArgument(kind="string", value=_STATIC_ENDPOINT)],
        ),
    ]
    # `void read(Row row) { one(row.getCron()); one(row.getZone()); one(row.getEndpoint()); }`,
    # called by nobody here.
    facts += [
        _declared(_READER, "read", _TAKES_ROW),
        _void(_READER, "read", _TAKES_ROW),
        _site(
            read,
            0,
            (_ROW, "getCron", _MAKES_STRING),
            kind="virtual",
            receiver_parameter=0,
            result=5,
        ),
        _site(
            read,
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=5)],
        ),
        _site(
            read,
            2,
            (_ROW, "getZone", _MAKES_STRING),
            kind="virtual",
            receiver_parameter=0,
            result=6,
        ),
        _site(
            read,
            3,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=6)],
        ),
        _site(
            read,
            4,
            (_ROW, "getEndpoint", _MAKES_STRING),
            kind="virtual",
            receiver_parameter=0,
            result=7,
        ),
        _site(
            read,
            5,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=7)],
        ),
    ]
    return facts


@pytest.fixture(scope="module")
def unseen(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    tmp_path = tmp_path_factory.mktemp("values_unseen")
    facts = tmp_path / "facts"
    write_fact_file(facts / "unseen.jsonl", _document(), straight_line(_unseen_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


def _values_and_reasons(workspace: DuckDbWorkspace, method: str, ordinal: int) -> list[tuple]:
    return sorted(
        (str(binding.slots[0].value), str(binding.slots[0].reason))
        for binding in _bindings(workspace, method, ordinal)
    )


@pytest.mark.pins("values.a-field-read-on-an-UNSEEN-object-borrows-no-other-objects-writes")
def test_a_field_read_on_an_object_from_outside_borrows_no_setters_value(unseen):
    """OI-222. `read`'s row comes from outside what was scanned, so the cron `make` set on
    its OWN row is not this row's: the answer is `external`, never `0 0 0 * * ?`."""
    read = _symbol(_READER, "read", _TAKES_ROW)
    assert _values_and_reasons(unseen, read, 1) == [("None", "external")]


@pytest.mark.pins("values.a-field-read-on-an-UNSEEN-object-borrows-no-other-objects-writes")
def test_what_the_constructor_writes_every_instance_holds_even_from_outside(unseen):
    """The constructor's `zone = "UTC"` holds for every `Row`, so it stays; `make`'s `PST`
    was set on another row and goes; and because a setter can change it, `external` stands
    beside `UTC` rather than the row reading `UTC` alone."""
    read = _symbol(_READER, "read", _TAKES_ROW)
    assert _values_and_reasons(unseen, read, 3) == [("None", "external"), ("UTC", "None")]
    # A default the row may have overwritten: the kept value is inexact, never `resolved`.
    [utc] = [
        binding.slots[0]
        for binding in _bindings(unseen, read, 3)
        if binding.slots[0].value == "UTC"
    ]
    assert utc.inexact


@pytest.mark.pins("values.an-object-a-LIBRARY-call-hands-back-is-not-from-outside")
def test_an_object_a_library_call_hands_back_is_not_from_outside(unseen):
    """Review, Major 1: the row `listed` builds passes through `List.of(r).get(0)`, whose
    body was not scanned. The library call hands it back, so it is not an object from
    outside, and the setter's value is still found."""
    listed = _symbol(_DEFAULTS, "listed", "()V")
    assert (_LISTED_CRON, "None") in _values_and_reasons(unseen, listed, 5)


@pytest.mark.pins("values.a-STATIC-field-is-never-read-as-an-unseen-objects")
def test_a_static_field_is_one_value_for_every_reader(unseen):
    """Review, Major 2: `endpoint` is static, set by a static method; read through an
    instance getter on a row from outside, it is still the value `boot` set."""
    read = _symbol(_READER, "read", _TAKES_ROW)
    assert (_STATIC_ENDPOINT, "None") in _values_and_reasons(unseen, read, 5)


def test_a_field_read_on_an_object_the_module_builds_is_read_as_before(unseen):
    """The near miss: `make` reads the cron off the row it built itself, which is not an
    object from outside, so the rule does not apply and the setter's value is found."""
    make = _symbol(_DEFAULTS, "make", "()V")
    assert (_DEFAULT_CRON, "None") in _values_and_reasons(unseen, make, 4)


_NODE = _PKG + "Node#"
_TAKES_NODE = "(Lcom/acme/orders/values/Node;)V"
_MAKES_NODE = "()Lcom/acme/orders/values/Node;"


def test_a_method_that_calls_itself_with_what_its_own_parameter_holds_ends(tmp_path: Path):
    """`void read(Node n) { one(n.getNext().getName()); read(n.getNext()); }`, called by nobody
    else: whether `n` is an object from outside is asked by the read of `next`, and the call
    `read` makes of itself hands that very read on. The question met again inside itself ends,
    and the name `make` set on its own node is not this node's."""
    make = _symbol(_DEFAULTS, "make", "()V")
    read = _symbol(_READER, "read", _TAKES_NODE)
    facts: list[Fact] = [_type(_NODE), _type(_DEFAULTS), _type(_READER), _type(_REGISTRY)]
    facts += [_declared(_NODE, "<init>", "()V"), _void(_NODE, "<init>", "()V")]
    for name, field, jvm in (
        ("setName", "name", _TAKES_STRING),
        ("setNext", "next", _TAKES_NODE),
    ):
        facts += [
            _declared(_NODE, name, jvm),
            _void(_NODE, name, jvm),
            FieldWriteFact(
                document_id="doc_values",
                field=_NODE + field + ".",
                from_parameter=0,
                written_by=_symbol(_NODE, name, jvm),
            ),
        ]
    for name, field, jvm in (
        ("getName", "name", _MAKES_STRING),
        ("getNext", "next", _MAKES_NODE),
    ):
        held = CallArgument(kind="field", symbol=_NODE + field + ".")
        facts += [_declared(_NODE, name, jvm), _returns(_NODE, name, jvm, 0, held)]
    next_, named = (_NODE, "getNext", _MAKES_NODE), (_NODE, "getName", _MAKES_STRING)
    a_name = [CallArgument(kind="string", value="made")]
    facts += [
        _declared(_DEFAULTS, "make", "()V"),
        _void(_DEFAULTS, "make", "()V"),
        _site(make, 0, (_NODE, "<init>", "()V"), kind="special", receiver=1),
        _site(
            make,
            1,
            (_NODE, "setName", _TAKES_STRING),
            kind="virtual",
            receiver=1,
            arguments=a_name,
        ),
        _declared(_READER, "read", _TAKES_NODE),
        _void(_READER, "read", _TAKES_NODE),
        _site(read, 0, next_, kind="virtual", receiver_parameter=0, result=5),
        _site(read, 1, named, kind="virtual", receiver=5, result=6),
        _site(
            read,
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="unresolved", source=6)],
        ),
        _site(
            read,
            3,
            (_READER, "read", _TAKES_NODE),
            arguments=[CallArgument(kind="unresolved", source=5)],
        ),
    ]
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    write_fact_file(tmp_path / "facts" / "node.jsonl", _document(), straight_line(facts))
    write_fixture_module_fact(tmp_path / "facts")
    workspace.load_facts(tmp_path / "facts")
    record_return_flows(workspace)
    record_call_edges(workspace)
    assert _values_and_reasons(workspace, read, 2) == [("None", "external")]


# --- Ruling 1: a field read answers only its own object's writes ---------------------------
# Spec 2026-10-30 ruling 1. Every holder below is built with `new` in the reading method, so
# the walk can follow the receiver of each getter call back to the construction it came from:
# `Row` (`cron`, `zone`, nothing written by its constructor), `Cell` (`cron = "D"` in its
# constructor), `Host` (`host` written by two methods), `Spare` (`cron`, also set by a helper
# nobody calls), and the ruoyi shape: `Props` building two `Prefixed` objects into two fields.
_OBJECTS = _PKG + "Objects#"
_CELL = _PKG + "Cell#"
_HOST = _PKG + "Host#"
_SPARE = _PKG + "Spare#"
_PREFIXED = _PKG + "Prefixed#"
_PROPS = _PKG + "Props#"
_TAKES_CELL = "(Lcom/acme/orders/values/Cell;)V"
_TAKES_SPARE = "(Lcom/acme/orders/values/Spare;)V"
_TAKES_PROPS = "(Lcom/acme/orders/values/Props;)V"
# OI-250: `BoundProps` is `Props` with a setter nothing here calls, as Lombok's `@Data` gives
# ruoyi's `WebProperties`.
_BOUND_PROPS = _PKG + "BoundProps#"
_TAKES_BOUND_PROPS = "(Lcom/acme/orders/values/BoundProps;)V"
_TAKES_PREFIXED = "(Lcom/acme/orders/values/Prefixed;)V"
_MAKES_PREFIXED = "()Lcom/acme/orders/values/Prefixed;"


def _writes(owner: str, name: str, jvm: str, field: str, value: str | None = None) -> list[Fact]:
    """`public void <name>(…)` on `owner`, writing `field` from its parameter 0, or the string
    `value` where one is given."""
    parameters = (
        [Parameter(name="v", type=TypeRef(symbol="java/lang/String#"))] if value is None else []
    )
    return [
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(owner, name, jvm),
            construct_kind=ConstructKind.CONSTRUCTOR if name == "<init>" else ConstructKind.METHOD,
            enclosing=_MODULE + owner,
            signature=Signature(parameters=parameters, returns=TypeRef(symbol="void#")),
            visibility="public",
        ),
        _void(owner, name, jvm),
        FieldWriteFact(
            document_id="doc_values",
            field=owner + field + ".",
            from_parameter=0 if value is None else None,
            value=None if value is None else CallArgument(kind="string", value=value),
            written_by=_symbol(owner, name, jvm),
        ),
    ]


def _getter(owner: str, name: str, field: str) -> list[Fact]:
    """`String <name>() { return this.<field>; }` on `owner`."""
    return [
        _declared(owner, name, _MAKES_STRING),
        _returns(
            owner, name, _MAKES_STRING, 0, CallArgument(kind="field", symbol=owner + field + ".")
        ),
    ]


def _new(caller: str, ordinal: int, owner: str, value: int) -> Fact:
    return _site(caller, ordinal, (owner, "<init>", "()V"), kind="special", receiver=value)


def _call(
    caller: str, ordinal: int, target: tuple[str, str, str], value: int, **given: Any
) -> Fact:
    return _site(caller, ordinal, target, kind="virtual", receiver=value, **given)


def _string(text: str) -> list[CallArgument]:
    return [CallArgument(kind="string", value=text)]


def _results(*values: int) -> list[CallArgument]:
    return [CallArgument(kind="unresolved", source=value) for value in values]


_MAKE = _symbol(_OBJECTS, "make", "()V")
_CELLS = _symbol(_OBJECTS, "cells", "()V")
_FILL = _symbol(_OBJECTS, "fill", _TAKES_CELL)
_HOSTS = _symbol(_OBJECTS, "hosts", "()V")
_SPARES = _symbol(_OBJECTS, "spares", "()V")
_TOUCH = _symbol(_OBJECTS, "touch", _TAKES_SPARE)
_READ_PROPS = _symbol(_OBJECTS, "reader", _TAKES_PROPS)
_READ_BOUND = _symbol(_OBJECTS, "boundReader", _TAKES_BOUND_PROPS)
# `static String cronOf(Row r) { return r.getCron(); }`, called from two methods on two rows.
_CRON_OF = (_OBJECTS, "cronOf", "(Lcom/acme/orders/values/Row;)Ljava/lang/String;")
_HELPER_A = _symbol(_OBJECTS, "helperA", "()V")
_HELPER_B = _symbol(_OBJECTS, "helperB", "()V")
_SETS = _TAKES_STRING
_GETS = _MAKES_STRING
# `make`'s consuming sites.
_ONE_A, _PAIR_A, _PAIR_AB = 7, 10, 13
# Fix round 1: a setter called on an object read through a getter of the same field, a cycle
# through two fields, and a writing method nothing here calls.
_LINK = _PKG + "Link#"
_DEFAULTED = _PKG + "Defaulted#"
_LOOP = _symbol(_OBJECTS, "loop", "()V")
_CYCLE = _symbol(_OBJECTS, "cycle", "()V")
_UNCALLED = _symbol(_OBJECTS, "uncalled", "()V")


def _object_facts() -> list[Fact]:
    facts: list[Fact] = [
        _type(owner) for owner in (_ROW, _CELL, _HOST, _SPARE, _PREFIXED, _PROPS, _OBJECTS)
    ] + [_type(_REGISTRY)]
    for owner in (_ROW, _CELL, _HOST, _SPARE, _PROPS):
        facts += [
            SymbolFact(
                document_id="doc_values",
                symbol=_symbol(owner, "<init>", "()V"),
                construct_kind=ConstructKind.CONSTRUCTOR,
                enclosing=_MODULE + owner,
                signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
                visibility="public",
            ),
            _void(owner, "<init>", "()V"),
        ]
    for owner, field in ((_ROW, "cron"), (_ROW, "zone"), (_CELL, "cron"), (_SPARE, "cron")):
        setter = "set" + field.capitalize()
        facts += _writes(owner, setter, _SETS, field) + _getter(
            owner, "get" + field.capitalize(), field
        )
    # `Cell() { cron = "D"; }`
    facts.append(
        FieldWriteFact(
            document_id="doc_values",
            field=_CELL + "cron.",
            value=CallArgument(kind="string", value="D"),
            written_by=_symbol(_CELL, "<init>", "()V"),
        )
    )
    # `void m1() { host = "h1"; }  void m2() { host = "h2"; }`
    facts += _writes(_HOST, "m1", "()V", "host", "h1") + _writes(_HOST, "m2", "()V", "host", "h2")
    facts += _getter(_HOST, "getHost", "host")
    # `Prefixed(String prefix) { this.prefix = prefix; }`, and `Props() { admin = new
    # Prefixed("/admin-api"); app = new Prefixed("/app-api"); }` with a getter for each.
    facts += _writes(_PREFIXED, "<init>", _SETS, "prefix") + _getter(
        _PREFIXED, "getPrefix", "prefix"
    )
    props_init = _symbol(_PROPS, "<init>", "()V")
    for ordinal, (field, prefix, value) in enumerate(
        (("admin", "/admin-api", 5), ("app", "/app-api", 6))
    ):
        facts += [
            _site(
                props_init,
                ordinal,
                (_PREFIXED, "<init>", _SETS),
                kind="special",
                receiver=value,
                arguments=_string(prefix),
            ),
            FieldWriteFact(
                document_id="doc_values",
                field=_PROPS + field + ".",
                value=CallArgument(kind="instance", symbol=_PREFIXED, source=value),
                written_by=props_init,
            ),
            _declared(_PROPS, "get" + field.capitalize(), "()Lcom/acme/orders/values/Prefixed;"),
            _returns(
                _PROPS,
                "get" + field.capitalize(),
                "()Lcom/acme/orders/values/Prefixed;",
                0,
                CallArgument(kind="field", symbol=_PROPS + field + "."),
            ),
        ]
    for method, jvm in (
        ("make", "()V"),
        ("cells", "()V"),
        ("hosts", "()V"),
        ("spares", "()V"),
    ):
        facts += [_declared(_OBJECTS, method, jvm), _void(_OBJECTS, method, jvm)]
    for method, jvm, held in (
        ("fill", _TAKES_CELL, _CELL),
        ("touch", _TAKES_SPARE, _SPARE),
        ("reader", _TAKES_PROPS, _PROPS),
    ):
        facts += [
            SymbolFact(
                document_id="doc_values",
                symbol=_symbol(_OBJECTS, method, jvm),
                construct_kind=ConstructKind.METHOD,
                enclosing=_MODULE + _OBJECTS,
                signature=Signature(
                    parameters=[Parameter(name="it", type=TypeRef(symbol=held))],
                    returns=TypeRef(symbol="void#"),
                ),
                visibility="public",
            ),
            _void(_OBJECTS, method, jvm),
        ]
    # `Row a = new Row(); a.setCron("A"); a.setZone("ZA"); Row b = new Row(); b.setCron("B");
    # b.setZone("ZB"); one(a.getCron()); pair(a.getCron(), a.getZone());
    # pair(a.getCron(), b.getCron());`
    facts += [
        _new(_MAKE, 0, _ROW, 1),
        _call(_MAKE, 1, (_ROW, "setCron", _SETS), 1, arguments=_string("A")),
        _call(_MAKE, 2, (_ROW, "setZone", _SETS), 1, arguments=_string("ZA")),
        _new(_MAKE, 3, _ROW, 2),
        _call(_MAKE, 4, (_ROW, "setCron", _SETS), 2, arguments=_string("B")),
        _call(_MAKE, 5, (_ROW, "setZone", _SETS), 2, arguments=_string("ZB")),
        _call(_MAKE, 6, (_ROW, "getCron", _GETS), 1, result=20),
        _call(_MAKE, _ONE_A, _ONE_TARGET, None, arguments=_results(20)),
        _call(_MAKE, 8, (_ROW, "getCron", _GETS), 1, result=21),
        _call(_MAKE, 9, (_ROW, "getZone", _GETS), 1, result=22),
        _call(_MAKE, _PAIR_A, _PAIR_TARGET, None, arguments=_results(21, 22)),
        _call(_MAKE, 11, (_ROW, "getCron", _GETS), 1, result=23),
        _call(_MAKE, 12, (_ROW, "getCron", _GETS), 2, result=24),
        _call(_MAKE, _PAIR_AB, _PAIR_TARGET, None, arguments=_results(23, 24)),
    ]
    # `Cell a = new Cell(); Cell b = new Cell(); fill(a); one(b.getCron()); one(a.getCron());`
    # with `static void fill(Cell c) { c.setCron("F"); }`.
    facts += [
        _call(
            _FILL, 0, (_CELL, "setCron", _SETS), None, receiver_parameter=0, arguments=_string("F")
        ),
        _new(_CELLS, 0, _CELL, 1),
        _new(_CELLS, 1, _CELL, 2),
        _site(_CELLS, 2, (_OBJECTS, "fill", _TAKES_CELL), arguments=_results(1)),
        _call(_CELLS, 3, (_CELL, "getCron", _GETS), 2, result=30),
        _call(_CELLS, 4, _ONE_TARGET, None, arguments=_results(30)),
        _call(_CELLS, 5, (_CELL, "getCron", _GETS), 1, result=31),
        _call(_CELLS, 6, _ONE_TARGET, None, arguments=_results(31)),
    ]
    # `Host h = new Host(); h.m1(); h.m2(); pair(h.getHost(), h.getHost());`
    facts += [
        _new(_HOSTS, 0, _HOST, 1),
        _call(_HOSTS, 1, (_HOST, "m1", "()V"), 1),
        _call(_HOSTS, 2, (_HOST, "m2", "()V"), 1),
        _call(_HOSTS, 3, (_HOST, "getHost", _GETS), 1, result=40),
        _call(_HOSTS, 4, (_HOST, "getHost", _GETS), 1, result=41),
        _call(_HOSTS, 5, _PAIR_TARGET, None, arguments=_results(40, 41)),
    ]
    # `Spare s = new Spare(); s.setCron("S"); one(s.getCron());`, and
    # `static void touch(Spare s) { s.setCron("U"); }`, which nothing here calls.
    facts += [
        _call(
            _TOUCH,
            0,
            (_SPARE, "setCron", _SETS),
            None,
            receiver_parameter=0,
            arguments=_string("U"),
        ),
        _new(_SPARES, 0, _SPARE, 1),
        _call(_SPARES, 1, (_SPARE, "setCron", _SETS), 1, arguments=_string("S")),
        _call(_SPARES, 2, (_SPARE, "getCron", _GETS), 1, result=60),
        _call(_SPARES, 3, _ONE_TARGET, None, arguments=_results(60)),
    ]
    # `void reader(Props props) { one(props.getAdmin().getPrefix()); }`
    facts += [
        _call(
            _READ_PROPS,
            0,
            (_PROPS, "getAdmin", "()Lcom/acme/orders/values/Prefixed;"),
            None,
            receiver_parameter=0,
            result=50,
        ),
        _call(_READ_PROPS, 1, (_PREFIXED, "getPrefix", _GETS), 50, result=51),
        _call(_READ_PROPS, 2, _ONE_TARGET, None, arguments=_results(51)),
    ]
    return (
        facts
        + _cycle_facts()
        + _bound_props_facts()
        + _helper_read_facts()
        + _subtype_facts()
        + _passed_facts()
    )


# Final review, Minor 5: `name` is declared on `BaseProps`, and `AdminProps extends
# BaseProps` is built here too.
_BASE_PROPS = _PKG + "BaseProps#"
_ADMIN_PROPS = _PKG + "AdminProps#"
_TAKES_BASE_PROPS = "(Lcom/acme/orders/values/BaseProps;)V"
_READ_NAME = _symbol(_OBJECTS, "readName", _TAKES_BASE_PROPS)
_SUBTYPES = _symbol(_OBJECTS, "subtypes", "()V")


def _subtype_facts() -> list[Fact]:
    """`void subtypes() { BaseProps b = new BaseProps(); b.setName("B"); readName(b);
    AdminProps a = new AdminProps(); a.setName("A"); readName(a); }` with
    `static void readName(BaseProps p) { one(p.getName()); }`: one receiver, two ends, one
    of them a construction of a subtype of the type declaring the field."""
    facts: list[Fact] = [
        _type(_BASE_PROPS),
        SymbolFact(
            document_id="doc_values",
            symbol=_MODULE + _ADMIN_PROPS,
            construct_kind=ConstructKind.CLASS,
            superclass=_MODULE + _BASE_PROPS,
        ),
    ]
    for owner in (_BASE_PROPS, _ADMIN_PROPS):
        facts += [
            SymbolFact(
                document_id="doc_values",
                symbol=_symbol(owner, "<init>", "()V"),
                construct_kind=ConstructKind.CONSTRUCTOR,
                enclosing=_MODULE + owner,
                signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
                visibility="public",
            ),
            _void(owner, "<init>", "()V"),
        ]
    facts += _writes(_BASE_PROPS, "setName", _SETS, "name")
    facts += _getter(_BASE_PROPS, "getName", "name")
    facts += [
        SymbolFact(
            document_id="doc_values",
            symbol=_READ_NAME,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _OBJECTS,
            signature=Signature(
                parameters=[Parameter(name="p", type=TypeRef(symbol=_BASE_PROPS))],
                returns=TypeRef(symbol="void#"),
            ),
            visibility="public",
        ),
        _void(_OBJECTS, "readName", _TAKES_BASE_PROPS),
        _call(_READ_NAME, 0, (_BASE_PROPS, "getName", _GETS), None, receiver_parameter=0, result=1),
        _call(_READ_NAME, 1, _ONE_TARGET, None, arguments=_results(1)),
        _declared(_OBJECTS, "subtypes", "()V"),
        _void(_OBJECTS, "subtypes", "()V"),
        _new(_SUBTYPES, 0, _BASE_PROPS, 1),
        _call(_SUBTYPES, 1, (_BASE_PROPS, "setName", _SETS), 1, arguments=_string("B")),
        _site(_SUBTYPES, 2, (_OBJECTS, "readName", _TAKES_BASE_PROPS), arguments=_results(1)),
        _new(_SUBTYPES, 3, _ADMIN_PROPS, 2),
        _call(_SUBTYPES, 4, (_ADMIN_PROPS, "setName", _SETS), 2, arguments=_string("A")),
        _site(_SUBTYPES, 5, (_OBJECTS, "readName", _TAKES_BASE_PROPS), arguments=_results(2)),
    ]
    return facts


# `static Row sameN(Row r) { return r; }` for N in 0..3, and `passed()`, which reads a row
# handed through all four.
_SAME = "(Lcom/acme/orders/values/Row;)Lcom/acme/orders/values/Row;"
_PASSED = _symbol(_OBJECTS, "passed", "()V")


def _passed_facts() -> list[Fact]:
    """`passed() { Row a = new Row(); a.setCron("A"); Row b = new Row(); b.setCron("B");
    one(same3(same2(same1(same0(a)))).getCron()); }`: the receiver reaches its construction
    only through four calls, so a small depth cap cuts the object walk before it gets there,
    while the read itself is reached in fewer steps."""
    facts: list[Fact] = [
        _declared(_OBJECTS, "passed", "()V"),
        _void(_OBJECTS, "passed", "()V"),
        _new(_PASSED, 0, _ROW, 1),
        _call(_PASSED, 1, (_ROW, "setCron", _SETS), 1, arguments=_string("A")),
        _new(_PASSED, 2, _ROW, 2),
        _call(_PASSED, 3, (_ROW, "setCron", _SETS), 2, arguments=_string("B")),
        _call(_PASSED, 8, (_ROW, "getCron", _GETS), 6, result=7),
        _call(_PASSED, 9, _ONE_TARGET, None, arguments=_results(7)),
    ]
    for n, (given, result) in enumerate(((1, 3), (3, 4), (4, 5), (5, 6))):
        facts += [
            SymbolFact(
                document_id="doc_values",
                symbol=_symbol(_OBJECTS, f"same{n}", _SAME),
                construct_kind=ConstructKind.METHOD,
                enclosing=_MODULE + _OBJECTS,
                signature=Signature(
                    parameters=[Parameter(name="r", type=TypeRef(symbol=_ROW))],
                    returns=TypeRef(symbol=_ROW),
                ),
                visibility="public",
            ),
            _returns(_OBJECTS, f"same{n}", _SAME, 0, CallArgument(kind="parameter", value=0)),
            _site(
                _PASSED,
                4 + n,
                (_OBJECTS, f"same{n}", _SAME),
                arguments=_results(given),
                result=result,
            ),
        ]
    return facts


def _helper_read_facts() -> list[Fact]:
    """`helperA() { Row a = new Row(); a.setCron("A"); one(cronOf(a)); }` and `helperB()`,
    the same with `"B"`: one getter call, inside a helper, read on two objects."""
    cron_of = _symbol(*_CRON_OF)
    facts: list[Fact] = [
        SymbolFact(
            document_id="doc_values",
            symbol=cron_of,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _OBJECTS,
            signature=Signature(
                parameters=[Parameter(name="r", type=TypeRef(symbol=_ROW))],
                returns=TypeRef(symbol="java/lang/String#"),
            ),
            visibility="public",
        ),
        _call(cron_of, 0, (_ROW, "getCron", _GETS), None, receiver_parameter=0, result=1),
        _returns(*_CRON_OF, 0, CallArgument(kind="unresolved", source=1)),
    ]
    for name, method, cron in (("helperA", _HELPER_A, "A"), ("helperB", _HELPER_B, "B")):
        facts += [
            _declared(_OBJECTS, name, "()V"),
            _void(_OBJECTS, name, "()V"),
            _new(method, 0, _ROW, 1),
            _call(method, 1, (_ROW, "setCron", _SETS), 1, arguments=_string(cron)),
            _site(method, 2, _CRON_OF, arguments=_results(1), result=2),
            _call(method, 3, _ONE_TARGET, None, arguments=_results(2)),
        ]
    return facts


def _bound_props_facts() -> list[Fact]:
    """`BoundProps() { admin = new Prefixed("/admin-api"); app = new Prefixed("/app-api"); }`
    with a getter for each, `void setAdmin(Prefixed a) { this.admin = a; }`, which nothing
    here calls, and `void boundReader(BoundProps props) { one(props.getAdmin().getPrefix()); }`.
    """
    init = _symbol(_BOUND_PROPS, "<init>", "()V")
    set_admin = _symbol(_BOUND_PROPS, "setAdmin", _TAKES_PREFIXED)
    facts: list[Fact] = [
        _type(_BOUND_PROPS),
        SymbolFact(
            document_id="doc_values",
            symbol=init,
            construct_kind=ConstructKind.CONSTRUCTOR,
            enclosing=_MODULE + _BOUND_PROPS,
            signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
            visibility="public",
        ),
        _void(_BOUND_PROPS, "<init>", "()V"),
        SymbolFact(
            document_id="doc_values",
            symbol=set_admin,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _BOUND_PROPS,
            signature=Signature(
                parameters=[Parameter(name="a", type=TypeRef(symbol=_PREFIXED))],
                returns=TypeRef(symbol="void#"),
            ),
            visibility="public",
        ),
        _void(_BOUND_PROPS, "setAdmin", _TAKES_PREFIXED),
        FieldWriteFact(
            document_id="doc_values",
            field=_BOUND_PROPS + "admin.",
            from_parameter=0,
            written_by=set_admin,
        ),
    ]
    for ordinal, (field, prefix, value) in enumerate(
        (("admin", "/admin-api", 5), ("app", "/app-api", 6))
    ):
        getter = "get" + field.capitalize()
        facts += [
            _site(
                init,
                ordinal,
                (_PREFIXED, "<init>", _SETS),
                kind="special",
                receiver=value,
                arguments=_string(prefix),
            ),
            FieldWriteFact(
                document_id="doc_values",
                field=_BOUND_PROPS + field + ".",
                value=CallArgument(kind="instance", symbol=_PREFIXED, source=value),
                written_by=init,
            ),
            _declared(_BOUND_PROPS, getter, _MAKES_PREFIXED),
            _returns(
                _BOUND_PROPS,
                getter,
                _MAKES_PREFIXED,
                0,
                CallArgument(kind="field", symbol=_BOUND_PROPS + field + "."),
            ),
        ]
    facts += [
        SymbolFact(
            document_id="doc_values",
            symbol=_READ_BOUND,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _OBJECTS,
            signature=Signature(
                parameters=[Parameter(name="props", type=TypeRef(symbol=_BOUND_PROPS))],
                returns=TypeRef(symbol="void#"),
            ),
            visibility="public",
        ),
        _void(_OBJECTS, "boundReader", _TAKES_BOUND_PROPS),
        _call(
            _READ_BOUND,
            0,
            (_BOUND_PROPS, "getAdmin", _MAKES_PREFIXED),
            None,
            receiver_parameter=0,
            result=50,
        ),
        _call(_READ_BOUND, 1, (_PREFIXED, "getPrefix", _GETS), 50, result=51),
        _call(_READ_BOUND, 2, _ONE_TARGET, None, arguments=_results(51)),
    ]
    return facts


def _cycle_facts() -> list[Fact]:
    """Reads whose setter calls are made on objects read through the same fields."""
    next_of = (_ROW, "setNext", _SETS)
    get_next = (_ROW, "getNext", _GETS)
    facts: list[Fact] = [_type(_LINK), _type(_DEFAULTED)]
    facts += _writes(_ROW, "setNext", _SETS, "next") + _getter(_ROW, "getNext", "next")
    for owner in (_LINK, _DEFAULTED):
        facts += [
            SymbolFact(
                document_id="doc_values",
                symbol=_symbol(owner, "<init>", "()V"),
                construct_kind=ConstructKind.CONSTRUCTOR,
                enclosing=_MODULE + owner,
                signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
                visibility="public",
            ),
            _void(owner, "<init>", "()V"),
        ]
    for field in ("a", "b"):
        facts += _writes(_LINK, "set" + field.upper(), _SETS, field)
        facts += _getter(_LINK, "get" + field.upper(), field)
    # `useDefault() { cron = "x"; }`, which nothing here calls.
    facts += _writes(_DEFAULTED, "useDefault", "()V", "cron", "x")
    facts += _writes(_DEFAULTED, "setCron", _SETS, "cron") + _getter(_DEFAULTED, "getCron", "cron")
    for method in ("loop", "cycle", "uncalled"):
        facts += [_declared(_OBJECTS, method, "()V"), _void(_OBJECTS, method, "()V")]
    # `Row a = new Row(); Row b = new Row(); a.setNext(b); a.getNext().setNext(new Row());
    # one(a.getNext());`
    facts += [
        _new(_LOOP, 0, _ROW, 1),
        _new(_LOOP, 1, _ROW, 2),
        _call(_LOOP, 2, next_of, 1, arguments=_results(2)),
        _call(_LOOP, 3, get_next, 1, result=3),
        _new(_LOOP, 4, _ROW, 4),
        _call(_LOOP, 5, next_of, 3, arguments=_results(4)),
        _call(_LOOP, 6, get_next, 1, result=5),
        _call(_LOOP, 7, _ONE_TARGET, None, arguments=_results(5)),
    ]
    # `Link x = new Link(); Link y = new Link(); x.getA().setB("B1"); y.getB().setA("A1");
    # one(x.getA());`
    facts += [
        _new(_CYCLE, 0, _LINK, 1),
        _new(_CYCLE, 1, _LINK, 2),
        _call(_CYCLE, 2, (_LINK, "getA", _GETS), 1, result=3),
        _call(_CYCLE, 3, (_LINK, "setB", _SETS), 3, arguments=_string("B1")),
        _call(_CYCLE, 4, (_LINK, "getB", _GETS), 2, result=5),
        _call(_CYCLE, 5, (_LINK, "setA", _SETS), 5, arguments=_string("A1")),
        _call(_CYCLE, 6, (_LINK, "getA", _GETS), 1, result=7),
        _call(_CYCLE, 7, _ONE_TARGET, None, arguments=_results(7)),
    ]
    # `Defaulted d = new Defaulted(); d.setCron("Y"); one(d.getCron());`
    facts += [
        _new(_UNCALLED, 0, _DEFAULTED, 1),
        _call(_UNCALLED, 1, (_DEFAULTED, "setCron", _SETS), 1, arguments=_string("Y")),
        _call(_UNCALLED, 2, (_DEFAULTED, "getCron", _GETS), 1, result=70),
        _call(_UNCALLED, 3, _ONE_TARGET, None, arguments=_results(70)),
    ]
    return facts


@pytest.fixture(scope="module")
def objects(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    tmp_path = tmp_path_factory.mktemp("values_objects")
    facts = tmp_path / "facts"
    write_fact_file(facts / "objects.jsonl", _document(), straight_line(_object_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


def _pairs(workspace: DuckDbWorkspace, method: str, ordinal: int) -> list[tuple]:
    return [
        (str(binding.slots[0].value), str(binding.slots[1].value))
        for binding in _bindings(workspace, method, ordinal)
    ]


@pytest.mark.pins("values.a-field-read-answers-ITS-OWN-OBJECTS-writes")
def test_a_setter_value_is_read_only_on_the_object_it_was_set_on(objects):
    """Ruling 1. `a` and `b` are two `Row`s, each with its own cron; `a.getCron()` is `A`,
    never `B` beside it."""
    assert _values_and_reasons(objects, _MAKE, _ONE_A) == [("A", "None")]


def test_two_fields_of_one_object_never_pair_with_another_objects(objects):
    """`pair(a.getCron(), a.getZone())` reads two fields of ONE object: `(A, ZA)`, never `a`'s
    cron with `b`'s zone."""
    assert _pairs(objects, _MAKE, _PAIR_A) == [("A", "ZA")]


@pytest.mark.pins("values.two-reads-of-one-field-pair-ONE-write")
def test_a_field_written_in_two_methods_and_read_twice_pairs_one_write(objects):
    """`h.m1()` writes `h1` and `h.m2()` writes `h2`; two reads of `h.getHost()` hold the same
    value, so the pairs are `(h1, h1)` and `(h2, h2)`, never `(h1, h2)`."""
    assert sorted(_pairs(objects, _HOSTS, 5)) == [("h1", "h1"), ("h2", "h2")]


def test_an_object_built_into_a_field_is_read_through_its_own_construction(objects):
    """The ruoyi shape: `Props` builds `/admin-api` into `admin` and `/app-api` into `app`, so
    `props.getAdmin().getPrefix()` is `/admin-api` alone."""
    assert _values_and_reasons(objects, _READ_PROPS, 2) == [("/admin-api", "None")]


@pytest.mark.pins("values.a-field-read-answers-ITS-OWN-OBJECTS-writes")
@pytest.mark.pins("values.a-path-from-OUTSIDE-does-not-unplace-the-built-object")
def test_a_receiver_path_from_outside_does_not_unplace_the_constructed_one(objects):
    """OI-250, the ruoyi shape with its `@Data` setter: `admin` is the `/admin-api` object
    `BoundProps` builds, or whatever `setAdmin`, which nothing here calls, is handed. The
    built object answers its own `/admin-api`; the other is an object from outside, which
    answers `external`. `/app-api` is a different object's and is never the answer."""
    assert _values_and_reasons(objects, _READ_BOUND, 2) == [
        ("/admin-api", "None"),
        ("None", "external"),
    ]


@pytest.mark.pins("values.a-SUBTYPE-construction-is-an-object-of-the-field")
def test_an_end_built_as_a_subtype_reads_every_write_never_external(objects):
    """Final review, Minor 5. `readName(p)` reads `p.getName()`, and `p` is the
    `BaseProps` built with `"B"` or the `AdminProps` built with `"A"`. The subtype is built
    here, so it is not an object from outside: that end answers what its constructor gives,
    never `external`."""
    answers = _values_and_reasons(objects, _READ_NAME, 1)
    assert ("None", "external") not in answers
    assert ("A", "None") in answers and ("B", "None") in answers


@pytest.mark.pins("values.an-object-walk-is-reused-only-for-frames-that-READ-ALIKE")
def test_one_getter_in_a_helper_reads_each_callers_own_object_on_one_index(objects):
    """`cronOf(r)` reads `r.getCron()`, and `helperA` and `helperB` call it on two rows. Which
    row `r` is depends on the call the walk came through, so the object walk kept on the
    index (`Objects._objects`) may serve the second caller only if its frames read alike:
    on ONE index, `helperA` reads `A` and `helperB` reads `B`."""
    index = value_index(objects)
    first = resolve_site(objects, _at(objects, _HELPER_A, 3), index)
    second = resolve_site(objects, _at(objects, _HELPER_B, 3), index)
    assert [binding.slots[0].value for binding in first] == ["A"]
    assert [binding.slots[0].value for binding in second] == ["B"]


def test_an_object_walk_cut_before_any_construction_answers_non_enumerable(objects, monkeypatch):
    """Final review, Important 1. `passed()` reads `a.getCron()` through four helpers. With a
    depth cap the read itself fits in but the object walk does not, the walk is cut before it
    reaches `new Row()`: the read answers `non_enumerable`, never every writer's `A` and `B`
    at `resolved`."""
    monkeypatch.setattr(core, "DEPTH_CAP", 8)
    assert set(_values_and_reasons(objects, _PASSED, 9)) == {("None", "non_enumerable")}


def test_a_setter_called_by_a_helper_on_the_object_counts_for_that_object_only(objects):
    """Review Focus 3. `fill(a)` sets `F` on `a` through a helper: `a` reads its constructor's
    `D` and `F`, and `b`, which `fill` never saw, reads `D` alone."""
    assert _values_and_reasons(objects, _CELLS, 4) == [("D", "None")]
    assert sorted(_values_and_reasons(objects, _CELLS, 6)) == [("D", "None"), ("F", "None")]


def test_a_setter_on_an_object_of_unknown_origin_stays_possible_and_inexact(objects):
    """`touch(Spare s)` sets `U` on a spare nothing here hands it, which may be any spare,
    `s` included: `U` stays, inexact, beside the `S` set on `s` itself, which is exact."""
    answers = {
        binding.slots[0].value: binding.slots[0] for binding in _bindings(objects, _SPARES, 3)
    }
    assert sorted(answers) == ["S", "U"]
    assert answers["U"].inexact
    assert not answers["S"].inexact


@pytest.mark.pins("values.a-field-read-answers-ITS-OWN-OBJECTS-writes")
def test_two_objects_of_one_class_read_in_one_call_each_keep_their_own_value(objects):
    """`pair(a.getCron(), b.getCron())`: two objects of one class are two objects. The pair is
    `(A, B)` and nothing else, and the site keeps its slots."""
    assert _pairs(objects, _MAKE, _PAIR_AB) == [("A", "B")]


@pytest.mark.pins("values.an-object-read-in-progress-is-never-asked-again")
def test_a_setter_called_on_an_object_read_through_the_same_field_terminates(objects):
    """Fix round 1, Critical: `a.getNext().setNext(new Row())` is a setter of `next` called on
    an object read through a getter of `next`, so the setter call's object walk reads `next`
    again. Without the read in progress threaded into every walk it starts, this recursed
    until the stack ran out. `a`'s next is `b`, an object the walk cannot read as a value; the
    second `setNext` was made on `b`, not on `a`, and is not `a`'s."""
    assert _values_and_reasons(objects, _LOOP, 7) == [("None", "not_readable")]


@pytest.mark.pins("values.an-object-read-in-progress-is-never-asked-again")
def test_a_cycle_through_two_fields_terminates(objects):
    """`x.getA().setB(…)` and `y.getB().setA(…)`: reading `a` asks `b`'s setter calls, whose
    object is read through `a`, whose setter calls are read through `b`. The read in progress
    answers as before ruling 1 when it is reached again. `setA` was called on an object the
    walk cannot place, so `A1` is possible for `x` and inexact."""
    [binding] = _bindings(objects, _CYCLE, 7)
    assert (binding.slots[0].value, binding.slots[0].inexact) == ("A1", True)


def test_a_write_by_a_method_nothing_here_calls_is_possible_and_inexact(objects):
    """`useDefault()` writes `x` and nothing here calls it: something outside what was scanned
    may, on any object, so `x` stays for `d`, inexact, beside the exact `Y` set on `d`."""
    answers = {
        binding.slots[0].value: binding.slots[0] for binding in _bindings(objects, _UNCALLED, 3)
    }
    assert sorted(answers) == ["Y", "x"]
    assert answers["x"].inexact
    assert not answers["Y"].inexact


_FETCHER = _PKG + "Fetcher#"
_FETCH_CALLERS = _PKG + "FetchCallers#"


def _fetch_facts() -> list[Fact]:
    """`void fetch(String host) { one("http://" + host + "/x"); }`, called from
    `a() { fetch("svc-a"); }` and from `b(String p) { fetch(p); }` — `p` has no caller."""
    fetch = _symbol(_FETCHER, "fetch", _TAKES_STRING)
    target = (_FETCHER, "fetch", _TAKES_STRING)
    return [
        _type(_FETCHER),
        _type(_FETCH_CALLERS),
        SymbolFact(
            document_id="doc_values",
            symbol=fetch,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _FETCHER,
            signature=Signature(
                parameters=[Parameter(name="host", type=TypeRef(symbol="java/lang/String#"))],
                returns=TypeRef(symbol="void#"),
            ),
        ),
        _void(_FETCHER, "fetch", _TAKES_STRING),
        _site(
            fetch,
            0,
            _ONE_TARGET,
            kind="virtual",
            result=60,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            fetch,
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="http://{}/x", source=60)],
        ),
        # `void keyed(String p) { one("${base.url}/" + p + "/y"); }` — the inner concat is
        # an expression carrying a placeholder, the outer one fills its hole with it.
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(_FETCHER, "keyed", _TAKES_STRING),
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _FETCHER,
            signature=Signature(
                parameters=[Parameter(name="p", type=TypeRef(symbol="java/lang/String#"))],
                returns=TypeRef(symbol="void#"),
            ),
        ),
        _void(_FETCHER, "keyed", _TAKES_STRING),
        _site(
            _symbol(_FETCHER, "keyed", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            result=70,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_FETCHER, "keyed", _TAKES_STRING),
            1,
            _ONE_TARGET,
            kind="virtual",
            result=71,
            arguments=[CallArgument(kind="concat", value="${base.url}/{}", source=70)],
        ),
        _site(
            _symbol(_FETCHER, "keyed", _TAKES_STRING),
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="{}/y", source=71)],
        ),
        # `void lead(String host) { one(host + "/z"); }`, called with a literal and with a
        # parameter nothing supplies: a LEADING hole.
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(_FETCHER, "lead", _TAKES_STRING),
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _FETCHER,
            signature=Signature(
                parameters=[Parameter(name="host", type=TypeRef(symbol="java/lang/String#"))],
                returns=TypeRef(symbol="void#"),
            ),
        ),
        _void(_FETCHER, "lead", _TAKES_STRING),
        _site(
            _symbol(_FETCHER, "lead", _TAKES_STRING),
            0,
            _ONE_TARGET,
            kind="virtual",
            result=72,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            _symbol(_FETCHER, "lead", _TAKES_STRING),
            1,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", value="{}/z", source=72)],
        ),
        _site(
            _symbol(_FETCH_CALLERS, "a", "()V"),
            1,
            (_FETCHER, "lead", _TAKES_STRING),
            arguments=[CallArgument(kind="string", value="svc-a")],
        ),
        _site(
            _symbol(_FETCH_CALLERS, "b", _TAKES_STRING),
            1,
            (_FETCHER, "lead", _TAKES_STRING),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _declared(_FETCH_CALLERS, "a", "()V"),
        _void(_FETCH_CALLERS, "a", "()V"),
        _site(
            _symbol(_FETCH_CALLERS, "a", "()V"),
            0,
            target,
            arguments=[CallArgument(kind="string", value="svc-a")],
        ),
        _declared(_FETCH_CALLERS, "b", _TAKES_STRING),
        _void(_FETCH_CALLERS, "b", _TAKES_STRING),
        _site(
            _symbol(_FETCH_CALLERS, "b", _TAKES_STRING),
            0,
            target,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
    ]


@pytest.fixture(scope="module")
def fetched(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    tmp_path = tmp_path_factory.mktemp("values_fetch")
    facts = tmp_path / "facts"
    write_fact_file(facts / "fetch.jsonl", _document(), straight_line(_fetch_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


@pytest.mark.pins("values.a-concat-hole-REPLACES-what-it-cannot-fill-never-drops-it")
def test_a_concat_hole_keeps_a_calling_context_it_cannot_fill(fetched):
    """Ruling 6. `a` fills the hole, `b` passes a parameter nothing supplies. The answer
    from `b` used to be dropped because `a` gave a literal; it is REPLACED by the template
    with its hole spelled, so a consumer sees two calling contexts rather than one."""
    fetch = _symbol(_FETCHER, "fetch", _TAKES_STRING)
    assert sorted((b.slots[0].kind, b.slots[0].value) for b in _bindings(fetched, fetch, 1)) == [
        ("expression", "http://{host}/x"),
        ("literal", "http://svc-a/x"),
    ]


@pytest.mark.pins("values.a-hole-filled-by-a-PLACEHOLDER-expression-is-never-a-literal")
def test_a_hole_filled_by_a_placeholder_expression_answers_an_expression(fetched):
    """The concat's hole is filled by a nested concat that is an EXPRESSION carrying
    `${base.url}`. Its text is printed into the hole, but the result is never `literal`:
    a `${key}` is the deployment's to set, and `channel_of_answer` refuses an expression
    so no catalog can read this as a destination."""
    keyed = _symbol(_FETCHER, "keyed", _TAKES_STRING)
    assert [(b.slots[0].kind, b.slots[0].value) for b in _bindings(fetched, keyed, 2)] == [
        ("expression", "${base.url}/{p}/y")
    ]


def test_a_leading_hole_reached_from_two_contexts_keeps_both(fetched):
    lead = _symbol(_FETCHER, "lead", _TAKES_STRING)
    assert sorted((b.slots[0].kind, b.slots[0].value) for b in _bindings(fetched, lead, 1)) == [
        ("expression", "{}/z"),
        ("literal", "svc-a/z"),
    ]


# --- Where a producer path ENDS at a parameter (Vert.x Task 9) ------------------------------
# The pass-through reader asks whether a `next()` receiver came from a handler's context
# parameter, walking it back once per call site. Two shapes: `Chain#handle(ctx)` calls
# `ctx.next()` directly and inside a lambda that captured `ctx`; `Chain#outer(ctx)` hands
# `ctx` to `Chain#inner`, which calls `ctx.next()`. Nothing in the module calls `handle` or
# `outer`: the framework does.
_CHAIN = _PKG + "Chain#"
_CONTEXT = _PKG + "Context#"
_TAKES_CONTEXT = "(Lcom/acme/orders/values/Context;)V"
_CAPTURED = "(Lcom/acme/orders/values/Context;Ljava/lang/Object;)V"
_NEXT = (_CONTEXT, "next", "()V")
_LOGS = "(Lcom/acme/orders/values/Context;)Lcom/acme/orders/values/Context;"


def _chain_facts() -> list[Fact]:
    handle = _symbol(_CHAIN, "handle", _TAKES_CONTEXT)
    body = _symbol(_CHAIN, "lambda$handle$0", _CAPTURED)
    outer = _symbol(_CHAIN, "outer", _TAKES_CONTEXT)
    inner = _symbol(_CHAIN, "inner", _TAKES_CONTEXT)
    relay = _symbol(_CHAIN, "relay", _TAKES_CONTEXT)
    own = _symbol(_CHAIN, "lambda$register$1", _TAKES_CONTEXT)
    return [
        _type(_CHAIN),
        _declared(_CHAIN, "handle", _TAKES_CONTEXT),
        _void(_CHAIN, "handle", _TAKES_CONTEXT),
        _site(handle, 0, _NEXT, kind="virtual", receiver_parameter=0),
        # `u -> ctx.next()`: the capture site's argument is `ctx`, and the lambda entry names
        # the body whose parameter 0 is that capture.
        _site(
            handle,
            1,
            ("java/lang/invoke/LambdaMetafactory#", "handle", _MAKES_OBJECT),
            arguments=[CallArgument(kind="parameter", value=0)],
            result=5,
        ),
        _site(
            handle,
            2,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="lambda",
                    symbol=method_descriptor(_CHAIN, "lambda$handle$0", _CAPTURED),
                    captures=1,
                    source=5,
                )
            ],
        ),
        _declared(_CHAIN, "lambda$handle$0", _CAPTURED),
        _void(_CHAIN, "lambda$handle$0", _CAPTURED),
        _site(body, 0, _NEXT, kind="virtual", receiver_parameter=0),
        _declared(_CHAIN, "outer", _TAKES_CONTEXT),
        _void(_CHAIN, "outer", _TAKES_CONTEXT),
        _site(
            outer,
            0,
            (_CHAIN, "inner", _TAKES_CONTEXT),
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _declared(_CHAIN, "inner", _TAKES_CONTEXT),
        _void(_CHAIN, "inner", _TAKES_CONTEXT),
        _site(inner, 0, _NEXT, kind="virtual", receiver_parameter=0),
        # `RoutingContext log(RoutingContext c) { return c; }`, and `relay(ctx)` calling
        # `log(ctx).next()`: the walk enters `log` through its return, so `log`'s parameter is
        # `relay`'s argument at that call.
        _declared(_CHAIN, "log", _LOGS),
        _returns(_CHAIN, "log", _LOGS, 0, CallArgument(kind="parameter", value=0)),
        _declared(_CHAIN, "relay", _TAKES_CONTEXT),
        _void(_CHAIN, "relay", _TAKES_CONTEXT),
        _site(
            relay,
            0,
            (_CHAIN, "log", _LOGS),
            arguments=[CallArgument(kind="parameter", value=0)],
            result=7,
        ),
        _site(relay, 1, _NEXT, kind="virtual", receiver=7),
        # A handler that is itself a lambda: `route.handler(ctx -> ctx.next())` captures
        # nothing, so its parameter 0 is what the framework hands it.
        _declared(_CHAIN, "register", "()V"),
        _site(
            _symbol(_CHAIN, "register", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[
                CallArgument(
                    kind="lambda",
                    symbol=method_descriptor(_CHAIN, "lambda$register$1", _TAKES_CONTEXT),
                    captures=0,
                )
            ],
        ),
        _declared(_CHAIN, "lambda$register$1", _TAKES_CONTEXT),
        _void(_CHAIN, "lambda$register$1", _TAKES_CONTEXT),
        _site(own, 0, _NEXT, kind="virtual", receiver_parameter=0),
        # A context held in a field two methods write from their parameter 0, neither of
        # them called in the module, and `held()` calling `next()` on the field.
        *_writes(_CHAIN, "first", _TAKES_CONTEXT, "context"),
        *_writes(_CHAIN, "second", _TAKES_CONTEXT, "context"),
        _declared(_CHAIN, "held", "()V"),
        _site(
            _symbol(_CHAIN, "held", "()V"),
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_CHAIN + "context.")],
        ),
    ]


@pytest.fixture(scope="module")
def chained(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    tmp_path = tmp_path_factory.mktemp("values_chain")
    facts = tmp_path / "facts"
    write_fact_file(facts / "chain.jsonl", _document(), straight_line(_chain_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


def _ends(
    workspace: DuckDbWorkspace, method: str, ordinal: int, stop: frozenset[str] = frozenset()
) -> tuple[Producer, ...]:
    """The pass-through reader's question (`pass_through.py`): which object — whose
    parameter — the receiver is, so calls made on it on the way are let past."""
    return tuple(
        dict.fromkeys(
            producer
            for producer, _ in producer_paths(
                value_index(workspace),
                _at(workspace, method, ordinal),
                RECEIVER,
                replace(PRODUCER_OBJECT, stop_at_parameters_of=stop),
            )
        )
    )


@pytest.mark.pins("values.a-producer-end-at-a-callerless-parameter-NAMES-it")
def test_a_path_ending_at_a_callerless_parameter_names_it(chained):
    """`ctx.next()` in `handle`: the receiver is `handle`'s parameter 0, which nothing in
    the module binds. The end is still `external` — the value comes from outside — and it
    now names WHICH parameter it reached, which is the whole of what the pass-through reader
    needs. Through `inner`, the path crosses to `outer` and names `outer`'s parameter."""
    handle = _symbol(_CHAIN, "handle", _TAKES_CONTEXT)
    outer = _symbol(_CHAIN, "outer", _TAKES_CONTEXT)
    assert _ends(chained, handle, 0) == (Producer(reason="external", parameter=(handle, 0)),)
    inner = _symbol(_CHAIN, "inner", _TAKES_CONTEXT)
    assert _ends(chained, inner, 0) == (Producer(reason="external", parameter=(outer, 0)),)
    # The value walk's own answer there is what it was: `external`, nothing else.
    assert [b.slots[RECEIVER] for b in _bindings(chained, handle, 0)] == [
        Answer(kind="unresolved", reason="external")
    ]


@pytest.mark.pins("values.a-producer-walk-STOPS-at-a-named-methods-parameter")
def test_stop_at_parameters_ends_at_the_named_methods_parameter(chained):
    """Naming `inner` ends the walk AT `inner`'s parameter 0 instead of crossing to `outer`:
    the reader asked whether the receiver came from that parameter, and it did. The end is
    no reason — nothing went unresolved — and only the parameter. Naming a method the path
    does not reach changes nothing."""
    inner = _symbol(_CHAIN, "inner", _TAKES_CONTEXT)
    outer = _symbol(_CHAIN, "outer", _TAKES_CONTEXT)
    assert _ends(chained, inner, 0, frozenset({inner})) == (Producer(parameter=(inner, 0)),)
    assert _ends(chained, inner, 0, frozenset({outer})) == (Producer(parameter=(outer, 0)),)
    handle = _symbol(_CHAIN, "handle", _TAKES_CONTEXT)
    assert _ends(chained, inner, 0, frozenset({handle})) == _ends(chained, inner, 0)


@pytest.mark.pins("values.a-producer-walk-STOPS-at-a-named-methods-parameter")
def test_a_next_inside_a_lambda_reaches_the_handlers_captured_parameter(chained):
    """`u -> ctx.next()` inside `handle`: the body's parameter 0 is the capture, and the
    capture edge crosses it to the capture site's argument — `handle`'s parameter 0. Named or
    not, the end is the HANDLER's context parameter, never the lambda body's slot."""
    handle = _symbol(_CHAIN, "handle", _TAKES_CONTEXT)
    body = _symbol(_CHAIN, "lambda$handle$0", _CAPTURED)
    assert _ends(chained, body, 0) == (Producer(reason="external", parameter=(handle, 0)),)
    assert _ends(chained, body, 0, frozenset({handle})) == (Producer(parameter=(handle, 0)),)


@pytest.mark.pins("values.the-parameter-an-external-answer-ended-at-is-OUTSIDE-its-equality")
def test_a_stop_set_no_path_reaches_ends_every_path_as_no_stop_does(walked):
    """Every site and slot of the main fixture, read by the producer reader with nothing
    named to stop at and with a stop set no path reaches: the same ends, field for field. A
    parameter is named only on an `external` end that names no call, and an `external`
    answer carrying a parameter compares equal to one without — the parameter is not part of
    what the answer IS. That the existing readers' output did not move is shown by their own
    tests, which pass unchanged; this test does not compare against the code before it."""
    index = value_index(walked)
    declared = {_FACTORY_IDENTITY}
    nowhere = frozenset({_symbol(_CHAIN, "nowhere", "()V")})
    for site in walked.query("call_sites"):
        for slot in [*range(len(site["arguments"] or [])), RECEIVER]:
            plain = producers_of(index, site, slot, replace(PRODUCER, declared=declared))
            assert (
                producers_of(
                    index,
                    site,
                    slot,
                    replace(PRODUCER, declared=declared, stop_at_parameters_of=nowhere),
                )
                == plain
            )
            for end in plain:
                if end.parameter is not None:
                    assert end.reason == "external" and end.caller is None
    assert Answer(kind="unresolved", reason="external") == replace(
        Answer(kind="unresolved", reason="external"), parameter=("m", 0)
    )


@pytest.mark.pins("values.a-descended-FRAME-answers-before-the-stop")
def test_a_stop_set_method_entered_through_its_return_answers_its_callers_argument(chained):
    """`log(ctx).next()` in `relay`: the walk enters `log` through its return, so `log`'s
    parameter 0 is `relay`'s argument at that call, and the end is `relay`'s parameter —
    even with `log` named. Stopping in `log` would blame a handler that never received this
    context."""
    relay = _symbol(_CHAIN, "relay", _TAKES_CONTEXT)
    log = _symbol(_CHAIN, "log", _LOGS)
    assert _ends(chained, relay, 1, frozenset({log})) == (
        Producer(reason="external", parameter=(relay, 0)),
    )
    assert _ends(chained, relay, 1, frozenset({log, relay})) == (Producer(parameter=(relay, 0)),)


@pytest.mark.pins("values.two-callerless-WRITERS-are-two-named-ends")
def test_two_callerless_writers_of_one_field_name_both_parameters(chained):
    """The field is written from `first`'s parameter 0 and from `second`'s, and nothing in the
    module calls either: two `external` ends at two parameters, each named. They compare
    equal as answers, so the value walk still answers one `external`."""
    held = _symbol(_CHAIN, "held", "()V")
    ends = producers_of(value_index(chained), _at(chained, held, 0), 0, PRODUCER)
    assert ends == (
        Producer(reason="external", parameter=(_symbol(_CHAIN, "first", _TAKES_CONTEXT), 0)),
        Producer(reason="external", parameter=(_symbol(_CHAIN, "second", _TAKES_CONTEXT), 0)),
    )
    assert _reasons(_bindings(chained, held, 0)) == ["external"]


@pytest.mark.pins("values.a-producer-end-at-a-callerless-parameter-NAMES-it")
def test_a_handler_that_is_itself_a_lambda_ends_at_the_lambdas_own_parameter(chained):
    """`route.handler(ctx -> ctx.next())`: the lambda captured nothing, so its parameter 0 is
    the framework's to supply, and the end names the lambda body's own parameter."""
    own = _symbol(_CHAIN, "lambda$register$1", _TAKES_CONTEXT)
    assert _ends(chained, own, 0) == (Producer(reason="external", parameter=(own, 0)),)


# **Per-path truth, rules 1-3** (spec 2026-11-02): a value HANDED to another method inside
# its `escapes` window. `Options` is built by an unscanned static factory, so the value walk
# answers `external` for it where nothing touches it, and the chain reader names the factory.
# Each `Uses#<name>()` builds one, does one thing with it, and hands it to `Client.of` — the
# use. `Setup` holds the module's own methods the value is handed to.
_OPTIONS = _PKG + "Options#"
_OPTIONS_TYPE = "L" + _OPTIONS[:-1] + ";"
_TAKES_OPTIONS = "(" + _OPTIONS_TYPE + ")V"
_CREATE = (_OPTIONS, "create", "()" + _OPTIONS_TYPE)
_SET_HOST = (_OPTIONS, "setHost", "(Ljava/lang/String;)" + _OPTIONS_TYPE)
_SET_PORT = (_OPTIONS, "setPort", "(I)" + _OPTIONS_TYPE)
_CLIENT_OF = (_PKG + "Client#", "of", _TAKES_OPTIONS)
_SETUP = _PKG + "Setup#"
_TUNER = _PKG + "Tuner#"
_SILENT_TUNER = _PKG + "SilentTuner#"
_USES = _PKG + "Uses#"
_OPTIONS_SETTERS = frozenset({_SET_HOST, _SET_PORT})


def _setup(name: str, *sites: Fact, owner: str = _SETUP) -> list[Fact]:
    """`void <owner>.<name>(Options o) { … }`: a body this module has, so `call_edges`
    resolves a call to it."""
    return [_declared(owner, name, _TAKES_OPTIONS), _void(owner, name, _TAKES_OPTIONS), *sites]


def _on_parameter(method: str, ordinal: int, target: tuple[str, str, str], **given: Any) -> Fact:
    """A call made on `method`'s parameter 0."""
    return _site(method, ordinal, target, kind="virtual", receiver_parameter=0, **given)


def _hands_parameter(method: str, ordinal: int, target: tuple[str, str, str], **given: Any) -> Fact:
    """`method` hands its parameter 0 on, as argument 0 of `target`."""
    return _site(
        method, ordinal, target, arguments=[CallArgument(kind="parameter", value=0)], **given
    )


def _uses(name: str, *between: Fact, last: int) -> list[Fact]:
    """`void Uses.<name>() { Options o = Options.create(); <between>; Client.of(o); }` — the
    value is id 1, `between` occupies ordinals 1..`last - 1`, and the use is at `last`."""
    caller = _symbol(_USES, name, "()V")
    return [
        _declared(_USES, name, "()V"),
        _site(caller, 0, _CREATE, result=1),
        *between,
        _site(caller, last, _CLIENT_OF, arguments=_results(1)),
    ]


def _handed(name: str, ordinal: int, target: tuple[str, str, str], **given: Any) -> Fact:
    """`Uses.<name>` hands the value (id 1) to `target` as argument 0."""
    return _site(_symbol(_USES, name, "()V"), ordinal, target, arguments=_results(1), **given)


def _capture(name: str, *body: Fact, mapped: bool = True) -> list[Fact]:
    """`void Uses.<name>() { o = create(); Runnable r = () -> lambda$<name>$0(o); run(r);
    Client.of(o); }`: the capture site hands `o` to the `dynamic` site (result 4), whose body
    `lambda$<name>$0(Options)` holds `body`. `mapped` False leaves out the `lambda` entry the
    capture fold reads, so nothing says which parameter `o` lands on."""
    caller = _symbol(_USES, name, "()V")
    lambda_body = method_descriptor(_USES, f"lambda${name}$0", _TAKES_OPTIONS)
    run = _site(
        caller,
        2,
        (_PKG + "Executor#", "run", "(Ljava/lang/Runnable;)V"),
        arguments=[CallArgument(kind="lambda", symbol=lambda_body, captures=1, source=4)]
        if mapped
        else [CallArgument(kind="unresolved", source=4)],
    )
    return [
        *_uses(
            name,
            _handed(
                name,
                1,
                (
                    "java/lang/invoke/LambdaMetafactory#",
                    "metafactory",
                    "(" + _OPTIONS_TYPE + ")Ljava/lang/Runnable;",
                ),
                kind="dynamic",
                result=4,
            ).model_copy(update={"implementation": lambda_body}),
            run,
            last=3,
        ),
        *_setup(f"lambda${name}$0", *body, owner=_USES),
    ]


# Fix round 1's shapes. `Setup.send(o)` takes the value and uses it itself (C1); a String
# logged through SLF4J's `info(String, Object)` (M1); a value inside an array or a merge (M3);
# a body whose call on its parameter cannot name its receiver (M4); a functional interface a
# lambda implements (M5); a hand-off through a compiler-emitted default-argument bridge (M8);
# and a concat operand changed before and after the concat (`_joined`).
_CUSTOMIZER = _PKG + "Customizer#"
_NOOP_CUSTOMIZER = _PKG + "NoopCustomizer#"
_QUIET = _PKG + "Quiet#"
_NOOP_QUIET = _PKG + "NoopQuiet#"
_OTHER_QUIET = _PKG + "OtherQuiet#"
_TUNING = _PKG + "Tuning#"
_TUNE = "(" + _OPTIONS_TYPE + "I)V"
_TUNE_BRIDGE = "(L" + _TUNING[:-1] + ";" + _OPTIONS_TYPE + "IILjava/lang/Object;)V"
_SLF4J_INFO = ("org/slf4j/Logger#", "info", "(Ljava/lang/String;Ljava/lang/Object;)V")
_NULL_CHECK = (
    "kotlin/jvm/internal/Intrinsics#",
    "checkNotNullParameter",
    "(Ljava/lang/Object;Ljava/lang/String;)V",
)
_JOINED = _PKG + "Joined#"
_CONCAT_OBJECT = (
    "java/lang/invoke/StringConcatFactory#",
    "makeConcatWithConstants",
    "(Ljava/lang/Object;)Ljava/lang/String;",
)


def _interface(owner: str, implementation: str) -> list[Fact]:
    """`interface <owner> { void customize(Options o); }` and a class implementing it with a
    body that does nothing."""
    return [
        SymbolFact(
            document_id="doc_values",
            symbol=_MODULE + owner,
            construct_kind=ConstructKind.INTERFACE,
        ),
        _declared(owner, "customize", _TAKES_OPTIONS),
        SymbolFact(
            document_id="doc_values",
            symbol=_MODULE + implementation,
            construct_kind=ConstructKind.CLASS,
            interfaces=[_MODULE + owner],
        ),
        *_setup("customize", owner=implementation),
    ]


def _through_interface(name: str, owner: str) -> list[Fact]:
    """`Uses.<name>`: `customizer.customize(o)` through the interface, the customizer a field."""
    return _uses(
        name,
        _site(
            _symbol(_USES, name, "()V"),
            1,
            (owner, "customize", _TAKES_OPTIONS),
            kind="interface",
            receiver_field=_USES + "customizer.",
            arguments=_results(1),
        ),
        last=2,
    )


def _joined_facts(name: str, touched_at: int, concat_at: int) -> list[Fact]:
    """`Joined.<name>`: `n = Name.of("raw-notify")`, `n + "/orders"` and a call made on `n`,
    in the order the two ordinals say, then the address used."""
    caller = _symbol(_JOINED, name, "()V")
    return [
        _declared(_JOINED, name, "()V"),
        _site(caller, 0, (_NAME, "of", _OF_ONE), arguments=_string("raw-notify"), result=5),
        _site(caller, touched_at, (_NAME, "touch", "()V"), kind="virtual", receiver=5),
        _site(caller, concat_at, _CONCAT_OBJECT, kind="dynamic", arguments=_results(5), result=12),
        _site(
            caller,
            3,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="concat", source=12, value="{}/orders")],
        ),
    ]


def _fix_round_facts() -> list[Fact]:
    send = _symbol(_SETUP, "send", _TAKES_OPTIONS)
    tuned_send = _symbol(_SETUP, "tunedSend", _TAKES_OPTIONS)
    checked = _symbol(_SETUP, "checkedSend", _TAKES_OPTIONS)
    defaulting = _symbol(_SETUP, "defaulting", _TAKES_OPTIONS)
    own = _symbol(_SETUP, "ownCall", _TAKES_OPTIONS)
    stored_result = _symbol(_SETUP, "storeResult", _TAKES_OPTIONS)
    named = _symbol(_SETUP, "logName", _TAKES_STRING)
    return [
        # `send(o) { configure(o); Client.of(o); }` and `tunedSend(o) { o.setHost("t");
        # Client.of(o); }`, each called once with a fresh `Options`.
        *_setup(
            "send",
            _hands_parameter(send, 0, (_SETUP, "configure", _TAKES_OPTIONS)),
            _hands_parameter(send, 1, _CLIENT_OF),
        ),
        *_setup(
            "tunedSend",
            _on_parameter(tuned_send, 0, _SET_HOST, arguments=_string("t")),
            _hands_parameter(tuned_send, 1, _CLIENT_OF),
        ),
        *_uses("viaSend", _handed("viaSend", 1, (_SETUP, "send", _TAKES_OPTIONS)), last=2),
        *_uses(
            "viaTunedSend",
            _handed("viaTunedSend", 1, (_SETUP, "tunedSend", _TAKES_OPTIONS)),
            last=2,
        ),
        # `checkedSend(o) { Intrinsics.checkNotNullParameter(o, "o"); Client.of(o); }` — the
        # null check a compiler writes at the top of every non-private function.
        *_setup(
            "checkedSend",
            _site(
                checked,
                0,
                _NULL_CHECK,
                arguments=[CallArgument(kind="parameter", value=0), *_string("o")],
            ),
            _hands_parameter(checked, 1, _CLIENT_OF),
        ),
        # `logName(String name) { log.info("{}", name); Client.named(name); }`, and a String
        # value handed to the same `info(String, Object)`, from a call and from a concat.
        _declared(_SETUP, "logName", _TAKES_STRING),
        _void(_SETUP, "logName", _TAKES_STRING),
        _site(
            named,
            0,
            _SLF4J_INFO,
            kind="interface",
            receiver_field=_SETUP + "log.",
            arguments=[*_string("{}"), CallArgument(kind="parameter", value=0)],
        ),
        _site(named, 1, _ONE_TARGET, arguments=[CallArgument(kind="parameter", value=0)]),
        *[
            fact
            for name, producer, kind in (
                ("slf4j", (_NAMES, "one", _MAKES_STRING), "static"),
                (
                    "slf4jConcat",
                    ("java/lang/invoke/StringConcatFactory#", "make", "()Ljava/lang/String;"),
                    "dynamic",
                ),
            )
            for fact in (
                _declared(_USES, name, "()V"),
                _site(_symbol(_USES, name, "()V"), 0, producer, kind=kind, result=1),
                _site(
                    _symbol(_USES, name, "()V"),
                    1,
                    _SLF4J_INFO,
                    kind="interface",
                    receiver_field=_USES + "log.",
                    arguments=[*_string("{}"), CallArgument(kind="unresolved", source=1)],
                ),
                _site(_symbol(_USES, name, "()V"), 2, _ONE_TARGET, arguments=_results(1)),
            )
        ],
        # `Lib.mutateAll(new Options[]{o})` and `configure(flag ? o : other)`.
        *_uses(
            "arrayed",
            _site(
                _symbol(_USES, "arrayed", "()V"),
                1,
                (_PKG + "Lib#", "mutateAll", "([" + _OPTIONS_TYPE + ")V"),
                arguments=[CallArgument(kind="array", elements=_results(1))],
            ),
            last=2,
        ),
        *_uses(
            "merged",
            _site(
                _symbol(_USES, "merged", "()V"),
                1,
                (_SETUP, "configure", _TAKES_OPTIONS),
                arguments=[CallArgument(kind="merge", candidates=_results(1, 9))],
            ),
            last=2,
        ),
        # `defaulting(o) { if (o == null) o = new Options(); o.setPort(1); }` — the call's
        # receiver merges the parameter with the `new`, so the facts name neither — and
        # `ownCall(o) { this.helper(); }`, a call on a receiver of another type.
        *_setup(
            "defaulting",
            _site(
                defaulting,
                0,
                _SET_PORT,
                kind="virtual",
                arguments=[CallArgument(kind="number", value=1)],
            ),
        ),
        *_setup("ownCall", _site(own, 0, (_SETUP, "helper", "()V"), kind="virtual")),
        *_uses(
            "defaulted", _handed("defaulted", 1, (_SETUP, "defaulting", _TAKES_OPTIONS)), last=2
        ),
        *_uses("ownCalled", _handed("ownCalled", 1, (_SETUP, "ownCall", _TAKES_OPTIONS)), last=2),
        # `storeResult(o) { this.options = o.setPort(1); }` — a configuring call's result,
        # stored.
        *_setup(
            "storeResult",
            _on_parameter(
                stored_result,
                0,
                _SET_PORT,
                arguments=[CallArgument(kind="number", value=1)],
                result=3,
            ),
        ),
        FieldWriteFact(
            document_id="doc_values",
            field=_SETUP + "options.",
            value=CallArgument(kind="unresolved", source=3),
            written_by=stored_result,
        ),
        *_uses(
            "storedResult",
            _handed("storedResult", 1, (_SETUP, "storeResult", _TAKES_OPTIONS)),
            last=2,
        ),
        # `Customizer` is implemented by a lambda somewhere in the module; `Quiet` is not.
        *_interface(_CUSTOMIZER, _NOOP_CUSTOMIZER),
        *_interface(_QUIET, _NOOP_QUIET),
        SymbolFact(
            document_id="doc_values",
            symbol=_MODULE + _OTHER_QUIET,
            construct_kind=ConstructKind.CLASS,
            interfaces=[_MODULE + _QUIET],
        ),
        *_setup("customize", owner=_OTHER_QUIET),
        _declared(_USES, "lambdas", "()V"),
        _site(
            _symbol(_USES, "lambdas", "()V"),
            0,
            ("java/lang/invoke/LambdaMetafactory#", "metafactory", "()L" + _CUSTOMIZER[:-1] + ";"),
            kind="dynamic",
            result=1,
        ).model_copy(
            update={"implementation": method_descriptor(_USES, "lambda$lambdas$0", _TAKES_OPTIONS)}
        ),
        *_setup(
            "lambda$lambdas$0",
            _on_parameter(
                _symbol(_USES, "lambda$lambdas$0", _TAKES_OPTIONS),
                0,
                _SET_PORT,
                arguments=[CallArgument(kind="number", value=443)],
            ),
            owner=_USES,
        ),
        *_through_interface("customized", _CUSTOMIZER),
        *_through_interface("quieted", _QUIET),
        # `tuning.tune(o)` with its `port` left to its default: the compiler calls the static
        # `tune$default(tuning, o, 0, 2, null)`, and `tune(o, port)` sets the port on `o`.
        _type(_TUNING),
        _declared(_TUNING, "tune", _TUNE),
        _void(_TUNING, "tune", _TUNE),
        _on_parameter(
            _symbol(_TUNING, "tune", _TUNE),
            0,
            _SET_PORT,
            arguments=[CallArgument(kind="parameter", value=1)],
        ),
        SymbolFact(
            document_id="doc_values",
            symbol=_symbol(_TUNING, "tune$default", _TUNE_BRIDGE),
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _TUNING,
            modifiers={"static": True, "synthetic": True},
            bridge_of="tune",
        ),
        *_uses(
            "bridged",
            _site(
                _symbol(_USES, "bridged", "()V"),
                1,
                (_TUNING, "tune$default", _TUNE_BRIDGE),
                arguments=[
                    CallArgument(kind="instance", symbol=_TUNING, source=70),
                    CallArgument(kind="unresolved", source=1),
                    CallArgument(kind="number", value=0),
                    CallArgument(kind="number", value=2),
                    CallArgument(kind="null"),
                ],
            ),
            last=2,
        ),
        # The concat operand touched AFTER the concat built the string, and BEFORE.
        *_joined_facts("after", touched_at=2, concat_at=1),
        *_joined_facts("before", touched_at=1, concat_at=2),
    ]


def _handoff_facts() -> list[Fact]:
    configure = _symbol(_SETUP, "configure", _TAKES_OPTIONS)
    relay = _symbol(_SETUP, "relay", _TAKES_OPTIONS)
    leak = _symbol(_SETUP, "leak", _TAKES_OPTIONS)
    loop = _symbol(_SETUP, "loop", _TAKES_OPTIONS)
    tune = _symbol(_TUNER, "tune", _TAKES_OPTIONS)
    ordered = _symbol(_USES, "ordered", "()V")
    return [
        _type(_SETUP),
        _type(_USES),
        _type(_TUNER),
        # `SilentTuner extends Tuner` and overrides `tune` with a body that does nothing, so
        # a virtual `tuner.tune(o)` runs one of two bodies.
        SymbolFact(
            document_id="doc_values",
            symbol=_MODULE + _SILENT_TUNER,
            construct_kind=ConstructKind.CLASS,
            superclass=_MODULE + _TUNER,
        ),
        # `configure(o) { o.setPort(9090); }`
        *_setup(
            "configure",
            _on_parameter(
                configure, 0, _SET_PORT, arguments=[CallArgument(kind="number", value=9090)]
            ),
        ),
        # `relay(o) { configure(o); o.setHost("relayed"); }` — hands it on again.
        *_setup(
            "relay",
            _hands_parameter(relay, 0, (_SETUP, "configure", _TAKES_OPTIONS)),
            _on_parameter(relay, 1, _SET_HOST, arguments=_string("relayed")),
        ),
        # `leak(o) { Registry.keep(o); }` — into code this module does not have.
        *_setup("leak", _hands_parameter(leak, 0, (_REGISTRY, "keep", "(Ljava/lang/Object;)V"))),
        # `loop(o) { o.setPort(1); loop(o); }`
        *_setup(
            "loop",
            _on_parameter(loop, 0, _SET_PORT, arguments=[CallArgument(kind="number", value=1)]),
            _hands_parameter(loop, 1, (_SETUP, "loop", _TAKES_OPTIONS)),
        ),
        # `store(o) { this.options = o; }`
        *_setup("store"),
        FieldWriteFact(
            document_id="doc_values",
            field=_SETUP + "options.",
            from_parameter=0,
            written_by=_symbol(_SETUP, "store", _TAKES_OPTIONS),
        ),
        # `Tuner.tune(o) { o.setPort(8080); }` and `SilentTuner.tune(o) { }`.
        *_setup(
            "tune",
            _on_parameter(tune, 0, _SET_PORT, arguments=[CallArgument(kind="number", value=8080)]),
            owner=_TUNER,
        ),
        *_setup("tune", owner=_SILENT_TUNER),
        _declared(_SILENT_TUNER, "<init>", "()V"),
        # Nothing between the factory and the use: the near-miss every arm below is read
        # against.
        *_uses("untouched", last=1),
        # `configure(o)` alone, and `configure(o)` between two calls made on the value.
        *_uses(
            "configured", _handed("configured", 1, (_SETUP, "configure", _TAKES_OPTIONS)), last=2
        ),
        *_uses(
            "ordered",
            _site(
                ordered, 1, _SET_HOST, kind="virtual", receiver=1, arguments=_string("a"), result=2
            ),
            _handed("ordered", 2, (_SETUP, "configure", _TAKES_OPTIONS)),
            _site(
                ordered, 3, _SET_HOST, kind="virtual", receiver=1, arguments=_string("b"), result=3
            ),
            last=4,
        ),
        *_uses("relayed", _handed("relayed", 1, (_SETUP, "relay", _TAKES_OPTIONS)), last=2),
        *_uses("leaked", _handed("leaked", 1, (_SETUP, "leak", _TAKES_OPTIONS)), last=2),
        *_uses("kept", _handed("kept", 1, (_REGISTRY, "keep", "(Ljava/lang/Object;)V")), last=2),
        *_uses("looped", _handed("looped", 1, (_SETUP, "loop", _TAKES_OPTIONS)), last=2),
        *_uses("stored", _handed("stored", 1, (_SETUP, "store", _TAKES_OPTIONS)), last=2),
        *_uses(
            "tuned",
            _site(
                _symbol(_USES, "tuned", "()V"),
                1,
                (_TUNER, "tune", _TAKES_OPTIONS),
                kind="virtual",
                receiver_field=_USES + "tuner.",
                arguments=_results(1),
            ),
            last=2,
        ),
        # `Runnable r = () -> …o…; executor.run(r);` — a capture at an `invokedynamic` site,
        # mapped to the body's parameter by the capture fold (the lambda entry `run` takes), and
        # the same capture with nothing naming its body's parameters.
        *_capture("captured"),
        *_capture(
            "capturedBusy",
            _on_parameter(
                _symbol(_USES, "lambda$capturedBusy$0", _TAKES_OPTIONS),
                0,
                _SET_PORT,
                arguments=[CallArgument(kind="number", value=443)],
            ),
        ),
        *_capture("capturedUnmapped", mapped=False),
        *_fix_round_facts(),
        # The value handed to code this module does not have, where the parameter it lands on
        # cannot be changed by anything (rule 3), and the same with an `Object` parameter.
        *[
            fact
            for name, descriptor in (
                ("logged", "(Ljava/lang/String;)V"),
                ("counted", "(J)V"),
                ("boxed", "(Ljava/lang/Integer;)V"),
                ("objected", "(Ljava/lang/Object;)V"),
            )
            for fact in _uses(name, _handed(name, 1, (_PKG + "Log#", "info", descriptor)), last=2)
        ],
    ]


@pytest.fixture(scope="module")
def handoffs(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    tmp_path = tmp_path_factory.mktemp("values_handoffs")
    facts = tmp_path / "facts"
    write_fact_file(facts / "handoffs.jsonl", _document(), straight_line(_handoff_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


def _use_of(workspace: DuckDbWorkspace, name: str, configuring: frozenset = frozenset()):
    """The chain reader on `Uses.<name>`'s use of the value, with `configuring` declared."""
    caller = _symbol(_USES, name, "()V")
    last = max(row["ordinal"] for row in workspace.query("call_sites") if row["caller"] == caller)
    return producers_of(
        value_index(workspace),
        _at(workspace, caller, last),
        0,
        replace(CHAIN, declared={(_CREATE[0], _CREATE[1])}, configuring=configuring),
    )


def _walked_use(workspace: DuckDbWorkspace, name: str) -> list[str | None]:
    """The value walk's reasons at `Uses.<name>`'s use of the value."""
    caller = _symbol(_USES, name, "()V")
    last = max(row["ordinal"] for row in workspace.query("call_sites") if row["caller"] == caller)
    return _reasons(_bindings(workspace, caller, last))


def test_a_value_nothing_is_done_to_resolves_as_before(handoffs):
    """The control every hand-off test below is read against: factory, then use."""
    caller = _symbol(_USES, "untouched", "()V")
    assert _walked_use(handoffs, "untouched") == ["external"]
    [producer] = _use_of(handoffs, "untouched", _OPTIONS_SETTERS)
    assert producer.chain == ((caller, 0),)


@pytest.mark.pins("values.a-HAND-OFF-into-a-body-we-have-is-walked-into")
def test_a_hand_off_into_a_configuring_method_joins_the_chain_at_its_place(handoffs):
    """`o = create(); o.setHost("a"); configure(o); o.setHost("b"); Client.of(o)`, where
    `configure` calls `o.setPort(9090)`: the hand-off is walked into, and the call it makes
    on its parameter takes the hand-off's place in the chain — between the two `setHost`s."""
    ordered = _symbol(_USES, "ordered", "()V")
    configure = _symbol(_SETUP, "configure", _TAKES_OPTIONS)
    [producer] = _use_of(handoffs, "ordered", _OPTIONS_SETTERS)
    assert (producer.chain, producer.rooted) == (
        ((ordered, 0), (ordered, 1), (configure, 0), (ordered, 3)),
        True,
    )


@pytest.mark.pins("values.a-HAND-OFF-into-a-body-we-have-is-walked-into")
def test_a_hand_off_handed_on_again_is_followed_in_order(handoffs):
    """`relay(o) { configure(o); o.setHost("relayed"); }`: the second hand-off is followed
    too, and its call lands where `relay` makes it — before `relay`'s own `setHost`."""
    relayed = _symbol(_USES, "relayed", "()V")
    [producer] = _use_of(handoffs, "relayed", _OPTIONS_SETTERS)
    assert producer.chain == (
        (relayed, 0),
        (_symbol(_SETUP, "configure", _TAKES_OPTIONS), 0),
        (_symbol(_SETUP, "relay", _TAKES_OPTIONS), 1),
    )


@pytest.mark.pins("values.a-HAND-OFF-into-a-body-we-have-is-walked-into")
def test_a_body_that_does_to_the_value_what_no_reader_declared_is_an_escape(handoffs):
    """**Rule 1 is the general walk rule, not a chain-reader feature.** `configure(o)` sets
    the port, and a reader that declares no configuring call — the value walk itself, and a
    producer reader asking only which call built the value — reads that as a call nothing
    says the effect of: `escapes`, exactly as if `o.setPort(9090)` were written in place.
    Before rule 1 both answered as though `configure(o)` were not there."""
    assert _walked_use(handoffs, "configured") == ["escapes"]
    assert _use_of(handoffs, "configured") == (Producer(reason="escapes"),)
    [producer] = _use_of(handoffs, "configured", _OPTIONS_SETTERS)
    assert producer.chain[-1] == (_symbol(_SETUP, "configure", _TAKES_OPTIONS), 0)


@pytest.mark.pins("values.a-hand-off-to-code-we-do-NOT-have-escapes")
def test_a_hand_off_to_code_this_module_does_not_have_escapes(handoffs):
    """`Registry.keep(o)` — a callee `call_edges` leaves NULL — directly, and from inside a
    body the value was handed to (`leak(o)`): what that code does to `o` is unknown, so the
    path is `escapes`, never "nothing happened"."""
    for name in ("kept", "leaked"):
        assert _walked_use(handoffs, name) == ["escapes"], name
        assert _use_of(handoffs, name, _OPTIONS_SETTERS) == (Producer(reason="escapes"),), name


@pytest.mark.pins("values.a-capture-the-body-does-NOTHING-with-is-not-a-hand-off")
def test_a_capture_the_lambda_does_nothing_with_is_not_a_hand_off(handoffs):
    """A capture into a lambda whose body does nothing to the captured parameter cannot
    change the value (spec rule 2 as amended in fix round 1, M6): the capture fold names the
    parameter it lands on, and the body's window over it is empty."""
    assert _walked_use(handoffs, "captured") == ["external"]
    caller = _symbol(_USES, "captured", "()V")
    assert [p.chain for p in _use_of(handoffs, "captured", _OPTIONS_SETTERS)] == [((caller, 0),)]


@pytest.mark.pins("values.a-DYNAMIC-hand-off-escapes")
def test_a_capture_the_lambda_does_anything_with_escapes(handoffs):
    """When the body runs is not known, so a body that does anything to the captured value —
    here a configuring `setPort`, which a chain reader would otherwise gather — is `escapes`;
    and a capture nothing maps to a parameter is `escapes` too."""
    for name in ("capturedBusy", "capturedUnmapped"):
        assert _walked_use(handoffs, name) == ["escapes"], name
        assert _use_of(handoffs, name, _OPTIONS_SETTERS) == (Producer(reason="escapes"),), name


@pytest.mark.pins("values.a-FIELD-WRITE-of-a-handed-value-escapes")
def test_a_body_that_stores_the_value_in_a_field_escapes(handoffs):
    """`store(o) { this.options = o; }`: once in a field, anything can change it later."""
    assert _walked_use(handoffs, "stored") == ["escapes"]
    assert _use_of(handoffs, "stored", _OPTIONS_SETTERS) == (Producer(reason="escapes"),)


@pytest.mark.pins("values.an-IMMUTABLE-hand-off-is-not-a-hand-off")
def test_a_value_handed_where_it_cannot_be_changed_is_not_a_hand_off(handoffs):
    """Rule 3: read off the SITE's descriptor, a `String`, a primitive or a boxed primitive
    parameter cannot be changed by the callee, so `log.info(url)` before `client.get(url)`
    keeps the value. The same hand-off typed `Object` is a hand-off into code we do not
    have, and escapes."""
    for name in ("logged", "counted", "boxed"):
        assert _walked_use(handoffs, name) == ["external"], name
        assert [p.chain[-1][1] for p in _use_of(handoffs, name, _OPTIONS_SETTERS)] == [0], name
    assert _walked_use(handoffs, "objected") == ["escapes"]


@pytest.mark.pins("values.several-CALLEES-of-one-hand-off-are-several-paths")
def test_a_hand_off_with_two_callees_is_two_paths_never_one(handoffs):
    """`tuner.tune(o)` dispatches to `Tuner.tune` (sets port 8080) or `SilentTuner.tune`
    (does nothing): two paths, each its own chain — never one chain merging both."""
    tuned = _symbol(_USES, "tuned", "()V")
    chains = sorted(producer.chain for producer in _use_of(handoffs, "tuned", _OPTIONS_SETTERS))
    assert chains == [
        ((tuned, 0),),
        ((tuned, 0), (_symbol(_TUNER, "tune", _TAKES_OPTIONS), 0)),
    ]
    caller = _symbol(_USES, "tuned", "()V")
    bindings = _bindings(handoffs, caller, 2)
    assert sorted(_reasons(bindings), key=str) == ["escapes", "external"]
    assert len({binding.path for binding in bindings}) == 2


@pytest.mark.pins("values.a-hand-off-REPEATED-on-its-own-path-is-a-cycle")
def test_a_hand_off_that_returns_to_itself_is_a_cycle(handoffs):
    """`loop(o) { o.setPort(1); loop(o); }`: the second entry into `loop` is a repeat."""
    assert _use_of(handoffs, "looped", _OPTIONS_SETTERS) == (Producer(reason="cycle"),)


@pytest.mark.pins("values.a-method-reads-its-OWN-PARAMETER-window")
def test_a_methods_own_parameter_is_windowed_from_entry_to_the_use(handoffs):
    """C1: `send(o) { configure(o); Client.of(o); }` called with a fresh `Options`. The
    window of `o` runs from `send`'s entry to the use, so the hand-off inside `send` is read
    exactly as the caller's would be — the spec's own §1 example moved into a helper."""
    send = _symbol(_SETUP, "send", _TAKES_OPTIONS)
    via = _symbol(_USES, "viaSend", "()V")
    configure = _symbol(_SETUP, "configure", _TAKES_OPTIONS)
    site = _at(handoffs, send, 1)
    assert _reasons(resolve_site(handoffs, site)) == ["escapes"]
    [producer] = producers_of(
        value_index(handoffs),
        site,
        0,
        replace(CHAIN, declared={(_CREATE[0], _CREATE[1])}, configuring=_OPTIONS_SETTERS),
    )
    assert (producer.chain, producer.rooted) == (((via, 0), (configure, 0)), True)
    tuned = _symbol(_SETUP, "tunedSend", _TAKES_OPTIONS)
    [producer] = producers_of(
        value_index(handoffs),
        _at(handoffs, tuned, 1),
        0,
        replace(CHAIN, declared={(_CREATE[0], _CREATE[1])}, configuring=_OPTIONS_SETTERS),
    )
    assert producer.chain == ((_symbol(_USES, "viaTunedSend", "()V"), 0), (tuned, 0))


_VERBS = _PKG + "Verbs#"
_HTTP_METHOD = "org/springframework/http/HttpMethod#"
_DO_EXECUTE = "(Lorg/springframework/http/HttpMethod;)V"


def _identity_facts() -> list[Fact]:
    """apollo-portal's `RetryableRestTemplate#doExecute(HttpMethod method, …)`, cut down:
    `HttpMethod.GET.equals(method)` — a hand-off of `method` to code this module does not
    have — then `Rest.exchange("/q", method)`; `get()` calls it with `HttpMethod.GET` and
    `put()` with `HttpMethod.PUT`. And `handed()`, the same hand-off of an `Options` object
    whose contents the reader asks for."""
    execute = _symbol(_VERBS, "doExecute", _DO_EXECUTE)
    exchange = (_PKG + "Rest#", "exchange", "(Ljava/lang/String;" + _DO_EXECUTE[1:])
    facts: list[Fact] = [
        _type(_VERBS),
        _declared(_VERBS, "doExecute", _DO_EXECUTE),
        _void(_VERBS, "doExecute", _DO_EXECUTE),
        _site(
            execute,
            0,
            (_HTTP_METHOD, "equals", "(Ljava/lang/Object;)Z"),
            kind="virtual",
            receiver_field=_HTTP_METHOD + "GET.",
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _site(
            execute,
            1,
            exchange,
            arguments=[
                CallArgument(kind="string", value="/q"),
                CallArgument(kind="parameter", value=0),
            ],
        ),
    ]
    for name, verb in (("get", "GET"), ("put", "PUT")):
        facts += [
            _declared(_VERBS, name, "()V"),
            _void(_VERBS, name, "()V"),
            _site(
                _symbol(_VERBS, name, "()V"),
                0,
                (_VERBS, "doExecute", _DO_EXECUTE),
                arguments=[CallArgument(kind="enum", symbol=f"{_HTTP_METHOD}{verb}.")],
            ),
        ]
    return facts


@pytest.mark.pins("values.WHICH-CONSTANT-a-value-is-is-not-changed-by-a-hand-off")
def test_which_constant_a_value_is_survives_a_hand_off(tmp_path: Path):
    """Rule 8 (ruled by the user 2026-11-02, "identity is not content"): Java hands a callee a
    copy of the reference, so no callee can make the caller's `method` another constant.
    `HttpMethod.GET.equals(method)` hands `method` to the JDK, which rule 2 reads as
    `escapes` for a reader of an object's CONTENTS — but the answer here is WHICH constant
    the value is, and that is `GET` on one path and `PUT` on the other, whatever `equals`
    did. Before rule 8 both paths answered `escapes` and apollo-portal lost 51 verbs."""
    facts = tmp_path / "facts"
    write_fact_file(facts / "identity.jsonl", _document(), straight_line(_identity_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    try:
        workspace.load_facts(facts)
        record_return_flows(workspace)
        record_call_edges(workspace)
        bindings = _bindings(workspace, _symbol(_VERBS, "doExecute", _DO_EXECUTE), 1)
        assert sorted(
            (binding.slots[1].kind, binding.slots[1].literal_kind, binding.slots[1].value)
            for binding in bindings
        ) == [
            ("literal", "symbol", f"{_HTTP_METHOD}GET."),
            ("literal", "symbol", f"{_HTTP_METHOD}PUT."),
        ]
    finally:
        workspace.close()


@pytest.mark.pins("values.only-a-DECLARATION-answer-passes-a-hand-off")
def test_an_objects_contents_still_escape_a_hand_off(handoffs):
    """The near-miss for rule 8: `Registry.keep(o)` hands an `Options` object to code this
    module does not have. Its CONTENTS may have changed, and the answer is about them (the
    value walk's `external` producer, a chain reader's chain), so the path stays `escapes`."""
    assert _walked_use(handoffs, "kept") == ["escapes"]
    assert _use_of(handoffs, "kept", _OPTIONS_SETTERS) == (Producer(reason="escapes"),)


@pytest.mark.pins("values.a-COMPILER-NULL-CHECK-is-not-a-hand-off")
def test_a_compiler_null_check_is_not_a_hand_off(handoffs):
    """**The user's ruling of 2026-11-02**: `Intrinsics.checkNotNullParameter(o, "o")`, which
    the compiler (not the author) writes at the top of every non-private function and which
    only tests for null and throws, is not a hand-off. Recognised by its OWNER class, which the
    shipped `value-models/compiler-null-checks.yml` declares, so a walk handed the shipped
    catalogs' `not_hand_offs` reads past it; the same call with no owner declared is a call
    into code this module does not have, `escapes`, as every such call is."""
    checked = _symbol(_SETUP, "checkedSend", _TAKES_OPTIONS)
    owners = YamlCatalogSource(catalogs_dir()).not_hand_offs()
    assert _NULL_CHECK[0] in owners
    ruled = resolve_site(
        handoffs, _at(handoffs, checked, 1), value_index(handoffs, not_hand_offs=owners)
    )
    assert _reasons(ruled) == ["external"]
    unruled = resolve_site(handoffs, _at(handoffs, checked, 1), value_index(handoffs))
    assert _reasons(unruled) == ["escapes"]


@pytest.mark.pins("values.an-IMMUTABLE-VALUE-is-not-handed-off")
def test_a_string_handed_to_an_object_parameter_is_not_a_hand_off(handoffs):
    """M1: rule 3 is about the VALUE. SLF4J's `info(String, Object)` types the value's
    parameter `Object`, but a `String` — from a call declared to return one, from a concat,
    or a parameter declared as one — cannot be changed by anything, so `log.info("{}", url)`
    before the use keeps it."""
    for name in ("slf4j", "slf4jConcat"):
        assert _reasons(_bindings(handoffs, _symbol(_USES, name, "()V"), 2)) == ["external"], name
    assert _reasons(_bindings(handoffs, _symbol(_SETUP, "logName", _TAKES_STRING), 1)) == [
        "external"
    ]


@pytest.mark.pins("values.a-value-NESTED-in-an-argument-escapes")
def test_a_value_inside_an_array_or_a_merge_escapes(handoffs):
    """M3: `Lib.mutateAll(new Options[]{o})` and `configure(flag ? o : other)` reach the value
    below the top level of an argument, where no body can be followed per element: never
    "nothing happened"."""
    for name in ("arrayed", "merged"):
        assert _walked_use(handoffs, name) == ["escapes"], name
        assert _use_of(handoffs, name, _OPTIONS_SETTERS) == (Producer(reason="escapes"),), name


@pytest.mark.pins("values.an-UNREAD-RECEIVER-of-the-values-type-escapes")
def test_a_call_whose_receiver_may_be_the_reassigned_parameter_escapes(handoffs):
    """M4: `defaulting(o) { if (o == null) o = new Options(); o.setPort(1); }` — the receiver
    merges the parameter with the `new`, so the facts name neither; a call on an `Options`
    whose receiver they cannot name may be a call on the value. A call on a receiver of
    another type (`this.helper()`) is not."""
    assert _walked_use(handoffs, "defaulted") == ["escapes"]
    assert _use_of(handoffs, "defaulted", _OPTIONS_SETTERS) == (Producer(reason="escapes"),)
    assert _walked_use(handoffs, "ownCalled") == ["external"]


@pytest.mark.pins("values.a-hand-off-through-a-LAMBDA-IMPLEMENTED-type-escapes")
def test_a_hand_off_through_an_interface_a_lambda_implements_escapes(handoffs):
    """M5: `dispatch` lists no lambda as a candidate, so `customizer.customize(o)` on a type a
    lambda in this module implements reaches a body `call_edges` does not name: `escapes`.
    The same call through an interface no lambda implements is walked into, and its one
    body does nothing."""
    assert _walked_use(handoffs, "customized") == ["escapes"]
    assert _walked_use(handoffs, "quieted") == ["external"]


@pytest.mark.pins("values.a-hand-off-reads-the-PROJECTED-row")
def test_a_hand_off_through_a_default_argument_bridge_lands_on_the_siblings_parameter(handoffs):
    """M8: `tuning.tune(o)` compiled as `tune$default(tuning, o, 0, 2, null)`. Read raw, the
    value is slot 1, which is the sibling's `port`; read off the projection it is the
    sibling's parameter 0, the `Options` `tune` calls `setPort` on — so the call joins the
    chain."""
    bridged = _symbol(_USES, "bridged", "()V")
    [producer] = _use_of(handoffs, "bridged", _OPTIONS_SETTERS)
    assert producer.chain == ((bridged, 0), (_symbol(_TUNING, "tune", _TUNE), 0))


@pytest.mark.pins("values.a-CONCAT-OPERAND-is-used-at-the-concat")
def test_a_concat_operand_is_read_where_the_concat_uses_it(handoffs):
    """The concat site consumes its operand: a call on the operand AFTER it cannot change
    the string already built, so the address joins; the same call BEFORE it may have
    changed what was rendered, so the hole stays a hole."""
    identities = [_ADDRESS_IDENTITY]
    after = _identified(handoffs, _symbol(_JOINED, "after", "()V"), 3, identities)
    before = _identified(handoffs, _symbol(_JOINED, "before", "()V"), 3, identities)
    assert [b.slots[0].value for b in after] == ["raw-notify/orders"]
    assert [b.slots[0].value for b in before] == ["{}/orders"]


def test_bodies_that_all_do_the_same_are_one_path(handoffs):
    """Two callees that do the same thing to the value — `Quiet`'s two implementations both
    do nothing — are one path with no choice on it, not two bindings saying one thing."""
    caller = _symbol(_USES, "quieted", "()V")
    assert len(value_index(handoffs).call_edges.callees[(caller, 1)]) == 2
    bindings = _bindings(handoffs, _symbol(_USES, "quieted", "()V"), 2)
    assert [(b.path, _reasons([b])) for b in bindings] == [((), ["external"])]


def test_a_configuring_result_stored_in_a_field_escapes(handoffs):
    """`storeResult(o) { this.options = o.setPort(1); }`: the stored result is the same
    object, now in a field."""
    assert _use_of(handoffs, "storedResult", _OPTIONS_SETTERS) == (Producer(reason="escapes"),)


# **Rule 9** (spec 2026-11-02, the fact approved by the user that day): a call between a value's
# producer and its use that is not on every path to the use SPLITS the path — one where it ran,
# one where it did not. Each `Uses#<name>()` is written with the position the extractor gives
# it (`dominator`, `on_every_exit`), so the branch is in the facts as it is in the bytecode.


def _placed(
    fact: Fact,
    dominator: int | None,
    every: bool,
    post: int | None = None,
    returns: bool | None = None,
) -> Fact:
    """`fact` at a stated place in its method's control flow."""
    assert isinstance(fact, CallSiteFact)
    return fact.model_copy(
        update={
            "dominator": dominator,
            "on_every_exit": every,
            "post_dominator": post,
            "reaches_return": returns,
        }
    )


def _set(name: str, ordinal: int, target: tuple[str, str, str], argument: CallArgument, **given):
    """A setter called on the value (id 1) in `Uses.<name>`."""
    return _site(
        _symbol(_USES, name, "()V"),
        ordinal,
        target,
        kind="virtual",
        receiver=given.pop("receiver", 1),
        arguments=[argument],
        **given,
    )


_DONE = (_PKG + "Log#", "done", "()V")
_MAKES = "()" + _OPTIONS_TYPE


def _frame_facts() -> list[Fact]:
    """Review 3's C1 and m2 shapes, at the positions javac 21 gives them (the reviewer's
    `Frames.java` and `Shapes.throwsAfter`, read off the real extractor's output).

    - `send(o) { if (z) o.setPort(1); Client.of(o); }` and `y() { o = create(); if (z)
      o.setHost("h"); send(o); }`: one branched call in each of two frames, one use.
    - `Options makeZ() { o = create(); if (z) o.setPort(1); return o; }` and `viaMake() { o =
      makeZ(); if (z) o.setHost("h"); Client.of(o); }`: a factory's split and the caller's.
    - `boomed() { o = create(); if (tls) { o.setPort(443); Setup.boom(); } Client.of(o); }`,
      where `boom()` always throws: its body has a throw and no normal return.
    """
    send = _symbol(_SETUP, "send", _TAKES_OPTIONS)
    y = _symbol(_USES, "y", "()V")
    make_z = _symbol(_SETUP, "makeZ", _MAKES)
    via_make = _symbol(_USES, "viaMake", "()V")
    boomed = _symbol(_USES, "boomed", "()V")
    boom = _symbol(_SETUP, "boom", "()V")
    one = CallArgument(kind="number", value=1)
    return [
        *_setup(
            "send",
            _placed(
                _on_parameter(send, 0, _SET_PORT, arguments=[one], result=1), None, False, 1, True
            ),
            _placed(
                _site(send, 1, _CLIENT_OF, arguments=[CallArgument(kind="parameter", value=0)]),
                None,
                True,
                None,
                True,
            ),
        ),
        _declared(_USES, "y", "()V"),
        _placed(_site(y, 0, _CREATE, result=1), None, True, 2, True),
        _placed(_set("y", 1, _SET_HOST, _string("h")[0], result=2), 0, False, 2, True),
        _placed(
            _site(y, 2, (_SETUP, "send", _TAKES_OPTIONS), arguments=_results(1)),
            0,
            True,
            None,
            True,
        ),
        _declared(_SETUP, "makeZ", _MAKES),
        _placed(_site(make_z, 0, _CREATE, result=1), None, True, None, True),
        _placed(
            _site(make_z, 1, _SET_PORT, kind="virtual", receiver=1, arguments=[one], result=2),
            0,
            False,
            None,
            True,
        ),
        _returns(_SETUP, "makeZ", _MAKES, 0, CallArgument(kind="unresolved", source=1)),
        _declared(_USES, "viaMake", "()V"),
        _placed(_site(via_make, 0, (_SETUP, "makeZ", _MAKES), result=1), None, True, 2, True),
        _placed(_set("viaMake", 1, _SET_HOST, _string("h")[0], result=2), 0, False, 2, True),
        _placed(_site(via_make, 2, _CLIENT_OF, arguments=_results(1)), 0, True, None, True),
        _declared(_SETUP, "boom", "()V"),
        CallSiteFact(
            document_id="doc_values",
            caller=boom,
            target=CallTarget(owner="java/lang/IllegalStateException#"),
            invoke_kind="throw",
            ordinal=0,
            on_every_exit=False,
            reaches_return=False,
        ),
        _declared(_USES, "boomed", "()V"),
        _placed(_site(boomed, 0, _CREATE, result=1), None, True, 3, True),
        _placed(
            _set("boomed", 1, _SET_PORT, CallArgument(kind="number", value=443), result=2),
            0,
            False,
            2,
            True,
        ),
        _placed(_site(boomed, 2, (_SETUP, "boom", "()V")), 1, False, 3, True),
        _placed(_site(boomed, 3, _CLIENT_OF, arguments=_results(1)), 0, True, None, True),
    ]


def _looped(fact: Fact, dominator: int | None, group: int | None) -> Fact:
    """`fact` in a loop body's position (`for (…) { … }`): not on every exit, no call follows on
    every path, a normal return reachable, in the loop group `group`."""
    assert isinstance(fact, CallSiteFact)
    return fact.model_copy(
        update={
            "dominator": dominator,
            "on_every_exit": False,
            "post_dominator": None,
            "reaches_return": True,
            "loop_group": group,
        }
    )


def _loop_facts() -> list[Fact]:
    """M1 (ruled by the user 2026-11-03, option A: `loop_group`). Each `Uses#<name>()`:

    - `looped`: `o = create(); for (…) { Client.of(o); o.setPort(443); }`;
    - `plain`: `o = create(); Client.of(o); o.setPort(443);` — no loop;
    - `apart`: `o = create(); for (…) { Client.of(o); } for (…) { o.setPort(443); }`;
    - `nested`: `o = create(); for (…) { for (…) { Client.of(o); } o.setPort(443); }`;
    - `fresh`: `for (…) { o = create(); Client.of(o); o.setPort(443); }` — a new object each
      time round, so the setter's object is never used again;
    - `sendLooped`: `o = create(); for (…) { sendIt(o); o.setPort(443); }`, where
      `sendIt(o) { Client.of(o); }` — the use in a callee called from the loop."""
    port = CallArgument(kind="number", value=443)
    facts: list[Fact] = []
    for name, groups in (
        ("looped", (None, 1, 1)),
        ("apart", (None, 1, 2)),
        ("nested", (None, 1, 1)),
        ("fresh", (0, 0, 0)),
    ):
        caller = _symbol(_USES, name, "()V")
        create, use, setter = groups
        facts += [
            _declared(_USES, name, "()V"),
            _looped(_site(caller, 0, _CREATE, result=1), None, create)
            if create is not None
            else _placed(_site(caller, 0, _CREATE, result=1), None, True, None, True),
            _looped(_site(caller, 1, _CLIENT_OF, arguments=_results(1)), 0, use),
            _looped(_set(name, 2, _SET_PORT, port, result=2), 1 if name != "apart" else 0, setter),
        ]
    plain = _symbol(_USES, "plain", "()V")
    facts += [
        _declared(_USES, "plain", "()V"),
        _placed(_site(plain, 0, _CREATE, result=1), None, True, 1, True),
        _placed(_site(plain, 1, _CLIENT_OF, arguments=_results(1)), 0, True, 2, True),
        _placed(_set("plain", 2, _SET_PORT, port, result=2), 1, True, None, True),
    ]
    # Review 3 re-review 3, N-1 (`Child.java`, javac 21): `for (…) { r = o.setPort(80);
    # Client.of(o); r.<setter>(…); }` — the second call is made on the first's result, which it
    # post-dominates, but it runs AFTER the use, reaching it only on a later pass.
    for name, (target, argument) in (
        ("loopChildSame", (_SET_PORT, port)),
        ("loopChild", (_SET_HOST, _string("h")[0])),
    ):
        caller = _symbol(_USES, name, "()V")
        in_loop = lambda fact, dominator, post: fact.model_copy(
            update={
                "dominator": dominator,
                "on_every_exit": False,
                "post_dominator": post,
                "reaches_return": True,
                "loop_group": 1,
            }
        )
        facts += [
            _declared(_USES, name, "()V"),
            _placed(_site(caller, 0, _CREATE, result=1), None, True, None, True),
            in_loop(
                _set(name, 1, _SET_PORT, CallArgument(kind="number", value=80), result=2), 0, 2
            ),
            in_loop(_site(caller, 2, _CLIENT_OF, arguments=_results(1)), 1, 3),
            in_loop(_set(name, 3, target, argument, receiver=2, result=3), 2, None),
        ]
    send_it = _symbol(_SETUP, "sendIt", _TAKES_OPTIONS)
    send_looped = _symbol(_USES, "sendLooped", "()V")
    facts += [
        *_setup(
            "sendIt",
            _placed(
                _site(send_it, 0, _CLIENT_OF, arguments=[CallArgument(kind="parameter", value=0)]),
                None,
                True,
                None,
                True,
            ),
        ),
        _declared(_USES, "sendLooped", "()V"),
        _placed(_site(send_looped, 0, _CREATE, result=1), None, True, None, True),
        _looped(
            _site(send_looped, 1, (_SETUP, "sendIt", _TAKES_OPTIONS), arguments=_results(1)), 0, 1
        ),
        _looped(_set("sendLooped", 2, _SET_PORT, port, result=2), 1, 1),
    ]
    return facts


def _rerun_facts() -> list[Fact]:
    """Review 3's re-review shapes, at the positions javac 21 gives them (`Loops.java`):

    - `resetExitMid`: `o = create(); while (true) { o.setPort(80); Client.of(o); if
      (Client.flag()) return; o.setPort(443); }` — the use always sees 80;
    - `nestedProducer`: `for (…) { o = create(); for (…) { Client.of(o); o.setPort(443); } }` —
      the producer and the use share one loop group with the inner setter."""
    reset = _symbol(_USES, "resetExitMid", "()V")
    nested = _symbol(_USES, "nestedProducer", "()V")
    port = {value: CallArgument(kind="number", value=value) for value in (80, 443)}

    def at(fact: Fact, dominator, every, post, group) -> Fact:
        assert isinstance(fact, CallSiteFact)
        return fact.model_copy(
            update={
                "dominator": dominator,
                "on_every_exit": every,
                "post_dominator": post,
                "reaches_return": True,
                "loop_group": group,
            }
        )

    return [
        _declared(_USES, "resetExitMid", "()V"),
        at(_site(reset, 0, _CREATE, result=1), None, True, 1, None),
        at(_set("resetExitMid", 1, _SET_PORT, port[80], result=2), 0, True, 2, 1),
        at(_site(reset, 2, _CLIENT_OF, arguments=_results(1)), 1, True, 3, 1),
        at(_site(reset, 3, (_PKG + "Client#", "flag", "()Z")), 2, True, None, 1),
        at(_set("resetExitMid", 4, _SET_PORT, port[443], result=4), 3, False, 1, 1),
        _declared(_USES, "nestedProducer", "()V"),
        at(_site(nested, 0, _CREATE, result=1), None, False, None, 0),
        at(_site(nested, 1, _CLIENT_OF, arguments=_results(1)), 0, False, 2, 0),
        at(_set("nestedProducer", 2, _SET_PORT, port[443], result=2), 1, False, None, 0),
    ]


def _guarded(method: str, ordinals: range, held: dict[str, Any], last: int) -> list[Fact]:
    """`if (fK) o.setPort(K);` at each of `ordinals` in `method`, on the value `held` names."""
    return [
        _placed(
            _site(
                method,
                at,
                _SET_PORT,
                kind="virtual",
                arguments=[CallArgument(kind="number", value=at)],
                result=100 + at,
                **held,
            ),
            None if at == ordinals.start else ordinals.start - 1,
            False,
            last,
            True,
        )
        for at in ordinals
    ]


def _cross_facts(name: str, counts: tuple[int, ...]) -> list[Fact]:
    """Review 3's re-review m-B: a chain of frames, each with `counts[k]` guarded setters on one
    object before handing it on — the first frame `Uses.<name>` builds it, the last calls
    `Client.of(o)`. `Uses.cross(){ o = create(); <setters>; hop1(o); }`,
    `hop1(o){ <setters>; hop2(o); }`, …, `hopN(o){ <setters>; Client.of(o); }`."""
    caller = _symbol(_USES, name, "()V")
    first = counts[0]
    facts: list[Fact] = [
        _declared(_USES, name, "()V"),
        _placed(_site(caller, 0, _CREATE, result=1), None, True, first + 1, True),
        *_guarded(caller, range(1, first + 1), {"receiver": 1}, first + 1),
        _placed(
            _site(
                caller, first + 1, (_SETUP, f"{name}Hop1", _TAKES_OPTIONS), arguments=_results(1)
            ),
            0,
            True,
            None,
            True,
        ),
    ]
    for hop, count in enumerate(counts[1:], start=1):
        body = _symbol(_SETUP, f"{name}Hop{hop}", _TAKES_OPTIONS)
        then = (
            (_SETUP, f"{name}Hop{hop + 1}", _TAKES_OPTIONS) if hop + 1 < len(counts) else _CLIENT_OF
        )
        facts += _setup(
            f"{name}Hop{hop}",
            *_guarded(body, range(count), {"receiver_parameter": 0}, count),
            _placed(
                _site(body, count, then, arguments=[CallArgument(kind="parameter", value=0)]),
                None,
                True,
                None,
                True,
            ),
        )
    return facts


def _many_facts(count: int) -> list[Fact]:
    """`many<count>() { o = create(); if (f0) o.setPort(0); … if (fN) o.setPort(N); Client.of(o);
    }` — review 3's M2 input: `count` guarded setters on one object, as config mapping code
    writes them."""
    name = f"many{count}"
    caller = _symbol(_USES, name, "()V")
    last = count + 1
    return [
        _declared(_USES, name, "()V"),
        _placed(_site(caller, 0, _CREATE, result=1), None, True, last, True),
        *[
            _placed(
                _set(name, at, _SET_PORT, CallArgument(kind="number", value=at), result=100 + at),
                0,
                False,
                last,
                True,
            )
            for at in range(1, last)
        ],
        _placed(_site(caller, last, _CLIENT_OF, arguments=_results(1)), 0, True, None, True),
    ]


def _branch_facts() -> list[Fact]:
    names = ("tls", "early", "either", "fluent", "made", "madeLogged", "madeOther", "madeThrows")
    caller = {name: _symbol(_USES, name, "()V") for name in names}
    tune = _symbol(_SETUP, "maybeTune", _TAKES_OPTIONS)
    tune_logged = _symbol(_SETUP, "maybeTuneLogged", _TAKES_OPTIONS)
    make = {
        name: _symbol(_SETUP, name, _MAKES)
        for name in ("make", "makeLogged", "makeOther", "makeThrows")
    }
    port = {value: CallArgument(kind="number", value=value) for value in (1, 2, 443)}

    def on_made(name: str, ordinal: int) -> Fact:
        return _site(
            make[name], ordinal, _SET_PORT, kind="virtual", receiver=1, arguments=[port[1]]
        )

    return [
        _type(_SETUP),
        _type(_USES),
        # `o = create(); if (tls) o.setPort(443); Client.of(o);` — review 2's M4. The use
        # follows the call on every path to the return.
        _declared(_USES, "tls", "()V"),
        _placed(_site(caller["tls"], 0, _CREATE, result=1), None, True, 2),
        _placed(_set("tls", 1, _SET_PORT, port[443], result=2), 0, False, 2),
        _placed(_site(caller["tls"], 2, _CLIENT_OF, arguments=_results(1)), 0, True),
        # `if (tls) { o.setPort(443); return; } Client.of(o);` — the branch leaves early, so
        # nothing follows the call: no run uses `o` with port 443.
        _declared(_USES, "early", "()V"),
        _placed(_site(caller["early"], 0, _CREATE, result=1), None, True),
        _placed(_set("early", 1, _SET_PORT, port[443], result=2), 0, False),
        _placed(_site(caller["early"], 2, _CLIENT_OF, arguments=_results(1)), 0, False),
        # `if (x) o.setPort(1); else o.setPort(2);` — two split calls setting one part.
        _declared(_USES, "either", "()V"),
        _placed(_site(caller["either"], 0, _CREATE, result=1), None, True, 3),
        _placed(_set("either", 1, _SET_PORT, port[1], result=2), 0, False, 3),
        _placed(_set("either", 2, _SET_PORT, port[2], result=3), 0, False, 3),
        _placed(_site(caller["either"], 3, _CLIENT_OF, arguments=_results(1)), 0, True),
        # `if (x) o.setHost("a").setPort(1);` — the second call is made on the first's result,
        # so it runs only where the first did.
        _declared(_USES, "fluent", "()V"),
        _placed(_site(caller["fluent"], 0, _CREATE, result=1), None, True, 3),
        _placed(_set("fluent", 1, _SET_HOST, _string("a")[0], result=2), 0, False, 2),
        _placed(_set("fluent", 2, _SET_PORT, port[1], receiver=2, result=3), 1, False, 3),
        _placed(_site(caller["fluent"], 3, _CLIENT_OF, arguments=_results(1)), 0, True),
        # `maybeTune(o) { if (tls) o.setPort(443); }`, handed the value on a straight line:
        # no call follows the setter, so the facts do not say a normal return does.
        *_setup(
            "maybeTune",
            _placed(
                _on_parameter(tune, 0, _SET_PORT, arguments=[port[443]], result=1),
                None,
                False,
                returns=True,
            ),
        ),
        *_uses("tuned", _handed("tuned", 1, (_SETUP, "maybeTune", _TAKES_OPTIONS)), last=2),
        # `maybeTuneLogged(o) { if (tls) o.setPort(443); Log.done(); }`: `done` follows it on
        # every path to the return.
        *_setup(
            "maybeTuneLogged",
            _placed(
                _on_parameter(tune_logged, 0, _SET_PORT, arguments=[port[443]], result=1),
                None,
                False,
                1,
            ),
            _placed(_site(tune_logged, 1, _DONE), None, True),
        ),
        # `maybeTuneThrows(o) { if (tls) { o.setPort(443); throw …; } }`.
        *_setup(
            "maybeTuneThrows",
            _placed(
                _on_parameter(
                    _symbol(_SETUP, "maybeTuneThrows", _TAKES_OPTIONS),
                    0,
                    _SET_PORT,
                    arguments=[port[443]],
                    result=1,
                ),
                None,
                False,
                returns=False,
            ),
        ),
        *_uses(
            "tunedThrows",
            _handed("tunedThrows", 1, (_SETUP, "maybeTuneThrows", _TAKES_OPTIONS)),
            last=2,
        ),
        *_uses(
            "tunedLogged",
            _handed("tunedLogged", 1, (_SETUP, "maybeTuneLogged", _TAKES_OPTIONS)),
            last=2,
        ),
        # `Options make() { o = create(); if (x) o.setPort(1); return o; }` — the user's
        # factory (ruling of 2026-11-03, test (c)).
        _declared(_SETUP, "make", _MAKES),
        _placed(_site(make["make"], 0, _CREATE, result=1), None, True),
        _placed(on_made("make", 1), 0, False, returns=True),
        _returns(_SETUP, "make", _MAKES, 0, CallArgument(kind="unresolved", source=1)),
        # `Options makeThrows() { o = create(); if (x) { o.setPort(1); throw …; } return o; }`:
        # every path from the setter throws, so no run returns `o` with port 1.
        _declared(_SETUP, "makeThrows", _MAKES),
        _placed(_site(make["makeThrows"], 0, _CREATE, result=1), None, True),
        _placed(on_made("makeThrows", 1), 0, False, returns=False),
        _returns(_SETUP, "makeThrows", _MAKES, 0, CallArgument(kind="unresolved", source=1)),
        # The same with `Log.done();` before the return: `done` follows the setter.
        _declared(_SETUP, "makeLogged", _MAKES),
        _placed(_site(make["makeLogged"], 0, _CREATE, result=1), None, True, 2),
        _placed(on_made("makeLogged", 1), 0, False, 2),
        _placed(_site(make["makeLogged"], 2, _DONE), 0, True),
        _returns(_SETUP, "makeLogged", _MAKES, 0, CallArgument(kind="unresolved", source=1)),
        # `…; Log.done(); if (y) return other(); return o;` — not every return hands `o` back.
        _declared(_SETUP, "makeOther", _MAKES),
        _placed(_site(make["makeOther"], 0, _CREATE, result=1), None, True, 2),
        _placed(on_made("makeOther", 1), 0, False, 2),
        _placed(_site(make["makeOther"], 2, _DONE), 0, True),
        _placed(_site(make["makeOther"], 3, _CREATE, result=4), 2, False),
        _returns(_SETUP, "makeOther", _MAKES, 0, CallArgument(kind="unresolved", source=4)),
        _returns(_SETUP, "makeOther", _MAKES, 1, CallArgument(kind="unresolved", source=1)),
        *[
            fact
            for name, maker in (
                ("made", "make"),
                ("madeLogged", "makeLogged"),
                ("madeOther", "makeOther"),
                ("madeThrows", "makeThrows"),
            )
            for fact in (
                _declared(_USES, name, "()V"),
                _site(caller[name], 0, (_SETUP, maker, _MAKES), result=1),
                _site(caller[name], 1, _CLIENT_OF, arguments=_results(1)),
            )
        ],
    ]


@pytest.fixture(scope="module")
def branches(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    tmp_path = tmp_path_factory.mktemp("values_branches")
    facts = tmp_path / "facts"
    write_fact_file(
        facts / "branches.jsonl",
        _document(),
        straight_line(
            [
                *_branch_facts(),
                *_frame_facts(),
                *_loop_facts(),
                *_rerun_facts(),
                *_cross_facts("crossTwo", (8, 8)),
                *_cross_facts("crossThree", (4, 4, 4)),
                *_many_facts(3),
                *_many_facts(9),
            ]
        ),
    )
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


def _chains(producers: tuple[Producer, ...]) -> list[tuple[tuple[int, ...], bool]]:
    """Each producer's chain as the ordinals it ran, and whether it is inexact."""
    return sorted(
        (tuple(at for _, at in producer.chain), producer.inexact) for producer in producers
    )


@pytest.mark.pins("values.a-call-NOT-on-every-path-to-the-use-SPLITS-the-path")
def test_a_call_on_one_branch_splits_the_path_in_two(branches):
    """Review 2's M4: `o = create(); if (tls) o.setPort(443); Client.of(o)`. The call is not on
    the use's `dominator` chain, so a run reaches the use with it and a run reaches it without:
    two paths, one with the port set and one with it unset, both exact — never port 443 alone,
    which is false whenever `tls` is."""
    assert _chains(_use_of(branches, "tls", _OPTIONS_SETTERS)) == [((0,), False), ((0, 1), False)]
    # The value walk, which declares no configuring call: the path with the call ends at
    # `escapes`, the one without reads the factory, as the near-miss with nothing between does.
    assert sorted(map(str, _walked_use(branches, "tls"))) == ["escapes", "external"]


def test_a_call_on_every_path_to_the_use_does_not_split(handoffs):
    """The near-miss: the same calls on a straight line (`ordered`, every call on the use's
    `dominator` chain) are one path, as before rule 9."""
    assert len(_use_of(handoffs, "ordered", _OPTIONS_SETTERS)) == 1


@pytest.mark.pins("values.two-or-more-SPLIT-calls-make-every-path-of-the-window-inexact")
def test_two_split_calls_give_every_combination_each_inexact(branches):
    """`if (x) o.setPort(1); else o.setPort(2);`: the fact does not say which branch each call
    is on, so the split gives every combination — neither, either, both — including two no run
    makes. Rule 9's "not claimed": every path from such a split is `partial`, never
    `resolved`."""
    assert _chains(_use_of(branches, "either", _OPTIONS_SETTERS)) == [
        ((0,), True),
        ((0, 1), True),
        ((0, 1, 2), True),
        ((0, 2), True),
    ]


@pytest.mark.pins("values.a-call-on-a-SKIPPED-calls-result-is-skipped-too")
@pytest.mark.pins("values.a-call-on-a-configuring-calls-result-runs-WHERE-THAT-CALL-DOES")
def test_a_call_on_a_skipped_calls_result_is_skipped_with_it(branches):
    """`if (x) o.setHost("a").setPort(1);`: `setPort` is made on `setHost`'s result, so no path
    runs it without `setHost`; and it is on `setHost`'s `post_dominator` chain, so no path runs
    `setHost` without it either. ONE split, two paths, both exact (review 3 re-review 2, m-1:
    `Flow.paths`, the rule both walks share). Before, a third path ran `setHost` alone, which no
    run makes, and the two splits made every path `partial`."""
    assert _chains(_use_of(branches, "fluent", _OPTIONS_SETTERS)) == [
        ((0,), False),
        ((0, 1, 2), False),
    ]


@pytest.mark.pins("values.a-call-NOT-on-every-path-to-the-use-SPLITS-the-path")
@pytest.mark.pins("values.a-setter-that-REACHES-A-RETURN-reaches-the-returned-use")
def test_a_call_inside_a_callee_not_on_every_exit_splits_the_path(branches):
    """`maybeTune(o) { if (tls) o.setPort(443); }` handed the value: the call is not
    `on_every_exit` in the callee, so the caller's use is reached with it and without it. No
    call follows the setter, but every path from it reaches a normal return (`reaches_return`,
    ruled by the user 2026-11-03), so the port row is `resolved` again. Where `Log.done()`
    follows it on every path to the return, both paths are exact too."""
    tuned = _symbol(_USES, "tuned", "()V")
    tune = _symbol(_SETUP, "maybeTune", _TAKES_OPTIONS)
    assert sorted(
        (producer.chain, producer.inexact)
        for producer in _use_of(branches, "tuned", _OPTIONS_SETTERS)
    ) == [(((tuned, 0),), False), (((tuned, 0), (tune, 0)), False)]
    assert [
        inexact for _, inexact in _chains(_use_of(branches, "tunedLogged", _OPTIONS_SETTERS))
    ] == [
        False,
        False,
    ]


@pytest.mark.pins("values.the-path-WITH-a-split-call-needs-the-use-on-its-POST-DOMINATOR-chain")
def test_a_call_on_a_branch_that_returns_early_never_reaches_the_use(branches):
    """The user's ruling of 2026-11-03 ("A: add post_dominator"), case (b):
    `if (tls) { o.setPort(443); return; } Client.of(o);`. The setter is not on the use's
    `dominator` chain, so it splits as (a) does — but the use is not on the setter's
    `post_dominator` chain: no run uses `o` with port 443. That path is `partial`; the path
    without it is exact."""
    assert _chains(_use_of(branches, "early", _OPTIONS_SETTERS)) == [((0,), False), ((0, 1), True)]


def test_a_split_before_a_returned_value_is_exact_where_the_facts_prove_it(branches):
    """A RETURN of the value is its use (ruling of 2026-11-03). `make() { o = create(); if (x)
    o.setPort(1); Log.done(); return o; }`: `done` follows the setter on every path to a normal
    return and the only return hands `o` back, so both paths are exact."""
    assert _chains(_use_of(branches, "madeLogged", _OPTIONS_SETTERS)) == [
        ((0,), False),
        ((0, 1), False),
    ]


@pytest.mark.pins("values.a-split-before-a-RETURN-needs-EVERY-return-to-hand-back-the-value")
def test_a_split_before_one_of_several_returns_is_partial(branches):
    """`…; Log.done(); if (y) return other(); return o;`: which return a run takes is not in the
    facts, so neither side of the split is proven to reach the return that hands `o` back. The
    other return's value (`other()`, at 3) is its own exact row."""
    assert _chains(_use_of(branches, "madeOther", _OPTIONS_SETTERS)) == [
        ((0,), True),
        ((0, 1), True),
        ((3,), False),
    ]


@pytest.mark.pins("values.a-setter-that-REACHES-A-RETURN-reaches-the-returned-use")
def test_a_factory_setting_a_part_on_one_branch_gives_two_resolved_rows(branches):
    """The user's ruling of 2026-11-03, case (c): `Options make(tls) { o = new; if (tls)
    o.setSsl(true); return o; }` gives both rows resolved. No call follows the setter, but
    every path from it reaches a normal return (`reaches_return`, ruled that day, option A),
    and the only return hands `o` back."""
    assert _chains(_use_of(branches, "made", _OPTIONS_SETTERS)) == [
        ((0,), False),
        ((0, 1), False),
    ]


@pytest.mark.pins("values.reaches_return-FALSE-is-not-a-return")
@pytest.mark.pins("values.a-split-before-a-RETURN-needs-a-normal-return-after-the-call")
@pytest.mark.pins("values.a-split-in-an-ENTERED-body-needs-a-normal-return-after-the-call")
def test_a_setter_followed_only_by_a_throw_stays_partial(branches):
    """`makeThrows() { o = create(); if (x) { o.setPort(1); throw …; } return o; }`: every path
    from the setter throws (`reaches_return` false), so no run returns `o` with port 1. That
    row stays `partial`; the row without it is exact. The same in a helper the value is handed
    to, `maybeTuneThrows(o) { if (tls) { o.setPort(443); throw …; } }`: no run returns to the
    caller with port 443."""
    assert _chains(_use_of(branches, "madeThrows", _OPTIONS_SETTERS)) == [
        ((0,), False),
        ((0, 1), True),
    ]
    assert [
        inexact for _, inexact in _chains(_use_of(branches, "tunedThrows", _OPTIONS_SETTERS))
    ] == [
        False,
        True,
    ]


@pytest.mark.pins("values.several-splits-are-counted-over-the-whole-PATH")
def test_two_branched_calls_in_two_frames_make_every_row_partial(branches):
    """Review 3's C1, ruled by the user 2026-11-03 ("A: every row partial", per PATH from the
    producer to the use): `y() { o = create(); if (z) o.setHost("h"); send(o); }` and
    `send(o) { if (z) o.setPort(1); Client.of(o); }`. Each frame's window holds one split, but
    the path holds two, so "port without host" and "host without port" — runs nobody makes
    where `z` is shared — are never `resolved`: all four rows are `partial`."""
    send = _symbol(_SETUP, "send", _TAKES_OPTIONS)
    found = producers_of(
        value_index(branches),
        _at(branches, send, 1),
        0,
        replace(CHAIN, declared={(_CREATE[0], _CREATE[1])}, configuring=_OPTIONS_SETTERS),
    )
    assert len(found) == 4
    assert all(producer.inexact for producer in found), found


@pytest.mark.pins("values.several-splits-are-counted-over-the-whole-PATH")
def test_a_factorys_split_and_its_callers_split_make_every_row_partial(branches):
    """Review 3's C1, the factory and its caller: `makeZ() { …; if (z) o.setPort(1); return o; }`
    and `viaMake() { o = makeZ(); if (z) o.setHost("h"); Client.of(o); }` — two splits on the
    path, so all four rows are `partial`."""
    assert [inexact for _, inexact in _chains(_use_of(branches, "viaMake", _OPTIONS_SETTERS))] == [
        True,
        True,
        True,
        True,
    ]


@pytest.mark.pins("values.a-call-that-NEVER-RETURNS-blocks-the-path-to-the-use")
def test_a_setter_followed_by_a_call_that_never_returns_never_reaches_the_use(branches):
    """Review 3's m2: `if (tls) { o.setPort(443); Setup.boom(); } Client.of(o);`, where
    `boom`'s body throws and has no normal return. The method's own facts read `boom()` as a
    call that returns, so the use post-dominates the setter there — but no run gets past
    `boom`. The 443 row is `partial`; the row without it is exact."""
    assert _chains(_use_of(branches, "boomed", _OPTIONS_SETTERS)) == [((0,), False), ((0, 1), True)]


def test_a_few_branched_setters_are_each_their_own_partial_row(branches):
    """The near-miss for the cap: three guarded setters on one object give 2^3 paths, each its
    own row, all `partial` (two or more splits)."""
    found = _use_of(branches, "many3", _OPTIONS_SETTERS)
    assert len(found) == 8
    assert all(producer.inexact for producer in found)


@pytest.mark.pins("values.a-window-past-the-PATH-CAP-is-one-non-enumerable-row")
def test_a_window_stops_enumerating_at_the_cap(branches):
    """The cap inside ONE window is what bounds the cost (review 3, M2): the whole-path cap in
    `_windowed` gives the same row, but only after the window has built every path — 2^N of
    them. So the window itself, nine guarded setters on one object, is one path ending
    `non_enumerable`, never 512 built first."""
    walk = core.Walk(value_index(branches), Reader(configuring=_OPTIONS_SETTERS), deps=[])
    assert walk.windows.window(_symbol(_USES, "many9", "()V"), ("value", 1), 0, 10) == (
        ((), "non_enumerable"),
    )


def test_a_window_with_too_many_paths_is_one_row_with_a_stated_reason(branches):
    """Review 3's M2: nine guarded setters give 512 paths, every one `partial` by the ruling,
    and the count doubles with each setter (twenty took 30.9 s and 2.15 GB). Past the cap the
    window is ONE row whose parts are unknown, with the reason stated — never a silent drop."""
    assert _use_of(branches, "many9", _OPTIONS_SETTERS) == (Producer(reason="non_enumerable"),)


def _loop_chains(workspace: DuckDbWorkspace, name: str, use: int = 1, method: str | None = None):
    """The chain reader's paths at `Client.of` in `Uses.<name>` (or `method`, at `use`)."""
    at = _at(workspace, method or _symbol(_USES, name, "()V"), use)
    return _chains(
        producers_of(
            value_index(workspace),
            at,
            0,
            replace(CHAIN, declared={(_CREATE[0], _CREATE[1])}, configuring=_OPTIONS_SETTERS),
        )
    )


@pytest.mark.pins("values.a-later-call-in-the-uses-LOOP-GROUP-is-in-its-window")
def test_a_setter_after_the_use_in_a_loop_is_a_row_of_its_own(branches):
    """Review 3's M1, ruled by the user 2026-11-03 (option A, `loop_group`):
    `for (…) { Client.of(o); o.setPort(443); }`. The setter comes after the use in the body, but
    shares its loop group, so it can run before a later run of the use: it splits the path.
    Two rows, never one: port unset — the first time round, which the facts prove a run makes —
    `resolved`; port 443 `partial`, since nothing proves the loop goes round twice (the use is
    not on the setter's `post_dominator` chain: the loop may exit)."""
    assert _loop_chains(branches, "looped") == [((0,), False), ((0, 2), True)]


@pytest.mark.pins("values.a-child-is-absorbed-only-BEFORE-THE-USE")
def test_a_child_after_the_use_in_its_loop_keeps_its_own_split(branches):
    """Review 3 re-review 3, N-1: `for (…) { r = o.setPort(80); Client.of(o); r.setPort(443);
    }`. The child post-dominates its parent but runs after the use: it reaches the use only on a
    later pass, so it is not absorbed into the parent (the m-1 rule holds only before the use)
    and keeps its own split, never proven (C-A). Port 80 exact; 443 `partial`. Before, one
    exact chain ending at 443, which no use sees."""
    assert _loop_chains(branches, "loopChildSame", use=2) == [((0, 1), False), ((0, 1, 3), True)]
    # The child setting another part: the row without the host is kept, exact.
    assert _loop_chains(branches, "loopChild", use=2) == [((0, 1), False), ((0, 1, 3), True)]


def test_a_setter_after_the_use_with_no_loop_is_not_in_its_window(branches):
    """The near-miss: `Client.of(o); o.setPort(443);` with no loop — the setter never runs
    before the use, so one row, as before."""
    assert _loop_chains(branches, "plain") == [((0,), False)]


@pytest.mark.pins("values.a-later-call-in-ANOTHER-loop-is-not-in-the-window")
def test_a_setter_in_another_loop_after_the_use_is_not_in_its_window(branches):
    """`for (…) { Client.of(o); } for (…) { o.setPort(443); }`: two groups, so the setter cannot
    run before the use: one row."""
    assert _loop_chains(branches, "apart") == [((0,), False)]


def test_a_setter_in_an_outer_loop_reaches_a_use_in_the_inner_one(branches):
    """`for (…) { for (…) { Client.of(o); } o.setPort(443); }`: the inner loop lies in the outer
    loop's group, so the setter can run before a later run of the use: two rows."""
    assert _loop_chains(branches, "nested") == [((0,), False), ((0, 2), True)]


@pytest.mark.pins(
    "values.a-LOOP-LATER-call-is-in-the-window-even-where-the-value-is-made-in-the-loop"
)
def test_a_setter_on_an_object_built_each_time_round_stays_partial(branches):
    """`for (…) { o = create(); Client.of(o); o.setPort(443); }`: the object is built again
    before every use, so no run uses 443 — but the five facts cannot tell this from nested
    loops whose producer is in the outer one (review 3 re-review, M-A: the same facts, one loop
    group). So the 443 row is kept, `partial`, never `resolved`; the unset row is exact."""
    assert _loop_chains(branches, "fresh") == [((0,), False), ((0, 2), True)]


@pytest.mark.pins("values.a-later-call-in-the-uses-LOOP-GROUP-is-in-its-window")
def test_a_setter_after_a_loops_call_to_the_use_is_a_row_of_its_own(branches):
    """`for (…) { sendIt(o); o.setPort(443); }`, where `sendIt(o) { Client.of(o); }`: the call
    that leads on to the use shares the setter's loop group, so the same holds: two rows."""
    assert _loop_chains(branches, "", use=0, method=_symbol(_SETUP, "sendIt", _TAKES_OPTIONS)) == [
        ((0,), False),
        ((0, 2), True),
    ]


@pytest.mark.pins("values.paths-that-gather-the-same-calls-are-ONE")
def test_paths_that_end_alike_are_one_however_the_choices_went(branches):
    """The merge the M2 bound rests on: with nine guarded setters and no configuring call
    declared, each setter is a call nothing says the effect of, so every path that ran one ends
    `escapes`. Recorded choice by choice they are nine paths ending alike; merged, two
    bindings — `escapes`, and the value with nothing done to it."""
    caller = _symbol(_USES, "many9", "()V")
    assert len(_bindings(branches, caller, 10)) == 2


@pytest.mark.pins("values.a-path-with-a-LOOP-LATER-call-is-never-resolved")
def test_a_loop_later_call_is_never_proven_whatever_post_dominates_it(branches):
    """Review 3 re-review, C-A: `while (true) { o.setPort(80); Client.of(o); if (flag())
    return; o.setPort(443); }`. The use post-dominates the later setter (the loop's exit is
    between them), but the ordinal order the window gathers in is not the run order across the
    back edge: every use sees 80, set after 443. So a path holding a loop-later call is never
    `resolved` — the 443 row `partial`; the 80 row exact."""
    assert _loop_chains(branches, "resetExitMid", use=2) == [((0, 1), False), ((0, 1, 4), True)]


@pytest.mark.pins(
    "values.a-LOOP-LATER-call-is-in-the-window-even-where-the-value-is-made-in-the-loop"
)
def test_a_producer_in_an_outer_loop_does_not_drop_the_inner_setter(branches):
    """Review 3 re-review, M-A: `for (…) { o = create(); for (…) { Client.of(o);
    o.setPort(443); } }` — the producer and the use share one loop group, the nested loops
    being one component, yet the inner setter reaches the next use on the SAME object. The 443
    row is kept, `partial`; nothing is dropped."""
    assert _loop_chains(branches, "nestedProducer") == [((0,), False), ((0, 2), True)]


@pytest.mark.pins("values.the-PATH-CAP-counts-the-whole-path-across-frames")
def test_paths_past_the_cap_across_two_frames_are_one_row(branches):
    """Review 3 re-review, m-B: eight guarded setters in the caller and eight in the method it
    hands the value to — 256 paths in each window, 65,536 on the whole path. The cap counts the
    whole path: one row, `non_enumerable`, stated."""
    found = producers_of(
        value_index(branches),
        _at(branches, _symbol(_SETUP, "crossTwoHop1", _TAKES_OPTIONS), 8),
        0,
        replace(CHAIN, declared={(_CREATE[0], _CREATE[1])}, configuring=_OPTIONS_SETTERS),
    )
    assert found == (Producer(reason="non_enumerable"),)


@pytest.mark.pins("values.the-PATH-CAP-counts-the-whole-path-across-frames")
def test_paths_past_the_cap_across_three_frames_are_one_row(branches):
    """Three frames of four guarded setters each: 16 paths a window, 4,096 on the whole path."""
    found = producers_of(
        value_index(branches),
        _at(branches, _symbol(_SETUP, "crossThreeHop2", _TAKES_OPTIONS), 4),
        0,
        replace(CHAIN, declared={(_CREATE[0], _CREATE[1])}, configuring=_OPTIONS_SETTERS),
    )
    assert found == (Producer(reason="non_enumerable"),)


@pytest.mark.pins("values.a-split-setting-NO-PUBLISHED-part-does-not-count")
@pytest.mark.pins("values.a-window-counts-only-PUBLISHED-splits-as-several")
def test_a_split_setting_no_published_part_does_not_count(branches):
    """The user's ruling of 2026-11-03, option A: a reader that says only the first `setPort`
    sets a part its row shows (`counting`) counts ONE split in `if (x) o.setPort(1); else
    o.setPort(2);` — so the one-split rules apply and every path is exact. A reader that states
    no parts (`counting` None) counts both: every path `partial`."""
    either = _symbol(_USES, "either", "()V")
    site = _at(branches, either, 3)
    declared = {(_CREATE[0], _CREATE[1])}
    stated = producers_of(
        value_index(branches),
        site,
        0,
        replace(
            CHAIN,
            declared=declared,
            configuring=_OPTIONS_SETTERS,
            counting=lambda method, ordinal: ordinal == 1,
        ),
    )
    unstated = producers_of(
        value_index(branches),
        site,
        0,
        replace(CHAIN, declared=declared, configuring=_OPTIONS_SETTERS),
    )
    assert {producer.inexact for producer in stated} == {False}
    assert {producer.inexact for producer in unstated} == {True}


def _null_check_source(tmp_path: Path, entry: str) -> YamlCatalogSource:
    models = tmp_path / "value-models"
    models.mkdir(parents=True)
    (models / "checks.yml").write_text(f"id: checks\nnot_hand_offs:\n{entry}", encoding="utf-8")
    return YamlCatalogSource(tmp_path)


def test_a_not_hand_offs_entry_may_name_the_methods_it_covers():
    """The user's ruling of 2026-11-03 (OI-262, option B): an entry's optional `methods` limits
    it to those methods of its owner — `java.util.Objects`' six null checks, never its `hash`,
    `equals` or `toString`, which call the value's own methods. Absent, the whole owner, as the
    Kotlin `Intrinsics` entry is."""
    declared = YamlCatalogSource(catalogs_dir()).not_hand_offs()
    assert "kotlin/jvm/internal/Intrinsics#" in declared
    assert {d for d in declared if d.startswith("java/util/Objects#")} == {
        "java/util/Objects#requireNonNull",
        "java/util/Objects#requireNonNullElse",
        "java/util/Objects#isNull",
        "java/util/Objects#nonNull",
    }


@pytest.mark.parametrize(
    "methods", ["requireNonNull", "[]", "[requireNonNull(Object)]", "['']", "[1]"]
)
def test_a_not_hand_offs_methods_list_that_is_not_a_list_of_method_names_is_refused(
    tmp_path: Path, methods: str
):
    """`methods` is a non-empty list of method names, each a Java identifier: a bare string, an
    empty list, a name with a descriptor or a non-name is refused at load, naming the file —
    never read as "the whole owner"."""
    source = _null_check_source(
        tmp_path, f"  - {{owner: java.util.Objects, methods: {methods}, by: spec}}\n"
    )
    with pytest.raises(CatalogError, match="methods"):
        source.not_hand_offs()


# Spec 2026-11-05 §2: a producing call that names a value and a class beside it
# (`create(Command.class, "stock")`), the class read from the same call on the same path.
_KEYS = _PKG + "Keys#"
_KEY = "a/Key#"
_KEY_JVM = "La/Key;"
_KEY_CREATE = (_KEY, "create", f"(Ljava/lang/Class;Ljava/lang/String;){_KEY_JVM}")
_KEY_OF = (_KEYS, "key", f"(Ljava/lang/Class;Ljava/lang/String;){_KEY_JVM}")
_REGISTER_KEY = ("a/Registry#", "register", f"({_KEY_JVM})V")
_KEY_IDENTITY = {"owner": _KEY, "method": "create", "arg": 1, "class_arg": 0}


def _key_facts() -> list[Fact]:
    """`static Key key(Class c, String n) { return Key.create(c, n); }`, and `start()`, which
    registers `key(A.class, "a")`, then `key(B.class, "b")`, then `Key.create(C.class, "c")`
    made in place."""
    helper = _symbol(*_KEY_OF)
    start = _symbol(_KEYS, "start", "()V")
    return [
        _type(_KEYS),
        _declared(*_KEY_OF),
        _site(
            helper,
            0,
            _KEY_CREATE,
            arguments=[
                CallArgument(kind="parameter", value=0),
                CallArgument(kind="parameter", value=1),
            ],
            result=1,
        ),
        _returns(*_KEY_OF, 0, CallArgument(kind="unresolved", source=1)),
        _declared(_KEYS, "start", "()V"),
        _void(_KEYS, "start", "()V"),
        _site(
            start,
            0,
            _KEY_OF,
            arguments=[CallArgument(kind="class", symbol="A#"), *_string("a")],
            result=1,
        ),
        _site(start, 1, _REGISTER_KEY, arguments=_results(1)),
        _site(
            start,
            2,
            _KEY_OF,
            arguments=[CallArgument(kind="class", symbol="B#"), *_string("b")],
            result=2,
        ),
        _site(start, 3, _REGISTER_KEY, arguments=_results(2)),
        _site(
            start,
            4,
            _KEY_CREATE,
            arguments=[CallArgument(kind="class", symbol="C#"), *_string("c")],
            result=3,
        ),
        _site(start, 5, _REGISTER_KEY, arguments=_results(3)),
    ]


@pytest.mark.pins("values.a-CLASS-is-read-from-the-identifying-call-on-its-path")
def test_channel_via_reads_the_class_in_the_same_walk(tmp_path: Path):
    """An identity entry naming `class_arg` answers its value with the class literal the
    SAME producing call names there, on the same path (`Answer.carried_class`): a helper
    building two keys from its callers' arguments gives each register the class its own
    caller passed, never the other's, and a key made in place carries its own class. One
    walk; the class and the value are never paired afterwards. Without `class_arg` no class
    is carried (the negative half)."""
    facts = tmp_path / "facts"
    write_fact_file(facts / "keys.jsonl", _document(), straight_line(_key_facts()))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    try:
        workspace.load_facts(facts)
        record_return_flows(workspace)
        record_call_edges(workspace)
        start = _symbol(_KEYS, "start", "()V")
        read = {
            ordinal: [
                (binding.slots[0].value, binding.slots[0].carried_class)
                for binding in _identified(workspace, start, ordinal, [_KEY_IDENTITY])
            ]
            for ordinal in (1, 3, 5)
        }
        plain = [
            binding.slots[0].carried_class
            for binding in _identified(
                workspace, start, 1, [{"owner": _KEY, "method": "create", "arg": 1}]
            )
        ]
    finally:
        workspace.close()
    assert read == {1: [("a", "A#")], 3: [("b", "B#")], 5: [("c", "C#")]}
    assert plain == [None]


# -- held lists that are not exactly known (plan 2026-11-23 Task 3) ----------------------
#
# Python-spelled facts (`lookup: c3`), because a held list's changes are read where calls
# name a list's methods: each list below is a module-level name `held#<name>.` written as
# `["a", "b"]` in the module body, read whole as an argument by `held#read_<name>`, and
# called on (or handed on) by the module body as the case names.
_PY = "sextant-python shop . . "
_PY_DIS = "(" + disambiguator_of(PY_SIGNATURE) + ")."
_HELD_PY = "held#"
_PY_BODY = _PY + _HELD_PY + "<clinit>" + _PY_DIS
_PY_SINK = ("lib#", "use", "(*)")
# A call on the list the language makes to READ it (`for v in x`, `x[0]`, `v in x`, `len(x)`).
_READS = ("__iter__", "__getitem__", "__contains__", "__len__")
# A call on the list that may change it and that the facts do not state as a write.
_CHANGES = (
    "remove",
    "pop",
    "clear",
    "insert",
    "sort",
    "reverse",
    "__setitem__",
    "__delitem__",
)
_MANY_MEMBERS = 300
_FEW_WRITES = 200


def _py_site(
    caller: str,
    ordinal: int,
    target: tuple[str, str, str],
    arguments: list[CallArgument],
    receiver_field: str | None = None,
) -> Fact:
    owner, name, descriptor = target
    return CallSiteFact(
        document_id="doc_held",
        caller=caller,
        target=CallTarget(owner=owner, name=name, descriptor=descriptor),
        invoke_kind="virtual" if receiver_field is not None else "static",
        ordinal=ordinal,
        receiver_field=receiver_field,
        arguments=arguments,
    )


def _py_held_facts() -> list[Fact]:
    lists = {
        "plain": [],
        **{f"read_by_{name}": [(name, [])] for name in _READS},
        **{f"changed_by_{name}": [(name, [])] for name in _CHANGES},
        "handed": [("keep", "whole")],
        "base": [],
    }
    facts: list[Fact] = [
        SymbolFact(
            document_id="doc_held", symbol=_PY + _HELD_PY, construct_kind=ConstructKind.CLASS
        )
    ]
    ordinal = 0
    for name, calls in lists.items():
        field = _HELD_PY + name + "."
        facts.append(
            FieldWriteFact(
                document_id="doc_held",
                field=field,
                value=CallArgument(
                    kind="array",
                    elements=[
                        CallArgument(kind="string", value="a"),
                        CallArgument(kind="string", value="b"),
                    ],
                ),
                written_by=_PY_BODY,
            )
        )
        for called, how in calls:
            if how == "whole":
                facts.append(
                    _py_site(
                        _PY_BODY,
                        ordinal,
                        ("lib#", called, "(*)"),
                        [CallArgument(kind="field", symbol=field)],
                    )
                )
            else:
                facts.append(
                    _py_site(_PY_BODY, ordinal, ("builtins/list#", called, "(*)"), [], field)
                )
            ordinal += 1
    # A second name for `base`'s list, changed through that second name.
    facts.append(
        FieldWriteFact(
            document_id="doc_held",
            field=_HELD_PY + "renamed.",
            value=CallArgument(kind="field", symbol=_HELD_PY + "base."),
            written_by=_PY_BODY,
        )
    )
    facts.append(
        _py_site(_PY_BODY, ordinal, ("builtins/list#", "remove", "(*)"), [], _HELD_PY + "renamed.")
    )
    # More members than `PATH_CAP` in one written list, and as many alternative writes of
    # one name, each a string.
    facts.append(
        FieldWriteFact(
            document_id="doc_held",
            field=_HELD_PY + "long.",
            value=CallArgument(
                kind="array",
                elements=[CallArgument(kind="string", value=f"m{n}") for n in range(_MANY_MEMBERS)],
            ),
            written_by=_PY_BODY,
        )
    )
    facts.extend(
        FieldWriteFact(
            document_id="doc_held",
            field=_HELD_PY + "branchy.",
            value=CallArgument(kind="string", value=f"w{n}"),
            written_by=_PY_BODY,
        )
        for n in range(_MANY_MEMBERS)
    )
    # A second name for `long`; a name with fewer alternative writes than `PATH_CAP`; and a
    # name written as it and with as many more alternatives as take the sum past the cap.
    facts.append(
        FieldWriteFact(
            document_id="doc_held",
            field=_HELD_PY + "long_alias.",
            value=CallArgument(kind="field", symbol=_HELD_PY + "long."),
            written_by=_PY_BODY,
        )
    )
    for name, count in (("half", _FEW_WRITES), ("doubled", _FEW_WRITES)):
        facts.extend(
            FieldWriteFact(
                document_id="doc_held",
                field=_HELD_PY + name + ".",
                value=CallArgument(kind="string", value=f"{name}{n}"),
                written_by=_PY_BODY,
            )
            for n in range(count)
        )
    facts.append(
        FieldWriteFact(
            document_id="doc_held",
            field=_HELD_PY + "doubled.",
            value=CallArgument(kind="field", symbol=_HELD_PY + "half."),
            written_by=_PY_BODY,
        )
    )
    for name in (*lists, "renamed", "long", "branchy", "long_alias", "half", "doubled"):
        reader = _PY + _HELD_PY + "read_" + name + _PY_DIS
        facts.append(
            SymbolFact(
                document_id="doc_held",
                symbol=reader,
                construct_kind=ConstructKind.METHOD,
                enclosing=_PY + _HELD_PY,
            )
        )
        facts.append(
            _py_site(
                reader, 0, _PY_SINK, [CallArgument(kind="field", symbol=_HELD_PY + name + ".")]
            )
        )
    return facts


@pytest.fixture(scope="module")
def held_py(tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    tmp_path = tmp_path_factory.mktemp("values_held_py")
    facts = tmp_path / "facts"
    document = Document(
        document_id="doc_held",
        relative_path="held.py",
        module_id="shop",
        language="python",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="python",
        content_hash="sha256:held",
        origin_entry="src",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    write_fact_file(facts / "held.jsonl", document, straight_line(_py_held_facts()))
    write_fact_file(
        facts / "module.jsonl",
        document.model_copy(update={"document_id": "module", "relative_path": "pyproject.toml"}),
        [
            ModuleFact(
                document_id="module",
                module_id="shop",
                module_kind="pyproject",
                languages=["python"],
                source_roots=["src"],
                output_dirs=["src"],
                lookup="c3",
            )
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)
    return workspace


def _held_read(workspace: DuckDbWorkspace, name: str) -> list[Binding]:
    site = _at(workspace, _PY + _HELD_PY + "read_" + name + _PY_DIS, 0)
    return resolve_site(workspace, site)


def _held_answers(workspace: DuckDbWorkspace, name: str) -> list[tuple[object, str | None]]:
    return [(b.slots[0].value, b.slots[0].reason) for b in _held_read(workspace, name)]


def test_a_python_list_nothing_changes_answers_its_members(held_py):
    assert _held_answers(held_py, "plain") == [("a", None), ("b", None)]


@pytest.mark.parametrize("called", _CHANGES)
def test_a_call_on_a_held_list_that_is_not_a_write_makes_it_not_known(held_py, called):
    """**A list changed by a call the facts do not state as a write is not exactly known**
    (spec §4c M7, ruled 2026-11-23): `x.remove(v)`, `x[0] = v` (`__setitem__`), `del x[0]`
    (`__delitem__`) and the rest leave its values unknown, so the read answers `escapes`
    and no member is answered at `resolved`."""
    assert _held_answers(held_py, f"changed_by_{called}") == [(None, "escapes")]


@pytest.mark.parametrize("called", _READS)
def test_a_read_the_language_makes_on_a_held_list_keeps_its_members(held_py, called):
    """`for v in x`, `x[0]`, `v in x`, `len(x)` read the list and change nothing."""
    assert _held_answers(held_py, f"read_by_{called}") == [("a", None), ("b", None)]


def test_a_held_list_handed_to_a_call_is_still_read(held_py):
    """`keep(VERBS)`: a list handed to a call is still read (ruled 2026-11-23): the walk reads
    a field's writes and tracks no hand-over of a field, in Python as in Java. A list handed
    to module code seen to change it is not known (OI-510,
    `test_fastapi_routes.py::test_a_verb_list_held_in_a_module_name_is_read`)."""
    assert _held_answers(held_py, "handed") == [("a", None), ("b", None)]


def test_a_list_changed_through_a_second_name_is_not_known_by_that_name(held_py):
    """`VERBS = BASE` then `VERBS.remove(v)`: the call names `VERBS`, the list is written
    under `BASE`. Read by the name the call was made on, the list is not exactly known."""
    assert _held_answers(held_py, "renamed") == [(None, "escapes")]


def test_a_list_changed_through_a_second_name_is_not_known_by_its_first(held_py):
    """Read by `BASE` it is the same object, changed through `VERBS` (OI-516): not exactly
    known either."""
    assert _held_answers(held_py, "base") == [(None, "escapes")]


def test_the_members_of_one_held_list_do_not_count_against_the_path_cap(held_py):
    """One written list of more members than `PATH_CAP` is one value: every member is read
    (Task 2's `members`), never `non_enumerable`."""
    assert _MANY_MEMBERS > terms.PATH_CAP
    answers = _held_answers(held_py, "long")
    assert len(answers) == _MANY_MEMBERS
    assert all(reason is None for _, reason in answers)


def test_a_second_name_for_a_long_list_reads_every_member(held_py):
    """`Y = X` with `X` one written list longer than `PATH_CAP`: still one list."""
    answers = _held_answers(held_py, "long_alias")
    assert len(answers) == _MANY_MEMBERS
    assert all(reason is None for _, reason in answers)


def test_the_alternatives_a_second_name_reads_count_against_the_path_cap(held_py):
    """`Y = X` where `X` has alternative writes under the cap, and `Y` as many more of its
    own: the alternatives `X` gives are no members of one list, so the sum is past the cap
    (OI-517)."""
    assert 2 * _FEW_WRITES > terms.PATH_CAP >= _FEW_WRITES
    assert len(_held_answers(held_py, "half")) == _FEW_WRITES
    assert _held_answers(held_py, "doubled") == [(None, "non_enumerable")]


def test_more_alternative_writes_than_the_path_cap_are_non_enumerable(held_py):
    """As many ALTERNATIVE writes of one name, each a string, are still past the cap."""
    assert _held_answers(held_py, "branchy") == [(None, "non_enumerable")]


def test_a_stated_wrapper_of_a_class_runs_the_class(tmp_path: Path):
    """`functools.cache(Box)`, stated `result_calls: arg0`: calling the wrapper runs a call of
    `Box`, a class, so the call reader keeps the class as what it runs, as it keeps a function
    (plan 2026-11-23-python-django-redesign Task 7: `login_required(X.as_view())` is `X`). A
    wrapper of a value that is no callable (`cache(128)`) still states nothing."""
    import test_receiver_binding

    workspace = test_receiver_binding._resolved(
        tmp_path,
        {
            "a.py": _REGISTER
            + "import functools\n"
            + "class Box:\n    pass\n"
            + "register(functools.cache(Box))\n"
            + "register(functools.cache(128))\n"
        },
    )
    stated = ({"owner": "functools#", "method": "cache", "form": "result_calls", "arg": 0},)
    index = value_index(workspace, returns_arguments=stated)
    rows = sorted(
        (row for row in workspace.query("call_sites") if row["name"] == "register"),
        key=lambda row: row["ordinal"],
    )
    found = [
        [
            (producer.reason, None if producer.ended_at is None else producer.ended_at.value)
            for producer, _ in producer_paths(index, dict(row), 0, PRODUCER_CALL)
        ]
        for row in rows
    ]
    workspace.close()

    assert found == [[(None, "app/a/Box#")], [("external", None)]]


def test_a_wrapper_that_wraps_what_its_captured_function_gives_stands_for_it(tmp_path: Path):
    """`return JsonResponse(f(request))` (final review I1): the one captured function called
    with the request runs; what the wrapper does with its result is the wrapper's own."""
    source = (
        "def deco(f):\n"
        "    def w(request, *a, **k):\n"
        "        return JsonResponse(f(request, *a, **k))\n"
        "    return w\n"
        "register(deco(page))\n"
    )
    assert _registered(tmp_path, source) == [["page"]]


def test_a_wrapper_that_calls_what_a_call_on_its_captured_function_gives_stands_for_it(
    tmp_path: Path,
):
    """`return log(view)(request)` (OI-533, zulip's `require_server_admin`): what is called is
    what a call on the captured function gives, read through `log`; each registration runs
    its own view, never the wrapper."""
    source = (
        "def log(f):\n"
        "    def w(request, *a, **k):\n"
        "        return f(request, *a, **k)\n"
        "    return w\n"
        "def admin(view):\n"
        "    def x(request, *a, **k):\n"
        "        if not request.user:\n"
        "            return None\n"
        "        return log(view)(request, *a, **k)\n"
        "    return x\n"
        "def other(request):\n    return None\n"
        "register(admin(page))\n"
        "register(admin(other))\n"
    )
    assert _registered(tmp_path, source) == [["page"], ["other"]]


def test_one_wrapper_entered_twice_on_one_path_stands_for_the_view(tmp_path: Path):
    """`log` wraps `admin`'s wrapper and is called again inside it (zulip's
    `require_server_admin` under `zulip_login_required`, OI-537): the second entry of `log`'s
    body is on another call of it, never a cycle; each registration runs its own view."""
    source = (
        "def log(f):\n"
        "    def w(request, *a, **k):\n"
        "        return f(request, *a, **k)\n"
        "    return w\n"
        "def admin(view):\n"
        "    @log\n"
        "    def x(request, *a, **k):\n"
        "        return log(view)(request, *a, **k)\n"
        "    return x\n"
        "def other(request):\n    return None\n"
        "register(admin(page))\n"
        "register(admin(other))\n"
    )
    assert _registered(tmp_path, source) == [["page"], ["other"]]


def test_one_decorator_factory_applied_twice_stands_for_the_view(tmp_path: Path):
    """`@setting('A') @setting('B') def page` (healthchecks' `require_setting`, OI-537): the
    one wrapper body is entered once per application, each its own call."""
    source = (
        "def setting(key):\n"
        "    def decorator(f):\n"
        "        def wrapper(request, *a, **k):\n"
        "            if not key:\n"
        "                return None\n"
        "            return f(request, *a, **k)\n"
        "        return wrapper\n"
        "    return decorator\n"
        "@setting('A')\n"
        "@setting('B')\n"
        "def view(request):\n    return None\n"
        "register(view)\n"
    )
    assert _registered(tmp_path, source) == [["view"]]


@pytest.mark.parametrize(
    ("registered", "read"),
    [
        ("register(only(['GET'])(page))\n", [(LITERAL, "GET")]),
        (
            "register(only(['GET'])(only(['POST'])(page)))\n",
            [(UNRESOLVED, terms.NOT_READABLE)],
        ),
    ],
    ids=["one-call", "two-calls"],
)
def test_a_value_read_through_a_helper_the_path_entered_on_two_calls_is_not_read(
    tmp_path: Path, registered: str, read: list[tuple[str, str]]
):
    """`only(['GET'])(only(['POST'])(page))`: the path to `page` enters `only` on two calls and
    holds the first alone, so `ms` read within it would be `GET` for both entries. Every reader
    of a value on that path gets `not_readable` (ruled 2026-11-25, R6; the guard is the
    walk's, `resolve_positions_on_paths`); a path that entered it once reads its own call."""
    import test_receiver_binding

    source = (
        "def note(v):\n    return None\n"
        "def only(ms):\n    def d(f):\n        note(ms)\n        return f\n    return d\n"
    )
    workspace = test_receiver_binding._resolved(
        tmp_path, {"a.py": _REGISTER + _PAGE + source + registered}
    )
    index = value_index(workspace)
    sites = {row["name"]: dict(row) for row in workspace.query("call_sites")}
    found = [
        (answers["v"].kind, answers["v"].reason or answers["v"].value)
        for _, path in producer_paths(index, sites["register"], 0, PRODUCER_CALL)
        for answers in values.resolve_positions(index, {"v": (sites["note"], 0)}, within=path)
    ]
    workspace.close()

    assert found == read


def test_a_recursive_wrapper_is_a_cycle(tmp_path: Path):
    """A wrapper that calls its own decorator again on the call it was made by is a real
    recursion: the same body entered again under the same call is `cycle`, never the view
    (OI-537 keeps the bound)."""
    source = (
        "def deco(f):\n"
        "    def w(request):\n"
        "        return deco(f)(request)\n"
        "    return w\n"
        "register(deco(page))\n"
    )
    assert _registered(tmp_path, source) == [["cycle"]]


def test_a_wrapper_that_calls_what_an_unread_call_on_its_captured_function_gives_is_a_reason(
    tmp_path: Path,
):
    """`return unseen(view)(request)`: what runs is what the unread call gives, so the answer
    is the reason, never the wrapper."""
    source = (
        "def admin(view):\n"
        "    def x(request):\n"
        "        return unseen(view)(request)\n"
        "    return x\n"
        "register(admin(page))\n"
    )
    assert _registered(tmp_path, source) == [["not_readable"]]


def test_a_wrapper_that_changes_the_response_its_captured_function_gives_stands_for_it(
    tmp_path: Path,
):
    source = (
        "def deco(f):\n"
        "    def w(request):\n"
        "        response = f(request)\n"
        "        response['X'] = 1\n"
        "        return response\n"
        "    return w\n"
        "register(deco(page))\n"
    )
    assert _registered(tmp_path, source) == [["page"]]


def test_a_wrapper_whose_return_takes_two_captured_functions_results_stands_for_both(
    tmp_path: Path,
):
    """What both give goes into what the wrapper returns: it stands for each, never for itself."""
    source = (
        "def other(request):\n    return None\n"
        "def deco(f, g):\n"
        "    def w(request):\n"
        "        return merge(f(request), g(request))\n"
        "    return w\n"
        "register(deco(page, other))\n"
    )
    assert _registered(tmp_path, source) == [["page", "other"]]


def test_a_captured_function_whose_result_is_not_used_is_no_hand_over(tmp_path: Path):
    """`logger(request)` and `if hook(request):` give nothing that the wrapper returns, and
    the wrapped function is not called with the request: the wrapper is itself what runs,
    never the logger or the hook (review of 2026-11-24)."""
    source = (
        "def log_it(request):\n    return None\n"
        "def audited(f, logger=log_it):\n"
        "    def w(request):\n"
        "        logger(request)\n"
        "        return make()\n"
        "    return w\n"
        "def hooked(f, h=log_it):\n"
        "    def x(request):\n"
        "        if h(request):\n"
        "            return None\n"
        "        return wrap(f(request.user))\n"
        "    return x\n"
        "register(audited(page))\n"
        "register(hooked(page))\n"
    )
    assert _registered(tmp_path, source) == [["audited$w"], ["hooked$x"]]


def _merged_receiver_facts() -> list[Fact]:
    """`Row.use() { one(this.cron); }` and `Defaults.build()` (both instance methods),
    `build() { Row a = new Row(); a.setCron("A"); Row r = c != null ? c : new Row();
    r.setCron("MERGED"); }`: the second receiver has two producers, so the scanner writes the
    setter site with no receiver id, as it writes a call on `this`."""
    init = _symbol(_ROW, "<init>", "()V")
    use = _symbol(_ROW, "use", "()V")
    build = _symbol(_DEFAULTS, "build", "()V")
    return [
        _type(_ROW),
        _type(_DEFAULTS),
        _type(_REGISTRY),
        SymbolFact(
            document_id="doc_values",
            symbol=init,
            construct_kind=ConstructKind.CONSTRUCTOR,
            enclosing=_MODULE + _ROW,
            signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
            visibility="public",
            modifiers={"static": False},
        ),
        _void(_ROW, "<init>", "()V"),
        *_setter("setCron", "cron"),
        SymbolFact(
            document_id="doc_values",
            symbol=use,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _ROW,
            signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
            visibility="public",
            modifiers={"static": False},
        ),
        _void(_ROW, "use", "()V"),
        _site(
            use,
            0,
            _ONE_TARGET,
            kind="virtual",
            arguments=[CallArgument(kind="field", symbol=_ROW + "cron.")],
        ),
        SymbolFact(
            document_id="doc_values",
            symbol=build,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + _DEFAULTS,
            signature=Signature(parameters=[], returns=TypeRef(symbol="void#")),
            visibility="public",
            modifiers={"static": False},
        ),
        _void(_DEFAULTS, "build", "()V"),
        _site(build, 0, (_ROW, "<init>", "()V"), kind="special", receiver=1),
        _site(
            build,
            1,
            (_ROW, "setCron", _TAKES_STRING),
            kind="virtual",
            receiver=1,
            arguments=[CallArgument(kind="string", value="A")],
        ),
        _site(
            build,
            2,
            (_ROW, "setCron", _TAKES_STRING),
            kind="virtual",
            arguments=[CallArgument(kind="string", value="MERGED")],
        ),
    ]


def test_a_setter_call_on_a_receiver_with_no_id_is_not_taken_as_a_call_on_this(tmp_path):
    """A JVM receiver with two producers has no value id, so its site reads like a call on
    `this`. It is not proven to be one: `use`'s read of its own `cron` keeps the value set
    through it (`MERGED`) beside `A`, never dropping it as another object's write."""
    facts = tmp_path / "facts"
    write_fact_file(facts / "merged.jsonl", _document(), straight_line(_merged_receiver_facts()))
    write_fixture_module_fact(facts)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    record_return_flows(workspace)
    record_call_edges(workspace)

    assert _values_and_reasons(workspace, _symbol(_ROW, "use", "()V"), 0) == [
        ("A", "None"),
        ("MERGED", "None"),
    ]
