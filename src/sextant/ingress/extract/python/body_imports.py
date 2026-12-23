"""Binds the names an import inside a body writes."""

import ast

from sextant.domain.closed_sets import ConstructKind
from sextant.ingress.extract.python.frames import Scope
from sextant.ingress.extract.python.imports import bind_names, star_base
from sextant.ingress.extract.python.name_sources import Binding, Target
from sextant.ingress.extract.python.names import reference
from sextant.ingress.extract.python.reading import FileState
from sextant.ingress.extract.python.stores import Stores


class BodyImports:
    """Binds the names of each import statement of one file's reading."""

    def __init__(self, state: FileState, stores: Stores) -> None:
        self._state = state
        self._stores = stores
        # Whether the names the module's star imports bind are written (`_starred_variables`).
        self._stars_written = False
        # The arms of an `if` whose star imports are written (`ProjectNames.star_arms`).
        self._arms_written: set[int] = set()

    def bind(self, node: ast.Import | ast.ImportFrom, scope: Scope) -> None:
        """An import inside a function binds a local name. A module-level name that
        branches bind to several things (`try: import ujson as json` / `except
        ImportError: import json`) is read as a static field, one write per binding, so a
        call on it names the field as its receiver and the resolver follows each write. So is
        a module-level import of one variable another file of the module defines (`from
        app.other import urlpatterns`): the name is that value, written once (ruling R9)."""
        context = self._state.context
        bound = bind_names([node], context.here, is_package=context.is_package, index=context.index)
        if scope.frame is not None:
            for name, binding in bound.items():
                # Branches that import one name differently give the closed list, as at
                # module level, never the import read last.
                final = scope.frame.bindings.get(name)
                closed = final is not None and all(t.kind is None for t in final.targets)
                scope.frame.imported[name] = final.targets if final and closed else binding.targets
                scope.frame.values.pop(name, None)
            return
        if scope.class_path is not None:
            return
        if any(alias.name == "*" for alias in node.names):
            self._starred_variables(node, scope)
        for name, binding in bound.items():
            final = scope.types.names.get(name)
            # An import of one project variable is that value, decided by the import's own
            # targets; a name the file rebinds is the file's own variable (fix round 3).
            if final is None or (
                len(final.targets) < 2
                and not (final.targets == binding.targets and self._a_variable(binding.targets))
            ):
                continue
            descriptor = f"{scope.owner}{name}."
            if descriptor not in scope.fields:
                scope.fields.add(descriptor)
                self._state.symbol(
                    descriptor,
                    ConstructKind.FIELD,
                    scope.owner,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    modifiers={"static": True},
                )
            self._stores.write_field(descriptor, reference(binding.targets[0]), scope)

    def _starred_variables(self, node: ast.ImportFrom | ast.Import, scope: Scope) -> None:
        """A module-level `from m import *` of a file of the module binds each variable it
        takes to this module's name, as an import of one variable does (ruling R9): that
        value, written once, for every name the module's read stars take and no statement of
        its own binds (`ProjectHeaders.starred_names`; the last star that takes a name gives
        it, `member`). Written at the first star no test is over, for every such star."""
        headers = self._state.context.index.headers
        here = self._state.context.here
        if headers is not None and scope.guards and isinstance(node, ast.ImportFrom):
            # A star in an arm of an `if` is a write under the arm's test of each variable
            # it gives (zulip's `configured_settings`), written once for the arm.
            base = star_base(node, here, is_package=self._state.context.is_package)
            arms = headers.star_arms(here)
            arm = next(
                (
                    at
                    for at, bases in enumerate(arms)
                    if base in bases and at not in self._arms_written
                ),
                None,
            )
            if arm is not None:
                self._arms_written.add(arm)
                for name, target in headers.arm_gives(here, arm).items():
                    self._starred_variable(name, target, node, scope)
            return
        if headers is None or scope.guards or self._stars_written:
            return
        self._stars_written = True
        for name in headers.starred_names(here):
            held = headers.star_binds(here, name)
            if held is not None:
                # A star under a test gives the source the name: the source's own name.
                if self._a_variable((held,)):
                    self._starred_variable(name, held, node, scope)
                continue
            targets = headers.plain_starred(here, name) or ()
            if len(targets) > 1 and all(self._a_variable((one,)) for one in targets):
                # The source binds the name on several statements (an import of it, then
                # a write under a test): its own name holds every one of them.
                giver = headers.star_giver(here, name)
                targets = (Target(giver, name),) if giver is not None else targets
            if not self._a_variable(targets):
                continue
            self._starred_variable(name, targets[0], node, scope)

    def _starred_variable(
        self, name: str, target: Target, node: ast.ImportFrom | ast.Import, scope: Scope
    ) -> None:
        """One name a star import binds: this module's field, written from `target`. The
        module's own body and its functions then read that field by the name, so a call that
        changes what it holds (`DATABASES["default"]["HOST"] = …`) says on which name."""
        here = self._state.context.here
        scope.types.names.setdefault(name, Binding((Target(here, name, "variable"),)))
        descriptor = f"{scope.owner}{name}."
        if descriptor not in scope.fields:
            scope.fields.add(descriptor)
            self._state.symbol(
                descriptor,
                ConstructKind.FIELD,
                scope.owner,
                node.lineno,
                node.end_lineno or node.lineno,
                modifiers={"static": True},
            )
        self._stores.write_field(descriptor, reference(target), scope)

    def _a_variable(self, targets: tuple[Target, ...] | list[Target]) -> bool:
        """Whether one import target is a variable another file of this module defines."""
        if len(targets) != 1:
            return False
        index, target = self._state.context.index, targets[0]
        return (
            target.member is not None
            and index.headers is not None
            and index.owns(target.module)
            and index.headers.names_a_variable(target.module, target.member)
        )
