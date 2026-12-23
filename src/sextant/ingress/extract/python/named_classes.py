"""Answers which class a written name names: this file's, another file's or a library's."""

from typing import Protocol

from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.typing_rules import type_symbol


class ClassHeaders(Protocol):
    """What the headers of the module's files say of a name (`name_sources.ProjectNames`)."""

    def member(self, module: str, name: str) -> tuple[Target, ...] | None: ...

    def binds_class(self, module: str, name: str) -> bool: ...


def class_named(
    targets: tuple[Target, ...] | None, index: ModuleIndex, headers: ClassHeaders | None
) -> str | None:
    """The symbol of the class `class_target` finds."""
    found = class_target(targets, index, headers)
    return None if found is None else type_symbol(found)


def class_target(
    targets: tuple[Target, ...] | None, index: ModuleIndex, headers: ClassHeaders | None
) -> Target | None:
    """The one class the `targets` of a written name are, where it is defined: a class of
    this file, one another file binds the name to and to nothing else, or a library's. None for
    any other name, and for a closed list of several."""
    if targets is None or len(targets) != 1 or targets[0].member is None:
        return None
    (target,) = targets
    if target.kind == "class":
        return target
    if target.kind is not None:
        return None
    if not index.owns(target.module):
        libraries = index.libraries
        known = libraries is not None and libraries.shape_of(type_symbol(target)) is not None
        return target if known else None
    defined = None if headers is None else headers.member(target.module, str(target.member))
    if headers is None or defined is None or len(defined) != 1 or defined[0].member is None:
        return None
    (found,) = defined
    if index.owns(found.module):
        return found if headers.binds_class(found.module, str(found.member)) else None
    return class_target(defined, index, None)
