"""What a module's language lets a call do, asked one question at a time.

The module fact's `lookup` (D00 §5 `module.lookup`) is the one thing a module states about
its language. Each field below is a question the resolver asks of it, so a place that
needs one answer asks that one and never compares the fact itself: a new language is one
constant here, not a search through the resolver. One analysis is one module, so one set
of rules.
"""

from dataclasses import dataclass

from sextant.application.ports.workspace import Workspace
from sextant.domain.facts import Lookup


@dataclass(frozen=True, slots=True)
class CallRules:
    # How a type's parents are searched (`Dispatch`): in C3 order, else as the JVM's
    # lookup does.
    c3_order: bool
    # **Arguments are bound to parameters by NAME as well as by position** (ruling R2, spec
    # 2026-11-06 §3a) where the module's calls may name them: a keyword argument fills the
    # callee's parameter of that name, positional ones fill parameters in order. Every JVM
    # argument is positional, slot for slot, so there the slot IS the parameter and no
    # name is consulted.
    arguments_by_name: bool
    # `Base.m(self, x)`: a call made through a class rather than an instance hands over
    # `self` as its first argument (`class_receivers_of`).
    classes_receive_calls: bool
    # A nested function's captures come after its written parameters (`bind_captures`), as
    # the capturing closure is called with the written ones first.
    captures_follow_parameters: bool
    # **An object's attributes are one namespace over its classes**: whichever class's code
    # wrote `self.d`, a read takes the writes on every class in the lookup order of its
    # type and its subtypes. javac names the field a JVM read resolves to, so there the
    # symbol alone is the field.
    attributes_by_name: bool
    # A held list is read (known-list-values), so a call made on it (`append`, `extend`)
    # changes what it holds and matters; on the JVM no list is read.
    lists_change_in_place: bool
    # A written annotation is read as a type (trust-the-written-type): a parameter, a
    # return and a field are each what they are written to be.
    written_types: bool
    # A library class is described by its header (`type_header`): its parents, and the
    # fields and functions its body read lists.
    type_headers: bool
    # A settings class states configuration keys: its fields are read from the
    # environment (`settings_keys`).
    settings_objects: bool


JVM = CallRules(
    c3_order=False,
    arguments_by_name=False,
    classes_receive_calls=False,
    captures_follow_parameters=False,
    attributes_by_name=False,
    lists_change_in_place=False,
    written_types=False,
    type_headers=False,
    settings_objects=False,
)
PYTHON = CallRules(
    c3_order=True,
    arguments_by_name=True,
    classes_receive_calls=True,
    captures_follow_parameters=True,
    attributes_by_name=True,
    lists_change_in_place=True,
    written_types=True,
    type_headers=True,
    settings_objects=True,
)


def lookup_of(workspace: Workspace) -> Lookup:
    """The module fact's lookup rule: `c3` where every module states it, else the JVM's."""
    rules = {str(row["lookup"]) for row in workspace.query("lookup_rules")}
    return "c3" if rules == {"c3"} else "jvm"


def rules_of(lookup: Lookup) -> CallRules:
    """The rules of a module whose lookup rule is `lookup`."""
    return PYTHON if lookup == "c3" else JVM
