"""A walk passes every read it makes to the position that asked, and a kept answer hands on the
reads it was worked out with.

A binding round keeps every shared upward path that read nothing its new edges change
(`values.core.suffixes_kept`), and walks a site again only where its walk read one of them
(`receiver_binding._walk`). Both hold only if a position's record holds every read made while
it was worked out. Two things can lose one, and each rule below guards one of them:

- **A walk started inside a walk** (task 8 re-review C1). `_Walk` takes the read stack of the
  walk that started it as a required argument, and every walk started inside `_Walk`, or in a
  function `_Walk` reaches, is handed that stack: `self._deps`, or the `deps` the function was
  itself handed.
- **A cache** (task 8 re-review R3-1): an answer worked out once and taken by a later asker
  without the reads it was worked out with. Every cache in the walk's modules is a
  `value_index.Kept`, which keeps each answer with its reads and replays them on a hit. A container
  written any other way is either no cache (a stack or a guard, named below with why), or a
  cache whose computing reads nothing a binding round changes, which is checked. A container
  held by a module-level or enclosing-function name is no exception (re-review round 4).
- **A read never recorded** (task 8 re-review M4-1): a walk that reads a part of the call
  index a round changes (`callers`, `callees`, `called_at`, `reached`) records that read
  (`_Walk._depends`) in the same function, so a round walks again what read it. A fold whose
  answer a round compares, old with new, is recorded where the walk reads its answer instead.
"""

import ast
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import pytest

import sextant.application.resolve
from sextant.application.resolve.base import declared_types, value_index, written_types

_RESOLVE = Path(sextant.application.resolve.__file__).parent
_WALK_CLASSES = frozenset({"_Walk", "Walk", "Walking"})


def _names_the_walk(argument: ast.arg, classes: frozenset[str] = _WALK_CLASSES) -> bool:
    """Whether a parameter is typed as the walk (`walk: _Walk`, `walk: "_Walk"`), or as one of
    `classes`."""
    annotation = argument.annotation
    named = (
        annotation.id
        if isinstance(annotation, ast.Name)
        else annotation.attr
        if isinstance(annotation, ast.Attribute)
        else annotation.value
        if isinstance(annotation, ast.Constant)
        else None
    )
    return named in classes


def _takes_the_walk(tree: ast.Module) -> bool:
    """Whether the module defines a method of the walk, or a function with a parameter typed
    as the walk (`walk: _Walk`)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name in _WALK_CLASSES:
            return True
        if isinstance(node, ast.FunctionDef):
            for argument in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                if _names_the_walk(argument):
                    return True
    return False


def _walk_classes(trees: dict[str, ast.Module]) -> frozenset[str]:
    """`_Walk`, and each class built with the walk it serves (`__init__(self, walk: _Walk)`) or
    with another such class (a part built only from other parts), until nothing is added: a
    collaborator of the walk, whose methods are walk code as `_Walk`'s are."""
    found = set(_WALK_CLASSES)
    classes = [
        node for tree in trees.values() for node in tree.body if isinstance(node, ast.ClassDef)
    ]
    grew = True
    while grew:
        grew = False
        for node in classes:
            if node.name in found:
                continue
            for member in node.body:
                if (
                    isinstance(member, ast.FunctionDef)
                    and member.name == "__init__"
                    and any(
                        _names_the_walk(argument, frozenset(found))
                        for argument in member.args.args[1:]
                    )
                ):
                    found.add(node.name)
                    grew = True
                    break
    return frozenset(found)


def _key(path: Path) -> str:
    """A module's name under `application/resolve/` (`values`, `values.walk`)."""
    return ".".join(path.relative_to(_RESOLVE).with_suffix("").parts).removesuffix(".__init__")


# The modules a walk runs in: every module under `application/resolve/` that defines a method
# taking the walk (today `values`, whose `_Walk` it is), every module of the `value_walk`
# package the walk is split into, its index and written-type readers (`base.value_index`,
# `base.written_types`, and `base.declared_types`, which reads what `written_types` holds).
_MODULES = {
    **{
        _key(Path(str(module.__file__))): str(module.__file__)
        for module in (value_index, written_types, declared_types)
    },
    **{
        _key(path): str(path)
        for path in sorted(_RESOLVE.rglob("*.py"))
        if path.relative_to(_RESOLVE).parts[0] == "values"
        or _takes_the_walk(ast.parse(path.read_text(encoding="utf-8")))
    },
}

# The functions that start a walk of their own. Each is a leaf here: what it passes its own
# `_Walk` is the asker's business, checked where it is called.
_STARTS_A_WALK = frozenset(
    {
        "producer_paths",
        "producers_of",
        "resolve_positions",
        "resolve_positions_on_paths",
        "resolve_site",
        "Walk",
    }
)

# Containers written in these modules that are no cache, and why.
_NOT_A_CACHE = {
    "_deps": "the read stack itself",
    "_pending": "the positions the current path is in the middle of: a cycle guard",
    "_pending_in": "the innermost call each pending position was entered under: the same guard",
    "_open": "the pending positions a result below answered `cycle` about",
    "_entered": "the positions each compute in progress entered: a stack, like `_deps`",
    "reads": "what an object walk read of its asker's frames, kept with its answer",
    "_own_reads": (
        "the own-object reads a walk made, a record the resolve's next walk is built from "
        "(`values._read_together`)"
    ),
    "fold(markers_read).found": (
        "every parameter's markers, for `root_walks.parameter_markers` alone: a root walk, with no "
        "asker to hand reads to; a walk takes a parameter's markers from `kept`, a `Kept`"
    ),
    "fold(markers_read).building": "whether the markers are being built now: a re-entry guard",
    "_folds": (
        "`fold`'s own record of the tables readers built, by builder, and no answer: an answer "
        "written into a table is written to `fold(...)` (`_attribute_of`), which is checked"
    ),
}

# Caches whose computing reads nothing a binding round changes: their answers rest on no read,
# so they need no `Kept`. Checked by `test_a_cache_kept_without_its_reads_reads_nothing_a_round_changes`.
_READS_NOTHING_A_ROUND_CHANGES = frozenset(
    {
        "_slots",
        "_groups",
        "_chains",
    }
)

# What a binding round changes, as the index names it, and the walk's way of recording a read.
# `call_edges` is the record that holds the four.
_ROUND_CHANGES = frozenset(
    {"call_edges", "callers", "callees", "called_at", "reached", "depends", "depended"}
)

# Each part of the call index a binding round changes, and the read kind a walk records for it
# (`values.READ_*`).
_RECORDED_AS = {
    "callers": "READ_CALLERS",
    "callees": "READ_CALLEES",
    "called_at": "READ_CALLED_AT",
    "reached": "READ_REACHED",
}

# Folds of the index a walk asks that read the call index and record no read: each part they
# read, with how many reads go unrecorded, and why. Each is read whole when the walk's
# collaborator is built, never at a position. Any other read in them is checked as any read is.
_READ_UNRECORDED: dict[tuple[str, str], dict[str, int]] = {
    # The calls whose body is not read, a walk's stops as a whole; a binding round that reaches
    # a body changes no row (OI-624).
    ("base.value_index", "_unscanned"): {"reached": 1},
}

# Folds of the index whose answer a binding round compares, old with new, putting each key whose
# answer changed into what it changed (`ValueIndex.fold`'s `compared`): each with the attribute
# the walk's reader holds the answer in and the read kind recorded for it. A walk records its
# read of the answer, once for each read of that attribute in the same function, so the fold's
# own reads of the call index need no record.
_ANSWER_RECORDED: dict[tuple[str, str], tuple[str, str]] = {
    ("values.changes", "changed_lists"): ("_changed_lists", "READ_LISTS"),
    ("values.changes", "changed_inside"): ("_changed_lists", "READ_LISTS"),
}


def _trees() -> dict[str, ast.Module]:
    return {
        name: ast.parse(Path(path).read_text(encoding="utf-8")) for name, path in _MODULES.items()
    }


def _functions(trees: dict[str, ast.Module]) -> dict[tuple[str, str], ast.FunctionDef]:
    """Every function and method of the modules, as `(module, name)` or `(module,
    Class.name)`."""
    found: dict[tuple[str, str], ast.FunctionDef] = {}
    for module, tree in trees.items():
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                found[(module, node.name)] = node
            elif isinstance(node, ast.ClassDef):
                for member in node.body:
                    if isinstance(member, ast.FunctionDef):
                        found[(module, f"{node.name}.{member.name}")] = member
    return found


def _from_imports(tree: ast.AST, importer: str) -> Iterator[tuple[str, str, bool]]:
    """Each name `tree`, in the module `importer`, binds by importing from the modules, as
    (the name, the module, whether the name is that module itself): absolutely, or relatively
    (`from .core import x`, `from . import core` in `values.walk`)."""
    package = importer.split(".")
    if Path(_MODULES[importer]).name != "__init__.py":
        package = package[:-1]
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            above = package[: len(package) - (node.level - 1)]
            module = ".".join([*above, *([node.module] if node.module else [])])
        elif node.module is not None and node.module.startswith("sextant.application.resolve"):
            module = node.module.removeprefix("sextant.application.resolve").removeprefix(".")
        else:
            continue
        for alias in node.names:
            submodule = f"{module}.{alias.name}" if module else alias.name
            if submodule in _MODULES:
                yield alias.asname or alias.name, submodule, True
            elif module in _MODULES:
                yield alias.asname or alias.name, _home(module, alias.name), False


def _home(module: str, name: str) -> str:
    """The module that defines `name` as `module` gives it: a package's `__init__.py` that
    re-exports `name` gives it from the module it imports it from (`from ..values import
    held_at_end` names `values.rows`), followed on through that module in turn."""
    if Path(_MODULES[module]).name != "__init__.py":
        return module
    tree = ast.parse(Path(_MODULES[module]).read_text(encoding="utf-8"))
    return _imported(tree, module).get(name, module)


def _imported(tree: ast.AST, importer: str) -> dict[str, str]:
    """The names `tree`, in the module `importer`, imports from one of the modules, to that
    module."""
    return {name: module for name, module, whole in _from_imports(tree, importer) if not whole}


def _module_aliases(tree: ast.AST, importer: str) -> dict[str, str]:
    """The names `tree`, in the module `importer`, binds to one of the modules itself (`from .
    import core`), to that module."""
    return {name: module for name, module, whole in _from_imports(tree, importer) if whole}


def test_a_relative_import_is_read_as_the_module_it_names():
    """A split that imports with `from .x import y` is read as `from
    sextant.application.resolve.x import y`, so the rules above follow it."""
    relative = ast.parse("from .value_index import Kept\nfrom ..elsewhere import Other\n")
    absolute = ast.parse("from sextant.application.resolve.base.value_index import Kept\n")

    assert (
        _imported(relative, "base.written_types")
        == _imported(absolute, "base.written_types")
        == {"Kept": "base.value_index"}
    )


def test_a_name_a_package_re_exports_is_read_as_the_module_that_defines_it(monkeypatch, tmp_path):
    """`from ..values import held_at_end`, where `values/__init__.py` imports it from
    `values.rows`, names `values.rows`'s function, not the `__init__`'s, so the rules above
    follow it to its body."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("from sextant.application.resolve.pkg.leaf import f\n")
    (package / "leaf.py").write_text("def f(): pass\n")
    monkeypatch.setitem(_MODULES, "pkg", str(package / "__init__.py"))
    monkeypatch.setitem(_MODULES, "pkg.leaf", str(package / "leaf.py"))
    tree = ast.parse("from sextant.application.resolve.pkg import f\nfrom ..pkg import f as g\n")

    assert _imported(tree, "base.written_types") == {"f": "pkg.leaf", "g": "pkg.leaf"}


def test_a_module_imported_from_its_package_is_read_as_that_module(monkeypatch):
    """`from . import core` in `values.walk` binds the module `values.core`, and `from ..base
    import value_index` the module `base.value_index`; a function named through one is followed."""
    for name in ("values.walk", "values.core"):
        monkeypatch.setitem(_MODULES, name, f"{name.replace('.', '/')}.py")
    tree = ast.parse(
        "from . import core\nfrom ..base import value_index\n\n\ndef f():\n    return core.g()\n"
    )
    functions = {("values.core", "g"): ast.parse("def g(): pass").body[0]}

    assert _module_aliases(tree, "values.walk") == {
        "core": "values.core",
        "value_index": "base.value_index",
    }
    assert list(_named("values.walk", tree.body[2], tree, functions)) == [("values.core", "g")]


def _named(
    module: str,
    function: ast.FunctionDef,
    tree: ast.Module,
    functions: dict[tuple[str, str], ast.FunctionDef],
) -> Iterator[tuple[str, str]]:
    """The module functions `function` names, called or handed on as a value."""
    imported = {**_imported(tree, module), **_imported(function, module)}
    held = {**_module_aliases(tree, module), **_module_aliases(function, module)}
    for node in ast.walk(function):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            home = imported.get(node.id, module)
            if (home, node.id) in functions:
                yield (home, node.id)
        elif (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and (node.value.id in held)
            and (held[node.value.id], node.attr) in functions
        ):
            # A function named through its module (`core.f` after `from . import core`).
            yield (held[node.value.id], node.attr)


def _reached_from_the_walk(
    trees: dict[str, ast.Module], functions: dict[tuple[str, str], ast.FunctionDef]
) -> set[tuple[str, str]]:
    """The methods of `_Walk` and of its collaborators, and every function they reach by name,
    short of a walk start."""
    walk_classes = _walk_classes(trees)
    pending = [key for key in functions if key[1].split(".")[0] in walk_classes]
    seen = set(pending)
    while pending:
        key = pending.pop()
        for one in _named(key[0], functions[key], trees[key[0]], functions):
            if one[1] not in _STARTS_A_WALK and one not in seen:
                seen.add(one)
                pending.append(one)
    return seen


def test_a_collaborator_built_with_the_walk_is_checked_as_walk_code(monkeypatch):
    """A class built with the walk it serves (`__init__(self, walk: "_Walk")`, a part of the
    walk split out of `_Walk`) is walk code: its methods are checked as `_Walk`'s are."""
    tree = ast.parse(
        "class Part:\n"
        '    def __init__(self, walk: "_Walk") -> None:\n'
        "        self._walk = walk\n\n"
        "    def read(self):\n"
        "        return self._index.call_edges.callers\n"
    )
    monkeypatch.setitem(_MODULES, "values.part", "values/part.py")
    trees = {"values.part": tree}

    assert ("values.part", "Part.read") in _reached_from_the_walk(trees, _functions(trees))


def test_a_part_built_with_walking_is_checked_as_walk_code(monkeypatch):
    """A part built with `walk: "Walking"` is walk code, as one built with `"_Walk"` is."""
    tree = ast.parse(
        "class Part:\n"
        '    def __init__(self, walk: "Walking") -> None:\n'
        "        self._walk = walk\n\n"
        "    def read(self):\n"
        "        return self._index.call_edges.callers\n"
    )
    monkeypatch.setitem(_MODULES, "values.part", "values/part.py")
    trees = {"values.part": tree}

    assert ("values.part", "Part.read") in _reached_from_the_walk(trees, _functions(trees))


def test_a_part_built_only_from_another_part_is_checked_as_walk_code(monkeypatch):
    """A class whose `__init__` takes a part of the walk (`returns: Returns`) and no walk is walk
    code too: it could read `index.call_edges` without passing its reads."""
    trees = {
        "values.returns": ast.parse(
            "class Returns:\n"
            '    def __init__(self, walk: "Walking") -> None:\n'
            "        self._walk = walk\n"
        ),
        "values.part": ast.parse(
            "class Late:\n"
            "    def __init__(self, returns: Returns) -> None:\n"
            "        self._returns = returns\n\n"
            "    def read(self):\n"
            "        return self._index.call_edges.callers\n"
        ),
    }
    monkeypatch.setitem(_MODULES, "values.part", "values/part.py")

    assert ("values.part", "Late.read") in _reached_from_the_walk(trees, _functions(trees))


def _deps_slot(function: ast.FunctionDef) -> int | None:
    """The position `deps` is passed at, None where it is keyword-only or absent."""
    positional = [argument.arg for argument in function.args.args]
    if positional and positional[0] == "self":
        positional = positional[1:]
    return positional.index("deps") if "deps" in positional else None


def _takes_deps(function: ast.FunctionDef) -> bool:
    return any(
        argument.arg == "deps" for argument in (*function.args.args, *function.args.kwonlyargs)
    )


def _handed(call: ast.Call, slot: int | None) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == "deps":
            return keyword.value
    if slot is not None and slot < len(call.args):
        return call.args[slot]
    return None


def _is_own_stack(value: ast.expr | None, function: ast.FunctionDef, in_walk: bool) -> bool:
    """Whether `value` is the asker's stack: `self._deps` inside `_Walk`, else the `deps` the
    function was handed."""
    if value is None:
        return False
    if in_walk:
        return (
            isinstance(value, ast.Attribute)
            and value.attr == "_deps"
            and isinstance(value.value, ast.Name)
            and value.value.id == "self"
        )
    return isinstance(value, ast.Name) and value.id == "deps" and _takes_deps(function)


def _starts_without_the_stack(trees: dict[str, ast.Module]) -> list[str]:
    """Each call of a walk start, or of a function taking a read stack, in walk code that does
    not pass the asker's stack on."""
    functions = _functions(trees)
    walk_init = functions[("values.core", "Walk.__init__")]
    walk_classes = _walk_classes(trees)
    missing = []
    for key in sorted(_reached_from_the_walk(trees, functions)):
        module, name = key
        function = functions[key]
        in_walk = name.split(".")[0] in walk_classes
        imported = {**_imported(trees[module], module), **_imported(function, module)}
        # A function named under another name in this body (`start = producer_paths`).
        aliases = {
            target.id: node.value.id
            for node in ast.walk(function)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name):
                called = aliases.get(node.func.id, node.func.id)
            elif isinstance(node.func, ast.Attribute) and node.func.attr in _STARTS_A_WALK:
                called = node.func.attr
            else:
                continue
            if called in ("_Walk", "Walk"):
                target = walk_init
            else:
                held = functions.get((imported.get(called, module), called))
                if held is None or not (called in _STARTS_A_WALK or _takes_deps(held)):
                    continue
                target = held
            if not _is_own_stack(_handed(node, _deps_slot(target)), function, in_walk):
                missing.append(f"{module}.{name}: {called} at line {node.lineno}")
    return missing


def test_every_walk_started_inside_a_walk_is_handed_its_stack():
    """Inside `_Walk`, and in every function it reaches, each call of a walk start or of a
    function taking a read stack passes the asker's stack on."""
    assert _starts_without_the_stack(_trees()) == []


def _missing_in(source: str, monkeypatch) -> list[str]:
    """What `_starts_without_the_stack` finds in `source`, a module of walk code that sits
    beside the real `values.core` and `values.readers`."""
    held = _trees()
    trees = {"values.core": held["values.core"], "values.readers": held["values.readers"]}
    trees["values.part"] = ast.parse(source)
    monkeypatch.setitem(_MODULES, "values.part", "values/part.py")
    return [one for one in _starts_without_the_stack(trees) if one.startswith("values.part.")]


def test_a_walk_made_in_walk_code_without_the_stack_is_missing(monkeypatch):
    """`Walk(...)` is a walk start as `_Walk(...)` was: walk code that makes one with a stack
    of its own (`deps=[]`) loses the reads of the position that asked."""
    missing = _missing_in(
        "class Walk:\n    def nested(self, index):\n        return Walk(index, deps=[])\n",
        monkeypatch,
    )

    assert [one.split(" at ")[0] for one in missing] == ["values.part.Walk.nested: Walk"]


def test_a_walk_made_in_walk_code_with_the_stack_is_not_missing(monkeypatch):
    missing = _missing_in(
        "class Walk:\n    def nested(self, index):\n        return Walk(index, deps=self._deps)\n",
        monkeypatch,
    )

    assert missing == []


def _written(
    tree: ast.Module, records: dict[str, str] | None = None
) -> Iterator[tuple[str, str, ast.FunctionDef, str]]:
    """Each container an attribute holds that a function writes, as `(class, function, the
    function, attribute)`: an item stored, or a call that changes it, on `self.x`,
    `self._index.x`, `index.x` or a table `fold` hands out, or on a local naming one; and an
    attribute of an object a fold builder returns (`markers_read -> MarkersRead`, `records`: by
    default the builders of this module), written through a parameter, a local or a part's
    attribute that holds one, as `fold(<builder>).<attribute>` (OI-628). A builder filling the
    record it makes is no such write."""
    changing = {"add", "update", "append", "extend", "setdefault", "discard", "pop", "clear"}
    records = _fold_records({"": tree}) if records is None else records
    builders = {builder: builder for builder in records.values()}
    for owner in tree.body:
        members = owner.body if isinstance(owner, ast.ClassDef) else [owner]
        cls = owner.name if isinstance(owner, ast.ClassDef) else ""
        held_by_part = _held_by_the_part(owner, records, builders) if cls else {}
        for function in members:
            if not isinstance(function, ast.FunctionDef):
                continue
            aliases = {
                target.id: attribute
                for node in ast.walk(function)
                if isinstance(node, ast.Assign | ast.AnnAssign)
                and node.value is not None
                and (attribute := _attribute_of(node.value, {})) is not None
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                if isinstance(target, ast.Name)
            }
            typed = (
                {}
                if f"fold({function.name})" in builders and not cls
                else held_by_part | _typed_as_records(function, records, builders)
            )
            for node in ast.walk(function):
                held = None
                if isinstance(node, ast.Assign | ast.AugAssign):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        for one in target.elts if isinstance(target, ast.Tuple) else [target]:
                            if (on := _on_record(one, typed)) is not None:
                                yield cls, function.name, function, on
                        if isinstance(target, ast.Subscript):
                            held = _attribute_of(target.value, aliases)
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in changing
                ):
                    held = _attribute_of(node.func.value, aliases) or _on_record(
                        node.func.value, typed
                    )
                if held is not None:
                    yield cls, function.name, function, held


def _fold_records(trees: dict[str, ast.Module]) -> dict[str, str]:
    """Each class of these modules a fold builder returns, as `fold(<builder>)`: a function that
    takes a `ValueIndex` or a `Code` and returns the class. Told by its signature, since the
    `fold(builder)` call is often in another module (`markers_read` is folded in `parameters` and
    `root_walks`); `mypy --strict` keeps every function of `src` annotated."""
    classes = {
        node.name for tree in trees.values() for node in tree.body if isinstance(node, ast.ClassDef)
    }
    return {
        returned: f"fold({node.name})"
        for tree in trees.values()
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.args.args
        and _type_name(node.args.args[0].annotation) in ("ValueIndex", "Code")
        and (returned := _type_name(node.returns)) in classes
    }


def _type_name(annotation: ast.expr | None) -> str | None:
    """The class an annotation names, written bare or quoted."""
    if isinstance(annotation, ast.Name):
        return annotation.id
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return annotation.value
    return None


def _typed_as_records(
    function: ast.FunctionDef, records: dict[str, str], builders: dict[str, str]
) -> dict[str, str]:
    """The parameters and locals of `function` that hold an object in `records`, each with the
    fold that hands it out: typed with its class, or set from `fold(<builder>)`."""
    named = [(one.arg, one.annotation) for one in function.args.args + function.args.kwonlyargs]
    held = {
        name: records[cls]
        for name, annotation in named
        if (cls := _type_name(annotation)) is not None and cls in records
    }
    for node in ast.walk(function):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [target.id for target in targets if isinstance(target, ast.Name)]
            if (fold := _holding(node, records, builders)) is not None:
                held.update(dict.fromkeys(names, fold))
    return held


def _held_by_the_part(
    owner: ast.ClassDef, records: dict[str, str], builders: dict[str, str]
) -> dict[str, str]:
    """The attributes of a part (`self._markers`) that hold an object in `records`, by any method
    of the class, as `self.<attribute>`."""
    return {
        f"self.{target.attr}": fold
        for node in ast.walk(owner)
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
        and (fold := _holding(node, records, builders)) is not None
    }


def _holding(
    node: ast.Assign | ast.AnnAssign, records: dict[str, str], builders: dict[str, str]
) -> str | None:
    """The fold an assignment's target holds: by its annotation (`x: MarkersRead = ...`) or by
    its value (`... = index.fold(markers_read)`)."""
    if isinstance(node, ast.AnnAssign) and (cls := _type_name(node.annotation)) in records:
        return records[cls]
    value = node.value
    if (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Attribute)
        and value.func.attr == "fold"
        and value.args
        and isinstance(value.args[0], ast.Name)
    ):
        return builders.get(f"fold({value.args[0].id})")
    return None


def _on_record(node: ast.expr, typed: dict[str, str]) -> str | None:
    """`fold(<builder>).<attribute>` where `node` is an attribute, or an item of one, of an object
    in `typed`."""
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute) and (holder := ast.unparse(node.value)) in typed:
        return f"{typed[holder]}.{node.attr}"
    return None


def _attribute_of(node: ast.expr, aliases: dict[str, str]) -> str | None:
    """The attribute `node` is, on `self`, `self._index` or `index`, or a local naming one; a
    table of the index or of its `Code`, and what that table holds, is `fold(builder)`."""
    if isinstance(node, ast.Subscript):
        return _attribute_of(node.value, aliases)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return f"fold({ast.unparse(node.args[0])})" if node.func.attr == "fold" else None
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    if not isinstance(node, ast.Attribute):
        return None
    base = node.value
    if isinstance(base, ast.Name) and base.id in ("self", "index"):
        return node.attr
    within = _attribute_of(base, aliases)
    if within is not None and within.startswith("fold("):
        return within
    if (
        isinstance(base, ast.Attribute)
        and base.attr == "_index"
        and isinstance(base.value, ast.Name)
        and base.value.id == "self"
    ):
        return node.attr
    return None


def _folds_of_the_code(trees: dict[str, ast.Module]) -> dict[str, ast.ClassDef | ast.FunctionDef]:
    """The classes and functions a module of `trees` asks the `Code` for
    (`walk._index.code.fold(ClassReads)`). Each is built from the `Code` alone, which holds
    nothing a binding round changes, so the answers it keeps need no reads beside them."""
    asked = {
        argument.id
        for tree in trees.values()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("code.fold")
        for argument in node.args
        if isinstance(argument, ast.Name)
    }
    return {
        node.name: node
        for tree in trees.values()
        for node in tree.body
        if isinstance(node, ast.ClassDef | ast.FunctionDef) and node.name in asked
    }


def _reaches_past_the_code(fold: ast.ClassDef | ast.FunctionDef) -> list[str]:
    """What `fold` names that can lead it to the call edges: the index, a walk or a resolve as
    the type of a parameter or of a value, or a part of the call index."""
    return [
        f"{fold.name} line {node.lineno} names {named}"
        for node in ast.walk(fold)
        for named in (
            node.id
            if isinstance(node, ast.Name)
            else node.attr
            if isinstance(node, ast.Attribute)
            else node.value
            if isinstance(node, ast.Constant)
            else None,
        )
        if named in _PAST_THE_CODE
    ]


# What holds the call edges or leads to them, and the edges themselves.
_PAST_THE_CODE = _WALK_CLASSES | _ROUND_CHANGES | {"ValueIndex", "Resolve", "index", "_index"}


def test_a_fold_of_the_code_never_takes_the_index():
    """A table built from the `Code` is kept for every round, so nothing in it may read what a
    round changes: no method of it takes the index, a walk or a resolve, and none reads the
    call edges."""
    folds = _folds_of_the_code(_trees())

    assert {
        "ClassReads",
        "StatedReturns",
        "TypeReads",
        "_constructed",
        "_constructed_below",
        "_hands_on",
        "_heirs",
        "_injected",
        "_never_return",
        "_parameter_values",
        "_read_hand_offs",
        "_recipe_calls",
        "_settings_fields",
        "_stated_hand_offs",
        "_stated_hands",
        "_yielded_values",
    } <= set(folds)
    assert [one for fold in folds.values() for one in _reaches_past_the_code(fold)] == []


@pytest.mark.parametrize(
    "method",
    [
        "def read(self, index: ValueIndex): ...",
        'def read(self, held: "ValueIndex"): ...',
        "def read(self, walk: Walk): ...",
        "def read(self, code): return self._edges.callers",
    ],
)
def test_a_fold_of_the_code_that_takes_the_index_is_found(method: str):
    tree = ast.parse(
        f"class Reads:\n    {method}\n\ndef ask(index):\n    return index.code.fold(Reads)\n"
    )

    assert _reaches_past_the_code(_folds_of_the_code({"values.planted": tree})["Reads"]) != []


def test_a_function_folded_over_the_code_that_takes_the_index_is_found():
    tree = ast.parse(
        "def _read(index): return index.call_edges\n\ndef ask(code):\n    return code.fold(_read)\n"
    )

    assert _reaches_past_the_code(_folds_of_the_code({"values.planted": tree})["_read"]) != []


def test_every_cache_a_walk_reads_keeps_its_answers_with_their_reads():
    """No container in the walk's modules is written as a cache but through `Kept`, which keeps
    each answer with its reads, unless it is no cache or reads nothing a round changes, as no
    fold of the `Code` does (`test_a_fold_of_the_code_never_takes_the_index`)."""
    found = []
    trees = _trees()
    folds = _folds_of_the_code(trees)
    records = _fold_records(trees)
    for module, tree in trees.items():
        for cls, name, _, held in _written(tree, records):
            if cls == "Kept" or cls in folds:
                continue
            if held not in _NOT_A_CACHE and held not in _READS_NOTHING_A_ROUND_CHANGES:
                found.append(f"{module}.{cls + '.' if cls else ''}{name} writes {held}")

    assert found == []


@pytest.mark.parametrize(
    "body",
    [
        "memo = self._index.fold(_t)\n        memo[k] = self._walk.depended(k)",
        "memo: dict = self._index.fold(_t)\n        memo[k] = self._walk.depended(k)",
        "self._index.fold(_t)[k] = self._walk.depended(k)",
        "self._index.fold(_t).setdefault(k, self._walk.depended(k))",
        "self._index.fold(_t).found[k] = self._walk.depended(k)",
        "memo = self._index.code.fold(_t)\n        memo[k] = self._walk.depended(k)",
        "index = self._index\n        index.fold(_t)[k] = self._walk.depended(k)",
    ],
)
def test_a_cache_kept_in_a_fold_is_found_however_it_is_written(body: str):
    """An answer stored in a table `fold` hands out, planted in each form the walk's code can
    write it: the next asker would take it without its reads."""
    tree = ast.parse(f"class Bindings:\n    def planted(self, k):\n        {body}\n")

    assert [held for *_, held in _written(tree)] == ["fold(_t)"]


@pytest.mark.parametrize(
    ("body", "held"),
    [
        ("held.found = {}", ["fold(rec).found"]),
        ("held.found, held.building = {}, False", ["fold(rec).found", "fold(rec).building"]),
        ("held.found[k] = 1", ["fold(rec).found"]),
        ("held.count += 1", ["fold(rec).count"]),
    ],
)
def test_a_write_into_an_object_a_fold_hands_out_is_found(body: str, held: list[str]):
    """An answer stored on the object a fold builder returns (`markers_read -> MarkersRead`),
    through a parameter typed with its class: the next asker would take it without its reads."""
    tree = ast.parse(
        "class Rec:\n    found: dict\n\n"
        'def rec(index: "ValueIndex") -> Rec:\n    return Rec()\n\n'
        f"def planted(held: Rec, k):\n    {body}\n"
    )

    assert [found for *_, found in _written(tree)] == held


_HOLDERS = (
    "class Part:\n"
    '    def __init__(self, index: "ValueIndex") -> None:\n'
    "        self._m: Rec = index.fold(rec)\n"
    "    def planted(self, k):\n"
    "        self._m.found[k] = 1\n\n"
    "def local(index, k):\n"
    "    held = index.fold(rec)\n"
    "    held.found = {}\n"
)


def test_a_write_through_a_part_or_a_local_holding_a_fold_object_is_found():
    """The holders real code uses (`Parameters._markers: MarkersRead = walk.index.fold(...)`),
    with the record and its builder in another module, as `MarkersRead` is."""
    builders = ast.parse(
        'class Rec:\n    found: dict\n\ndef rec(index: "ValueIndex") -> Rec:\n    return Rec()\n'
    )
    records = _fold_records({"values.records": builders})

    assert [held for *_, held in _written(ast.parse(_HOLDERS), records)] == [
        "fold(rec).found",
        "fold(rec).found",
    ]


def test_a_builder_filling_its_own_new_record_is_no_cache_write():
    tree = ast.parse(
        "class Rec:\n    found: dict\n\n"
        'def rec(index: "ValueIndex") -> Rec:\n    made: Rec = Rec()\n    made.found = {}\n'
        "    return made\n"
    )

    assert list(_written(tree)) == []


def test_only_kept_reads_what_it_holds():
    """`Kept.held` is read and written by `Kept` alone, and by `suffixes_kept`, which keeps the
    entries a round's edges cannot change with their reads. So are its provisional entries."""
    found = []
    for module, tree in _trees().items():
        for owner in tree.body:
            if isinstance(owner, ast.ClassDef) and owner.name == "Kept":
                continue
            if isinstance(owner, ast.FunctionDef) and owner.name == "suffixes_kept":
                continue
            for node in ast.walk(owner):
                if isinstance(node, ast.Attribute) and node.attr in (
                    "held",
                    "pending",
                    "provisional",
                    "waiting",
                ):
                    found.append(f"{module} line {node.lineno}")

    assert found == []


def test_a_cache_kept_without_its_reads_reads_nothing_a_round_changes():
    """Each cache kept without `Kept` is worked out by code that reads no part of the index a
    binding round changes, records no read, and starts no walk, through every function and
    method it calls in these modules."""
    trees = _trees()
    functions = _functions(trees)
    records = _fold_records(trees)
    found = []
    for module, tree in trees.items():
        for cls, name, function, held in _written(tree, records):
            if held not in _READS_NOTHING_A_ROUND_CHANGES:
                continue
            pending = [(module, f"{cls}.{name}" if cls else name, function)]
            seen = {pending[0][:2]}
            while pending:
                home, label, body = pending.pop()
                for node in ast.walk(body):
                    if isinstance(node, ast.Attribute) and node.attr in _ROUND_CHANGES:
                        found.append(f"{home}.{label} reads {node.attr} for {held}")
                    if isinstance(node, ast.Name) and node.id in _STARTS_A_WALK:
                        found.append(f"{home}.{label} starts a walk for {held}")
                    callee = None
                    if isinstance(node, ast.Name):
                        callee = (home, node.id)
                    elif (
                        isinstance(node, ast.Attribute)
                        and isinstance(node.value, ast.Name)
                        and node.value.id == "self"
                        and "." in label
                    ):
                        callee = (home, f"{label.split('.')[0]}.{node.attr}")
                    if callee in functions and callee not in seen:
                        seen.add(callee)
                        pending.append((*callee, functions[callee]))

    assert found == []


def _index_reads(function: ast.FunctionDef) -> Iterator[tuple[str, int]]:
    """Each read of a part of the call index a round changes, on the `call_edges` of the index
    (`self._index`, `index`, the index of a walk it was handed, or a local naming one) or on a
    local naming that record, as `(field, line)`."""
    walks = {
        argument.arg
        for argument in (*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs)
        if _names_the_walk(argument)
    }
    names = {"index"} | _locals_naming(function, lambda value: _is_the_index(value, set(), walks))
    edges = _locals_naming(function, lambda value: _is_the_call_edges(value, names, walks))
    for node in ast.walk(function):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in _RECORDED_AS
            and isinstance(node.ctx, ast.Load)
            and (
                _is_the_call_edges(node.value, names, walks)
                or (isinstance(node.value, ast.Name) and node.value.id in edges)
            )
        ):
            yield node.attr, node.lineno


def _locals_naming(function: ast.FunctionDef, held: Callable[[ast.expr], bool]) -> set[str]:
    return {
        target.id
        for node in ast.walk(function)
        if isinstance(node, ast.Assign) and held(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _is_the_call_edges(node: ast.expr, names: set[str], walks: set[str]) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "call_edges"
        and _is_the_index(node.value, names, walks)
    )


def _is_the_index(node: ast.expr, names: set[str], walks: set[str]) -> bool:
    """`node` is the index: a name in `names`, `self._index`, or the index of a walk the
    function was handed (`walks`, its parameters typed as the walk: `asker.index`), as a
    function handed the index itself names it `index`."""
    if isinstance(node, ast.Name):
        return node.id in names
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and (
            (node.attr == "_index" and node.value.id == "self")
            or (node.attr == "index" and node.value.id in walks)
        )
    )


def _recorded(function: ast.FunctionDef) -> Counter[str]:
    """How many reads of each kind `function` records: `self._depends((READ_X, ...))`."""
    found: Counter[str] = Counter()
    for node in ast.walk(function):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "depends"
            and node.args
            and isinstance(node.args[0], ast.Tuple)
            and node.args[0].elts
            and isinstance(node.args[0].elts[0], ast.Name)
        ):
            found[node.args[0].elts[0].id] += 1
    return found


@pytest.mark.parametrize(
    "body",
    [
        "return self._index.call_edges.callers.get(key)",
        "index = self._index\n        return index.call_edges.callers.get(key)",
        "edges = self._index.call_edges\n        return edges.callers.get(key)",
    ],
)
def test_a_read_of_the_call_index_is_found_however_it_is_written(body: str):
    """A read with no record beside it, planted in each form the walk's code can write it."""
    tree = ast.parse(f"class _Walk:\n    def planted(self, key):\n        {body}\n")
    function = _functions({"values.core": tree})[("values.core", "_Walk.planted")]

    assert [field for field, _ in _index_reads(function)] == ["callers"]
    assert not _recorded(function)


@pytest.mark.parametrize("handed", ["walk: Walking", 'asker: "Walking"', "walk: Walk"])
def test_a_read_on_the_index_of_a_walk_a_function_is_handed_is_found(handed: str):
    """A function handed the walk in place of the index reads the index through it, whatever
    the parameter is named."""
    name = handed.split(":")[0]
    tree = ast.parse(
        f"def planted({handed}, key):\n    return {name}.index.call_edges.callers.get(key)\n"
    )
    function = _functions({"values.part": tree})[("values.part", "planted")]

    assert [field for field, _ in _index_reads(function)] == ["callers"]


def test_every_read_of_the_call_index_in_a_walk_is_recorded():
    """Inside `_Walk`, and in every function it reaches, a function reading `callers`,
    `callees`, `called_at` or `reached` records that kind of read itself, once for each read
    (M4-1): a round that changes it then walks again every position and site that read it.
    Counted per read, so a function reading one part in two places cannot lose one record
    behind the other."""
    assert _unrecorded_reads(_trees(), _READ_UNRECORDED) == []


def test_each_read_left_unrecorded_is_still_an_unrecorded_read_from_the_walk():
    """An entry of `_READ_UNRECORDED` names a function the walk reaches that reads each part it
    names as often as it says, and records fewer: an entry whose read is now recorded, or gone,
    fails, so none outlives the read it excuses."""
    assert _excuses_not_needed(_trees(), _READ_UNRECORDED) == []


def test_each_fold_whose_answer_is_recorded_is_a_fold_the_walk_reaches_that_reads_the_index():
    """An entry of `_ANSWER_RECORDED` names a fold the walk reaches that reads the call index:
    one that no longer does needs no entry, and kept it would excuse a read added later."""
    trees = _trees()
    functions = _functions(trees)
    reached = _reached_from_the_walk(trees, functions)

    assert [
        key
        for key in sorted(_ANSWER_RECORDED)
        if key not in reached or not any(_index_reads(functions[key]))
    ] == []


def _unrecorded_reads(
    trees: dict[str, ast.Module],
    excused: Mapping[tuple[str, str], Mapping[str, int]],
    answers: Mapping[tuple[str, str], tuple[str, str]] = _ANSWER_RECORDED,
) -> list[str]:
    """Each function the walk reaches that reads a part of the call index, or the answer of a
    fold of `answers`, more often than it records it, less the reads `excused` names and those
    of the folds of `answers`."""
    functions = _functions(trees)
    missing = []
    for key in sorted(_reached_from_the_walk(trees, functions)):
        function = functions[key]
        reads = Counter(field for field, _ in _index_reads(function) if key not in answers)
        reads.subtract(excused.get(key, {}))
        recorded = _recorded(function)
        for field, count in sorted(reads.items()):
            if recorded[_RECORDED_AS[field]] < count:
                missing.append(
                    f"{key[0]}.{key[1]} reads {field} {count} times, records "
                    f"{recorded[_RECORDED_AS[field]]}"
                )
        for held, kind in answers.values():
            count = sum(
                1
                for node in ast.walk(function)
                if isinstance(node, ast.Attribute)
                and node.attr == held
                and isinstance(node.ctx, ast.Load)
            )
            if recorded[kind] < count:
                missing.append(
                    f"{key[0]}.{key[1]} reads {held} {count} times, records {recorded[kind]}"
                )
    return missing


def _excuses_not_needed(
    trees: dict[str, ast.Module], excused: Mapping[tuple[str, str], Mapping[str, int]]
) -> list[str]:
    """Each read `excused` names that the walk does not reach, or that its function no longer
    makes as often, or records."""
    functions = _functions(trees)
    reached = _reached_from_the_walk(trees, functions)
    stale = []
    for key, fields in sorted(excused.items()):
        if key not in reached:
            stale.append(f"{key[0]}.{key[1]} is not reached from the walk")
            continue
        reads = Counter(field for field, _ in _index_reads(functions[key]))
        recorded = _recorded(functions[key])
        for field, count in sorted(fields.items()):
            if reads[field] < count or recorded[_RECORDED_AS[field]] >= reads[field]:
                stale.append(
                    f"{key[0]}.{key[1]} reads {field} {reads[field]} times, records "
                    f"{recorded[_RECORDED_AS[field]]}, excused {count}"
                )
    return stale


_PLANTED_FOLD = (
    "class _Walk:\n"
    "    def read(self):\n"
    "        return _fold(self._index, self)\n\n"
    "def _fold(index, walk):\n"
    "{body}"
)


def test_a_read_past_the_one_excused_is_found(monkeypatch):
    """An entry excuses its count of reads, not the function: a second read of the same part,
    or a read of another, is still a read with no record."""
    tree = ast.parse(
        _PLANTED_FOLD.format(
            body="    index.call_edges.callees\n"
            "    index.call_edges.callees\n"
            "    return index.call_edges.callers\n"
        )
    )
    monkeypatch.setitem(_MODULES, "values.planted", "values/planted.py")
    trees = {"values.planted": tree}

    assert _unrecorded_reads(trees, {("values.planted", "_fold"): {"callees": 1}}) == [
        "values.planted._fold reads callees 1 times, records 0",
        "values.planted._fold reads callers 1 times, records 0",
    ]


def test_an_excused_read_that_is_now_recorded_is_found(monkeypatch):
    """An entry whose read the function now records is no longer needed, and kept it would
    hide the loss of that record later."""
    tree = ast.parse(
        _PLANTED_FOLD.format(
            body="    walk.depends((READ_CALLEES, None))\n    return index.call_edges.callees\n"
        )
    )
    monkeypatch.setitem(_MODULES, "values.planted", "values/planted.py")
    trees = {"values.planted": tree}

    assert _excuses_not_needed(trees, {("values.planted", "_fold"): {"callees": 1}}) == [
        "values.planted._fold reads callees 1 times, records 1, excused 1"
    ]


def test_a_read_of_an_answer_a_round_compares_with_no_record_is_found(monkeypatch):
    """The answer of a fold a round compares is recorded where the walk reads it: a read of the
    attribute that holds it with no record beside it is found, and the fold's own read of the
    call index is not."""
    tree = ast.parse(
        "class _Walk:\n"
        "    def __init__(self):\n"
        "        self._lists = self._index.fold(_fold)\n"
        "    def read(self, s):\n"
        "        return s in self._lists\n\n"
        "def _fold(index):\n"
        "    return index.call_edges.callees\n"
    )
    monkeypatch.setitem(_MODULES, "values.planted", "values/planted.py")
    answers = {("values.planted", "_fold"): ("_lists", "READ_LISTS")}

    assert _unrecorded_reads({"values.planted": tree}, {}, answers) == [
        "values.planted._Walk.read reads _lists 1 times, records 0"
    ]


def _bound_in(function: ast.FunctionDef | ast.Lambda) -> set[str]:
    """The names `function` binds itself: its parameters, and every name it assigns."""
    arguments = function.args
    found = {
        argument.arg
        for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)
    }
    found |= {one.arg for one in (arguments.vararg, arguments.kwarg) if one is not None}
    for node in ast.walk(function):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            found.add(node.id)
    return found


def _changed_names(function: ast.FunctionDef) -> Iterator[tuple[str, int]]:
    """Each name whose container `function` writes: an item stored, or a call that changes
    it, as `(name, line)`."""
    changing = {"add", "update", "append", "extend", "setdefault", "discard", "pop", "clear"}
    for node in ast.walk(function):
        held = None
        if isinstance(node, ast.Assign | ast.AugAssign):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                while isinstance(target, ast.Subscript):
                    target = target.value
                    if isinstance(target, ast.Name):
                        held = target
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in changing
            and isinstance(node.func.value, ast.Name)
        ):
            held = node.func.value
        if held is not None:
            yield held.id, node.lineno


def _module_names(tree: ast.Module) -> set[str]:
    """The names `tree` binds at module level."""
    found = set()
    for node in tree.body:
        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
            if isinstance(node, ast.AnnAssign | ast.AugAssign)
            else []
        )
        found |= {target.id for target in targets if isinstance(target, ast.Name)}
    return found


def test_no_module_level_container_is_written_by_walk_code():
    """A container held by a module-level name is no `self` attribute, so the cache rule above
    cannot see one used as a cache (re-review round 4: a module dict keyed on the index
    replaced `_setter_calls`, and every check passed). No function in the walk's modules writes
    a container a module-level name holds, and none declares a name `global` or `nonlocal`.
    A container a function binds for itself lives for that one call (an accumulator a nested
    function fills), and is not one."""
    found = []
    for module, tree in _trees().items():
        module_names = _module_names(tree)
        for owner in ast.walk(tree):
            if not isinstance(owner, ast.FunctionDef):
                continue
            local = _bound_in(owner)
            for node in ast.walk(owner):
                if isinstance(node, ast.Global | ast.Nonlocal):
                    found.append(f"{module}.{owner.name} declares {node.names}")
            for name, line in _changed_names(owner):
                if name in module_names and name not in local:
                    found.append(f"{module}.{owner.name} writes {name} at line {line}")

    assert found == []
