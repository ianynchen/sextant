"""The record an owner of catalog words gives has a type for each word (SEXTANT-603), so a
reader of the record cannot ask for a word it does not have, or take a text for a list.

Each dataclass of a module in `OWNERS` is frozen, and the written type of no field names `Any`
or `dict`. `UNTYPED` lists the fields that have no better type today, each with its reason. The
list only gets shorter: a field that gets a type leaves it.
"""

import ast

from ratchet import REPO
from test_catalog_word_readers import OWNERS

# A position, `argN`, a keyword form, or a list of them (`value_index.argument_slot`), as the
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


def _named(expression: ast.AST) -> set[str]:
    """Every name `expression` holds, also inside a type written as text."""
    names = set()
    for node in ast.walk(expression):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names |= _named(ast.parse(node.value, mode="eval"))
    return names


def _faults(source: str) -> list[str]:
    """`Record` for each dataclass of `source` that is not frozen, and `Record.field` for each
    field of one whose type names `Any` or `dict`."""
    found = []
    for record in ast.walk(ast.parse(source)):
        if not isinstance(record, ast.ClassDef):
            continue
        decorator = next((d for d in record.decorator_list if "dataclass" in _named(d)), None)
        if decorator is None:
            continue
        if not (
            isinstance(decorator, ast.Call)
            and any(
                keyword.arg == "frozen"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in decorator.keywords
            )
        ):
            found.append(record.name)
        found += [
            f"{record.name}.{ast.unparse(field.target)}"
            for field in record.body
            if isinstance(field, ast.AnnAssign) and _named(field.annotation) & {"Any", "dict"}
        ]
    return found


def test_each_word_of_a_record_has_a_type():
    src = REPO / "src"
    found = {
        f"{owner.removeprefix(PACKAGE)}.{fault}"
        for owner in OWNERS
        for fault in _faults((src / f"{owner.replace('.', '/')}.py").read_text(encoding="utf-8"))
    }

    assert found == set(UNTYPED)


def test_a_planted_fault_is_found_wherever_it_is_written():
    assert _faults(
        "@dataclass(frozen=True)\n"
        "class Words:\n"
        "    method: str\n"
        "    direction: Mapping[str, str]\n"
        "    url: Any\n"
        "    peers: Mapping[str, tuple[Any, ...]] | None = None\n"
        "    table: dict[str, str]\n"
        "    later: 'typing.Any | None'\n"
    ) == ["Words.url", "Words.peers", "Words.table", "Words.later"]
    assert _faults("@dataclass\nclass Words:\n    method: str\n") == ["Words"]
    assert _faults("@dataclasses.dataclass(frozen=False)\nclass Words:\n    a: str\n") == ["Words"]
    assert _faults("class Refusal(Exception):\n    given: Any\n") == []
