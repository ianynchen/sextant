"""The record an owner of catalog words gives has a type for each word (SEXTANT-603), so a
reader of the record cannot ask for a word it does not have, or take a text for a list.

Each dataclass or `NamedTuple` at the top of a module in `OWNERS` cannot be changed once made, and
the type of no field has `Any`, `object` or `dict` in it. The types are asked of the imported
class, so an alias, another name of an import and a type written as text are what they stand for.
`UNTYPED` lists the fields that have no better type today, each with its reason. The list only
gets shorter: a field that gets a type leaves it.

Not seen: a field whose type is a record of a module that owns no word. The fields of that record
are not asked (`shapes/arguments.py::Written`, `shapes/marker_keys.py::RequiredWhen`).
"""

import importlib
import typing
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, is_dataclass
from typing import Any, NamedTuple
from typing import Any as Unsaid

from test_catalog_word_readers import OWNERS

# A position, `argN`, a keyword form, or a list of them (`argument_slots.argument_slot`), as the
# catalog writes it: the walk reads the form where it reads the call.
ARGUMENT = "the form of an argument reference"
# What the chain walk reads off a call: an `argN`, a keyword form, a literal, or a table such as
# `{bean_via: argN}` or `{names: [...], sole: V}` (`chain_captures.py`).
CAPTURE = "the form of a capture"

UNTYPED: dict[str, str] = {
    "engines.combinator.words.Continuation.path_arg": ARGUMENT,
    "engines.combinator.words.Continuation.subtree_arg": ARGUMENT,
    "engines.combinator.words.Entry.handler_arg": ARGUMENT,
    "engines.fluent.words.MemberRoute.item_from": ARGUMENT,
    "engines.fluent.words.MemberRoute.method_from": CAPTURE,
    "engines.fluent.words.MemberRoute.path_from": ARGUMENT,
    "engines.interface_implementation.words.Registration.channel_arg": ARGUMENT,
    "engines.interface_implementation.words.Registration.receiver_arg": ARGUMENT,
    "engines.scheduled_call.words.ScheduleCall.handler": ARGUMENT,
    "engines.scheduled_call.words.ScheduleCall.name": ARGUMENT,
    "engines.scheduled_call.words.ScheduleCall.schedule": ARGUMENT,
    "engines.single_call.words.MethodRow.body_arg": ARGUMENT,
    "engines.single_call.words.MethodRow.lambda_arg": ARGUMENT,
    "engines.single_call.words.MethodRow.method_arg": ARGUMENT,
    "engines.single_call.words.MethodRow.response_arg": ARGUMENT,
    "rules.request_params.CallParam.default_arg": ARGUMENT,
    "rules.request_params.CallParam.flag_arg": ARGUMENT,
    "rules.request_params.CallParam.name_arg": ARGUMENT,
    "rules.request_params.CallParam.required_arg": ARGUMENT,
    "rules.request_params.WrittenAs.arg": ARGUMENT,
    "shapes.chain_capture_rules.HandlerAnnotation.http_method": CAPTURE,
    "shapes.chain_entries.Root.captures": CAPTURE,
    "shapes.chain_entries.Step.captures": CAPTURE,
    "shapes.client_base_key.Rung.base_arg": ARGUMENT,
    "shapes.mount_rules.HoldRule.dependencies_arg": ARGUMENT,
    "shapes.mount_rules.HoldRule.prefix_arg": ARGUMENT,
    # Texts and argument references, joined as one prefix.
    "shapes.mount_rules.HoldRule.prefix_default": ARGUMENT,
    "shapes.mount_rules.MountRule.dependencies_arg": ARGUMENT,
    "shapes.mount_rules.MountRule.host_arg": ARGUMENT,
    "shapes.mount_rules.MountRule.parent_arg": ARGUMENT,
    "shapes.mount_rules.MountRule.prefix_arg": ARGUMENT,
    "shapes.mount_rules.MountRule.router_arg": ARGUMENT,
    "shapes.request_body.RequestBody.default_arg": ARGUMENT,
    "shapes.request_body.RequestBody.embed_arg": ARGUMENT,
    "shapes.request_body.RequestBody.name_arg": ARGUMENT,
}

PACKAGE = "sextant.application.resolve."


def _records(names: Mapping[str, object], module: str) -> list[type]:
    """The dataclasses and named tuples of `names` that `module` defines."""
    return [
        each
        for each in names.values()
        if isinstance(each, type)
        and each.__module__ == module
        and (is_dataclass(each) or issubclass(each, tuple) and hasattr(each, "_fields"))
    ]


def _parts(written: Any) -> Iterator[Any]:
    """`written` and every type in it, at any depth."""
    if isinstance(written, list):  # the parameters of a `Callable`
        for each in written:
            yield from _parts(each)
        return
    yield typing.get_origin(written) or written
    for inner in (*typing.get_args(written), getattr(written, "__value__", None)):
        if inner is not None:
            yield from _parts(inner)


def _faults(records: list[type]) -> list[str]:
    """`Record` for each dataclass that is not frozen, and `Record.field` for each field whose
    type has `Any`, `object` or `dict` in it."""
    found = []
    for record in records:
        if is_dataclass(record) and not record.__dataclass_params__.frozen:
            found.append(record.__name__)
        found += [
            f"{record.__name__}.{field}"
            for field, written in typing.get_type_hints(record).items()
            if any(part is untyped for part in _parts(written) for untyped in (Any, object, dict))
        ]
    return found


def test_each_word_of_a_record_has_a_type():
    found = {
        f"{owner.removeprefix(PACKAGE)}.{fault}"
        for owner in OWNERS
        for fault in _faults(_records(vars(importlib.import_module(owner)), owner))
    }

    assert found == set(UNTYPED)


def test_a_planted_fault_is_found_however_it_is_written():
    row = dict[str, Any]
    type Late = Mapping[str, row]

    @dataclass(frozen=True)
    class Words:
        method: str
        direction: Mapping[str, tuple[str, ...]] | None
        url: Any
        peers: Mapping[str, tuple[Any, ...]] | None
        table: dict[str, str]
        text: "typing.Any | None"
        alias: row
        late: Late
        renamed: Unsaid
        thing: object
        things: Mapping[str, object]
        call: typing.Callable[[Any], str]

    class Pair(NamedTuple):
        key: str
        value: Any

    @dataclass
    class Loose:
        method: str

    class Refusal(Exception):
        given: Any

    records = _records(locals(), __name__)

    assert records == [Words, Pair, Loose]
    assert _faults(records) == [
        *(f"Words.{field}" for field in ("url", "peers", "table", "text", "alias", "late")),
        *(f"Words.{field}" for field in ("renamed", "thing", "things", "call")),
        "Pair.value",
        "Loose",
    ]
