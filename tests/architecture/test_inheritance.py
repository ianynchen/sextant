"""Composition over inheritance (GUIDELINES §8): a class inherits only for framework
integration, a sealed hierarchy, or an exception.

Every module under `src/sextant/` is imported and every class it defines (nested ones too) is
read. Each direct base must be:

- a framework base in `ALLOWED_BASES`;
- a subclass of `BaseException`;
- `object` or `typing.Generic[...]`, which mark type parameters and give no implementation;
- or, for a class of a sealed hierarchy in `SEALED` (`docs/ARCHITECTURE.md`, "Sealed
  hierarchies"), another class of the same hierarchy.

Anything else is listed in `INHERITANCE_BREAKS` with its base, until the split that removes
it. The Java extractor is read from source: each `class ... extends` names an ASM framework
class (`org.objectweb.asm.*`) or an exception.
"""

import importlib
import inspect
import re
import typing
from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel

_SRC = Path(__file__).resolve().parents[2] / "src"
_JAVA = Path(__file__).resolve().parents[2] / "extractor-jvm" / "src" / "main" / "java"

ALLOWED_BASES = frozenset(
    {BaseModel, typing.Protocol, StrEnum, typing.NamedTuple, typing.TypedDict, yaml.SafeLoader}
)

# Each sealed hierarchy, by its root, to its other classes (`module.Class`).
SEALED: dict[str, frozenset[str]] = {
    "sextant.domain.facts.CallArgument": frozenset(
        {
            "sextant.ingress.extract.python.frames.Part",
            "sextant.ingress.extract.python.narrowing.Narrowed",
        }
    ),
    "sextant.domain.facts.TypeRef": frozenset(
        {"sextant.ingress.extract.python.narrowing._Eliminated"}
    ),
    "sextant.domain.enrichment._ClaimBase": frozenset(
        {
            "sextant.domain.enrichment.ComponentClaim",
            "sextant.domain.enrichment.SectionClaim",
            "sextant.domain.enrichment.DiagramClaim",
            "sextant.domain.enrichment.VerdictClaim",
        }
    ),
}

# "path::Class" (path under `src/sextant/`) to the base it inherits, until its split.
INHERITANCE_BREAKS: dict[str, str] = {
    "ingress/extract/python/structure.py::_Writer": "BodyReader",
}

_MARKERS = (object, typing.Generic)


def _name(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def _hierarchy(name: str) -> str | None:
    return next((root for root, rest in SEALED.items() if name == root or name in rest), None)


def _allowed(cls: type, base: object) -> bool:
    base = typing.get_origin(base) or base
    if base in ALLOWED_BASES or base in _MARKERS:
        return True
    if not isinstance(base, type):
        return False
    if issubclass(base, BaseException):
        return True
    home = _hierarchy(_name(cls))
    return home is not None and _hierarchy(_name(base)) == home


def _classes(owner: object, module: str) -> list[type]:
    """The classes `owner` (a module or a class) defines, and the classes nested in them."""
    prefix = f"{owner.__qualname__}." if inspect.isclass(owner) else ""
    found = []
    for value in vars(owner).values():
        if (
            inspect.isclass(value)
            and value.__module__ == module
            and value.__qualname__.startswith(prefix)
            and "." not in value.__qualname__.removeprefix(prefix)
        ):
            found += [value, *_classes(value, module)]
    return found


def _breaks() -> dict[str, str]:
    found = {}
    for path in sorted((_SRC / "sextant").rglob("*.py")):
        name = ".".join(path.relative_to(_SRC).with_suffix("").parts).removesuffix(".__init__")
        for cls in _classes(importlib.import_module(name), name):
            for base in getattr(cls, "__orig_bases__", cls.__bases__):
                if not _allowed(cls, base):
                    key = f"{path.relative_to(_SRC / 'sextant').as_posix()}::{cls.__qualname__}"
                    found[key] = getattr(typing.get_origin(base) or base, "__name__", str(base))
    return found


def test_every_base_is_a_framework_base_an_exception_or_sealed():
    assert _breaks() == INHERITANCE_BREAKS


def test_a_class_of_a_sealed_hierarchy_may_inherit_another_of_the_same_hierarchy():
    from sextant.domain.facts import CallArgument, TypeRef
    from sextant.ingress.extract.python.frames import Part
    from sextant.ingress.extract.python.narrowing import Narrowed

    class Outside(CallArgument):
        pass

    assert _allowed(Narrowed, Part)
    assert _allowed(Part, CallArgument)
    assert not _allowed(Narrowed, TypeRef)
    assert not _allowed(Outside, CallArgument)


# A string, a text block, a char literal or a comment: none of their text is code.
_NOT_CODE = re.compile(
    r'"""(?:.|\n)*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*(?:.|\n)*?\*/'
)
_EXTENDS = re.compile(r"\bclass\s+\w+\s*(?:<[^{]*?>)?\s+extends\s+([\w.]+)")


def test_every_java_class_extends_an_asm_class_or_an_exception():
    found = []
    for path in sorted(_JAVA.rglob("*.java")):
        code = _NOT_CODE.sub(" ", path.read_text(encoding="utf-8"))
        asm = set(
            re.findall(r"^import\s+org\.objectweb\.asm\.[\w.]*?(\w+)\s*;", code, re.MULTILINE)
        )
        for base in _EXTENDS.findall(code):
            simple = base.rsplit(".", 1)[-1]
            if not (
                simple in asm
                or base.startswith("org.objectweb.asm.")
                or simple.endswith(("Exception", "Error"))
                or simple == "Throwable"
            ):
                found.append(f"{path.relative_to(_JAVA)}: extends {base}")

    assert found == []
