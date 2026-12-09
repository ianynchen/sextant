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

import ast
import importlib
import inspect
import re
import typing
from collections.abc import Iterator
from enum import StrEnum
from pathlib import Path
from types import ModuleType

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


def _allowed(cls: type | str, base: object) -> bool:
    """Whether `cls` (a class, or the `module.Class` name of one defined in a function) may
    inherit `base`."""
    base = typing.get_origin(base) or base
    if base in ALLOWED_BASES or base in _MARKERS:
        return True
    if not isinstance(base, type):
        return False
    if issubclass(base, BaseException):
        return True
    home = _hierarchy(cls if isinstance(cls, str) else _name(cls))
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


def _in_functions(
    tree: ast.AST, prefix: str = "", function: ast.AST | None = None
) -> Iterator[tuple[ast.ClassDef, ast.AST]]:
    """Each class defined inside a function (no import makes it), with the innermost function
    that holds it, and its qualified name (`outer.<locals>.Local`) set as `qualname`."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield from _in_functions(node, f"{prefix}{node.name}.<locals>.", node)
        elif isinstance(node, ast.ClassDef):
            if function is not None:
                node.qualname = f"{prefix}{node.name}"
                yield node, function
            yield from _in_functions(node, f"{prefix}{node.name}.", function)
        else:
            yield from _in_functions(node, prefix, function)


def _evaluated(written: ast.expr, module: ModuleType, label: str) -> object:
    """What a base expression names in the module's namespace; None where it names nothing
    there, or cannot run outside its function (`with_metaclass(...)` with local arguments)."""
    try:
        return eval(compile(ast.Expression(written), label, "eval"), vars(module))
    except Exception:  # noqa: BLE001 - a base that does not evaluate is reported by its text
        return None


def _local_allowed(
    name: str, written: ast.expr, function: ast.AST, module: ModuleType, label: str
) -> bool:
    """Whether a class defined in `function` may inherit the base `written`. A base that is
    another class of the same function is judged by the same rules: it is no framework base
    and in no sealed hierarchy, so it is allowed only as an exception."""
    local = {node.name for node in ast.walk(function) if isinstance(node, ast.ClassDef)}
    if isinstance(written, ast.Name) and written.id in local:
        return _is_exception(written, function, module, label, frozenset())
    base = _evaluated(written, module, label)
    return base is not None and _allowed(name, base)


def _is_exception(
    written: ast.expr, function: ast.AST, module: ModuleType, label: str, seen: frozenset[str]
) -> bool:
    """Whether the base `written` is an exception: a `BaseException` subclass in the module's
    namespace, or a class of the same function whose own base is one."""
    local = {node.name: node for node in ast.walk(function) if isinstance(node, ast.ClassDef)}
    if isinstance(written, ast.Name) and written.id in local:
        return written.id not in seen and any(
            _is_exception(one, function, module, label, seen | {written.id})
            for one in local[written.id].bases
        )
    base = _evaluated(written, module, label)
    return isinstance(base, type) and issubclass(base, BaseException)


def _module_breaks(module: ModuleType, source: str, label: str) -> dict[str, str]:
    """The breaks of the classes `module` defines: read from the module where it is imported,
    and from its source for a class defined inside a function, whose bases are evaluated in
    the module's namespace or found among the classes of the same function. A base that does
    neither is a break by its text."""
    found = {}
    for cls in _classes(module, module.__name__):
        for base in getattr(cls, "__orig_bases__", cls.__bases__):
            if not _allowed(cls, base):
                found[f"{label}::{cls.__qualname__}"] = getattr(
                    typing.get_origin(base) or base, "__name__", str(base)
                )
    for local, function in _in_functions(ast.parse(source)):
        name = f"{module.__name__}.{local.qualname}"
        for written in local.bases:
            if not _local_allowed(name, written, function, module, label):
                found[f"{label}::{local.qualname}"] = ast.unparse(written)
    return found


def _breaks() -> dict[str, str]:
    found = {}
    for path in sorted((_SRC / "sextant").rglob("*.py")):
        name = ".".join(path.relative_to(_SRC).with_suffix("").parts).removesuffix(".__init__")
        found |= _module_breaks(
            importlib.import_module(name),
            path.read_text(encoding="utf-8"),
            path.relative_to(_SRC / "sextant").as_posix(),
        )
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


def _local_breaks(tmp_path, monkeypatch, name: str, body: str) -> dict[str, str]:
    """The breaks of a module whose function `build` holds the classes `body` defines."""
    source = "from pydantic import BaseModel\n\n\ndef build():\n" + body
    (tmp_path / f"{name}.py").write_text(source)
    monkeypatch.syspath_prepend(str(tmp_path))
    return _module_breaks(importlib.import_module(name), source, f"{name}.py")


def test_a_class_defined_inside_a_function_is_checked(tmp_path, monkeypatch):
    body = (
        "    class Kept(BaseModel):\n        pass\n\n"
        "    class Mapping(dict):\n        pass\n\n"
        "    class Below(Kept):\n        pass\n"
    )

    assert _local_breaks(tmp_path, monkeypatch, "local_classes", body) == {
        "local_classes.py::build.<locals>.Mapping": "dict",
        "local_classes.py::build.<locals>.Below": "Kept",
    }


def test_a_local_exception_may_inherit_a_local_exception(tmp_path, monkeypatch):
    """A base that is another class of the same function is judged by the same rules: an
    exception it is, through its own base."""
    body = (
        "    class Failure(ValueError):\n        pass\n\n"
        "    class Worse(Failure):\n        pass\n\n"
        "    class Plain:\n        pass\n\n"
        "    class Below(Plain):\n        pass\n"
    )

    assert _local_breaks(tmp_path, monkeypatch, "local_exceptions", body) == {
        "local_exceptions.py::build.<locals>.Below": "Plain",
    }


def test_a_base_that_cannot_run_outside_its_function_is_a_break_by_its_text(tmp_path, monkeypatch):
    """`dict(1)` raises TypeError where it is evaluated: the test reports it, never crashes."""
    body = "    class Unrunnable(dict(1)):\n        pass\n"

    assert _local_breaks(tmp_path, monkeypatch, "local_unrunnable", body) == {
        "local_unrunnable.py::build.<locals>.Unrunnable": "dict(1)",
    }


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
