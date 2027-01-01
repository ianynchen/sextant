import hashlib

import pytest

from sextant.domain.symbols import (
    PY_SIGNATURE,
    Symbol,
    bare_descriptor,
    descriptor_parameter_types,
    descriptor_slots,
    disambiguator_of,
    member_name,
    method_descriptor,
    nested_type,
    owner_of,
    packages_of,
    parameter_types,
    returned_type,
    short_class_name,
    simple_name,
    type_descriptor,
    with_method_name,
    without_type_marker,
)

ORDER_SERVICE = Symbol(
    scheme="sextant-jvm",
    package_manager="maven",
    package="com.acme/orders",
    version="2.1.0",
    descriptor="com/acme/OrderService#save().",
)


def test_symbol_renders_the_scip_grammar_when_converted_to_string():
    assert str(ORDER_SERVICE) == (
        "sextant-jvm maven com.acme/orders 2.1.0 com/acme/OrderService#save()."
    )


def test_short_id_is_prefixed_and_stable_when_the_same_symbol_is_built_twice():
    twin = Symbol(**vars(ORDER_SERVICE))
    assert ORDER_SERVICE.short_id == twin.short_id
    assert ORDER_SERVICE.short_id.startswith("sym_")


def test_short_id_differs_when_the_descriptor_differs():
    other = Symbol(**{**vars(ORDER_SERVICE), "descriptor": "com/acme/OrderService#load()."})
    assert other.short_id != ORDER_SERVICE.short_id


def test_owner_of_returns_the_owning_type_descriptor_with_its_trailing_hash():
    assert owner_of("com/acme/OrderService#save().") == "com/acme/OrderService#"


def test_owner_of_is_none_for_a_free_function_symbol_scip_spells_with_no_hash():
    assert owner_of("pkg/handleOrders().") is None


def test_member_name_on_an_enum_constant():
    assert member_name("org/springframework/http/HttpMethod#POST.") == "POST"


def test_member_name_on_a_method():
    assert member_name("com/acme/OrderService#save().") == "save()"


def test_member_name_on_a_hashless_descriptor():
    assert member_name("pkg/handleOrders().") == "pkg/handleOrders()"


def test_bare_descriptor_strips_the_space_separated_module_coordinates():
    assert bare_descriptor(str(ORDER_SERVICE)) == "com/acme/OrderService#save()."


def test_bare_descriptor_is_the_whole_string_when_no_coordinates_are_present():
    assert bare_descriptor("com/acme/OrderService#save().") == "com/acme/OrderService#save()."


def test_type_descriptor_round_trips_the_docstring_example():
    assert type_descriptor("reactor.core.publisher.Mono") == "reactor/core/publisher/Mono#"


def test_simple_name_unchanged_behavior():
    assert simple_name("com/acme/OrderService#") == "OrderService"


def test_without_type_marker_strips_only_the_trailing_hash():
    assert without_type_marker("com/acme/OrderService#") == "com/acme/OrderService"


def test_without_type_marker_is_the_whole_string_when_there_is_no_marker():
    assert without_type_marker("com/acme/OrderService#save().") == ("com/acme/OrderService#save().")
    assert without_type_marker("{http://orders.example.com/ws}quoteOrderRequest") == (
        "{http://orders.example.com/ws}quoteOrderRequest"
    )


def test_disambiguator_is_sig_plus_the_first_four_bytes_of_the_descriptors_sha256():
    """`SymbolNames.disambiguatorOf`'s arithmetic, restated on the reading
    side. Spelled out from `hashlib` rather than copied as a literal, because a
    literal would still match a Python function that had drifted from the Java
    one — this asserts the RULE, and the same rule against a real scan is
    `tests/application/test_return_flow.py`'s job."""
    descriptor = "(Ljava/lang/String;)Ljava/lang/String;"
    expected = hashlib.sha256(descriptor.encode("utf-8")).hexdigest()[:8]
    assert disambiguator_of(descriptor) == "sig_" + expected
    assert len(disambiguator_of(descriptor)) == len("sig_") + 8


def test_two_overloads_of_one_name_get_different_disambiguators():
    """The whole reason the disambiguator exists: a name does not identify a
    method."""
    assert disambiguator_of("(I)V") != disambiguator_of("(J)V")


def test_method_descriptor_composes_the_bare_form_a_call_target_joins_on():
    """A `call_site` target is the JVM's triple; a method symbol is SCIP's
    descriptor. This is the bridge, and its result is BARE — coordinates are
    the writing module's to add (D00 §1)."""
    assert (
        method_descriptor(
            "com/acme/OrderService#", "save", "(Ljava/lang/String;)Ljava/lang/String;"
        )
        == "com/acme/OrderService#save("
        + disambiguator_of("(Ljava/lang/String;)Ljava/lang/String;")
        + ")."
    )


def test_method_descriptor_of_a_scanned_owner_carries_no_module_coordinates():
    """The near-miss OI-4 names: composing the callee from a target must not
    produce a module-prefixed string, or a bare-to-bare join would compare two
    spellings of one identity and match nothing."""
    composed = method_descriptor("com/acme/OrderService#", "save", "()V")
    assert bare_descriptor(composed) == composed


# --- F2 §4.1 / `OI-64`: the two descriptor readers ---------------------------


@pytest.mark.parametrize(
    ("descriptor", "expected"),
    [
        pytest.param("()V", "()", id="no parameters"),
        pytest.param("(Ljava/lang/String;)V", "(Ljava/lang/String;)", id="one object"),
        pytest.param("([Ljava/lang/String;I)V", "([Ljava/lang/String;I)", id="array and primitive"),
        pytest.param(
            "(Ljava/lang/String;Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
            "(Ljava/lang/String;Ljava/lang/Object;)",
            id="the Spring Kafka 3.x send",
        ),
        pytest.param(
            "(Ljava/lang/String;Ljava/lang/Object;)Lorg/springframework/util/concurrent/ListenableFuture;",
            "(Ljava/lang/String;Ljava/lang/Object;)",
            id="the Spring Kafka 2.x send",
        ),
    ],
)
def test_parameter_types_keeps_the_parameters_and_drops_the_return(descriptor: str, expected: str):
    """JLS 8.4.2: name plus parameter types is method identity.

    The last two cases are the point of the function — the same source-level call
    across two Spring Kafka majors, whose descriptors differ ONLY in what they return,
    reduced to the same identity."""
    assert parameter_types(descriptor) == expected


def test_parameter_types_refuses_a_descriptor_with_no_parameter_list():
    """A value that is not a descriptor raises rather than answering.

    It is unreachable from real facts — the extractor writes what the class file holds —
    but it IS reachable from a hand-written catalog, which is why
    `single_call.word_checks.validate_methods` refuses such a row at load, where the message can
    name the catalog and the row. This asserts the boundary the loader is protecting."""
    with pytest.raises(ValueError):
        parameter_types("no parentheses here")


def test_descriptor_parameter_types_splits_a_descriptor_into_dotted_names():
    assert descriptor_parameter_types("()V") == ()
    assert descriptor_parameter_types("(Ljava/lang/String;)V") == ("java.lang.String",)
    assert descriptor_parameter_types(
        "(Ljava/lang/String;ILorg/springframework/web/servlet/function/RequestPredicate;J)V"
    ) == (
        "java.lang.String",
        "int",
        "org.springframework.web.servlet.function.RequestPredicate",
        "long",
    )
    assert descriptor_parameter_types("([Ljava/lang/String;[[IZ)Ljava/lang/Object;") == (
        "java.lang.String[]",
        "int[][]",
        "boolean",
    )
    assert descriptor_parameter_types("(Lkotlin/jvm/functions/Function1;)V") == (
        "kotlin.jvm.functions.Function1",
    )


def test_descriptor_slots_keeps_the_jvm_spelling_and_the_return():
    """The slots as written, so a caller can join some of them back into a descriptor —
    a compiler-emitted default-argument bridge's sibling is its own minus the receiver,
    mask and marker slots (spec 2026-09-19 §3a)."""
    assert descriptor_slots("()V") == ((), "V")
    slots, returned = descriptor_slots(
        "(Lcom/x/Api;Ljava/lang/String;[[IZILjava/lang/Object;)Ljava/lang/String;"
    )
    assert slots == ("Lcom/x/Api;", "Ljava/lang/String;", "[[I", "Z", "I", "Ljava/lang/Object;")
    assert returned == "Ljava/lang/String;"
    assert (
        "(" + "".join(slots[1:4]) + ")" + returned == "(Ljava/lang/String;[[IZ)Ljava/lang/String;"
    )


@pytest.mark.parametrize(
    ("descriptor", "expected"),
    [
        pytest.param("()V", None, id="void returns nothing"),
        pytest.param("(I)I", None, id="a primitive is not an object"),
        pytest.param("()[Ljava/lang/String;", None, id="an array answers None"),
        pytest.param(
            "()Lcom/google/cloud/pubsub/v1/Subscriber;",
            "com/google/cloud/pubsub/v1/Subscriber#",
            id="an object becomes a type descriptor",
        ),
    ],
)
def test_returned_type_answers_only_for_an_object_return(descriptor: str, expected):
    """`OI-64`'s reader. `None` is an answer rather than a gap: a method returning
    `void`, a primitive or an array cannot be handing a constructed object back to its
    caller, which is the only question anyone asks this."""
    assert returned_type(descriptor) == expected


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [
        ("com/acme/OrderService#", "OrderService"),
        ("sextant-jvm maven g/a 1 com/acme/Outer$Inner#", "Outer.Inner"),
        ("com/acme/OrderService$$SpringCGLIB$$0#", "OrderService"),
    ],
)
def test_short_class_name_reads_a_nested_class_with_a_dot_and_drops_a_generated_suffix(
    symbol: str, expected: str
):
    """CP-44 row 6 (`ClassUtils.getShortName`): after the package, cut at `$$`, `$` as `.`."""
    assert short_class_name(symbol) == expected


def test_every_python_method_shares_one_disambiguator():
    assert method_descriptor("a/b#", "f", PY_SIGNATURE) == "a/b#f(" + disambiguator_of("(*)") + ")."


def test_with_method_name_keeps_the_owner_the_arguments_and_the_coordinates():
    """The body a `def` runs in, by the naming rule (ruling R15): same owner, same argument
    list, another name, on a full symbol and on a bare one."""
    assert (
        with_method_name("sextant-python pypi shop 1 app/run/C#m$inner(sig_1).", "m")
        == "sextant-python pypi shop 1 app/run/C#m(sig_1)."
    )
    assert with_method_name("app/run#f(sig_1).", "<clinit>") == "app/run#<clinit>(sig_1)."


@pytest.mark.parametrize(
    ("descriptor", "packages"),
    [("app/a/One#", ("app", "app/a")), ("app/One#", ("app",)), ("One#", ("One",))],
)
def test_the_packages_of_a_type_are_its_folders(descriptor: str, packages: tuple[str, ...]):
    assert packages_of(descriptor) == packages


@pytest.mark.parametrize(
    ("symbol", "found"),
    [
        ("app/A$B$C#", ("app/A$B#", "C")),
        ("app/A$B#", ("app/A#", "B")),
        ("app/A#", None),
        ("app/A$B#held.", None),
    ],
)
def test_a_nested_type_is_named_by_the_type_around_it(symbol: str, found: tuple[str, str] | None):
    assert nested_type(symbol) == found
