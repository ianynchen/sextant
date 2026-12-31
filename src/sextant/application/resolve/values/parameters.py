"""Crosses from a parameter to what its callers pass."""

import json
from collections.abc import Mapping
from functools import partial
from typing import Any

from sextant.application.resolve.base.argument_slots import UNFILLED, UNPACKED_SEQUENCE
from sextant.application.resolve.base.bean_injection import injected_parameters
from sextant.application.resolve.base.beans import Ambiguous, Injection, ProvidedBy
from sextant.application.resolve.base.value_index import (
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Code,
    Reached,
    Step,
    Trail,
)
from sextant.application.resolve.base.written_types import bound_owner
from sextant.application.resolve.values import terms
from sextant.application.resolve.values.asker_frames import AskerFrames
from sextant.application.resolve.values.bindings import Bindings
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.own_object import read_on
from sextant.application.resolve.values.parameter_markers import (
    MarkersRead,
    markers_of,
    markers_read,
    parameter_values,
    recipe_sites,
)
from sextant.application.resolve.values.paths import combine, only, unresolved
from sextant.application.resolve.values.recipes import (
    recipe_calls_of,
    recipe_runs,
    recipe_values_for,
    recipes_kept,
)
from sextant.application.resolve.values.rows import called_function, unpacked_may_fill
from sextant.application.resolve.values.terms import (
    ANY_ARGUMENTS,
    CALL,
    CALLER_OF,
    CAPTURED,
    EXTERNAL,
    FILLED_BY,
    FRAMEWORK_CALL,
    NON_ENUMERABLE,
    NOT_READABLE,
    PARAMETER,
    PRODUCED,
    READ_CALLERS,
    RECIPE_PATHS,
    RECIPE_RUN,
    RETURN_OF,
    SLOT,
    TUPLE,
    Frames,
    Producer,
)
from sextant.application.resolve.values.walking import Walking


def _injected(code: Code) -> Mapping[tuple[str, int], Injection]:
    """The recipe the container gives each parameter it fills, `(method, index)` -> the
    `Injection` (`bean_injection.injected_parameters`, spec 2026-11-05 di-recipe-hop §2), read
    from every bean model. `Parameters.parameter` reads it before `callers`."""
    stated = code.stated
    if not stated.bean_models:
        return {}
    return injected_parameters(code.workspace, stated.bean_models, stated.value_annotations)


def _yielded_values(code: Code) -> dict[str, tuple[tuple[int, Mapping[str, Any]], ...]]:
    """What each generator yields (`method_return.yielded`, plan 2026-11-08 N10), by method, in
    `MethodReturns.values`' form, by ordinal: read only where a framework hands a parameter
    what a recipe yields (`Parameters._recipe_runs`). Empty for a JVM module."""
    yielded_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]] = {}
    for row in code.workspace.query("method_yields"):
        text = row["value"]
        entry = None if text is None else json.loads(str(text))
        if isinstance(entry, dict):
            method = str(row["method"])
            yielded_values[method] = yielded_values.get(method, ()) + (
                (int(str(row["ordinal"])), entry),
            )
    return yielded_values


class Parameters:
    """Crosses from a parameter to what its callers pass.

    One per walk: it holds its walk (`Walking`), which works out every position it reads and
    starts the marker and recipe walks inside it (`inside`), the walk's `AskerFrames`, and
    `Bindings`."""

    def __init__(self, walk: Walking, asker_frames: AskerFrames, bindings: Bindings) -> None:
        self._walk = walk
        self._bindings = bindings
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._asker_frames = asker_frames
        self._markers: MarkersRead = walk.index.fold(markers_read)
        self._parameter_values = parameter_values(walk.index.code)
        self._recipes = walk.index.fold(recipes_kept)
        self._yielded = walk.index.code.fold(_yielded_values)
        self._injected = walk.index.code.fold(_injected)
        self._recipe_calls = recipe_calls_of(walk.index.code)

    def parameter(
        self,
        method: str,
        index: int,
        trail: Trail,
        frames: "Frames",
        on: frozenset[str] | None = None,
    ) -> tuple[Reached, ...]:
        """A parameter of `method` — the crossing the whole design turns on (§1c).

        Inside a callee the walk descended into, the frame answers: the parameter is the
        argument at the site it came through. Otherwise each `bound_to_parameter` edge is
        a distinct CALLING CONTEXT, and each is its own path — which is what makes two
        callers two bindings rather than a cross product of their values.

        No edge at all is `external`: nothing this workspace scanned binds this parameter,
        so whatever it receives comes from outside what was scanned — a framework calling
        an entry point, or a caller in a dependency nobody read. The answer carries which
        parameter it was (`Answer.parameter`), for the producer reader to name.

        A parameter of a method the producer reader named (`stop_at_parameters_of`) is where
        the path ends, before any caller is read: the reader asked whether the value came
        from this parameter, and every crossing past it answers a different question. **The
        frame answers first**: inside a callee the walk entered through its return, the
        parameter IS the argument at that call — `log(ctx).next()` — and stopping there would
        name a handler that never received this value.

        `on`: the classes the object `method` runs on can be, where the path says it (`OwnObject.
        on_path`, `BindingWrites.binding_writes`), else each class that runs it: a caller that
        calls it on an object of none of them is not followed (`ClassReads.calling`).
        """
        frame = self._asker_frames.frame_in(frames, method)
        if frame is not None:
            if self._walk.reader.declared_types:
                # For a class alone: the value `self.u = self.norm(self.u)` holds is what `norm`
                # makes of the one before, which the same frames would read as a cycle.
                frames = self._asker_frames.left(frames, method)
            slot = self._index.code.argument_slot(frame[0], frame[1], method, index)
            if slot == UNFILLED:
                rest = self._rest(method, index, frame, trail, frames)
                if rest is not None:
                    return rest
                return self._default(method, index, frame, trail, frames)
            return self._walk.resolve((SLOT, frame[0], frame[1], slot), trail, frames)
        if method in self._walk.reader.stop_at_parameters_of:
            return only(trail, Answer(kind=PRODUCED, value=Producer(parameter=(method, index))))
        # **A parameter the container fills receives what the container's recipe makes** (spec
        # 2026-11-05 di-recipe-hop §2), before any caller: its callers are the container's
        # generated code, which the hop mirrors and does not follow. Several recipes of its key
        # in the module is `non_enumerable` (which one the container uses is not in the module).
        # A parameter with no recipe in the module reads as before.
        injected = self._injected.get((method, index))
        if isinstance(injected, ProvidedBy):
            return self._filled_by(method, index, injected.provider, trail, frames)
        if isinstance(injected, Ambiguous):
            return only(trail, unresolved(NON_ENUMERABLE))
        whole = self._bindings.written_whole(method, index)
        if whole:
            return tuple((trail, one) for one in whole)
        # **A parameter that names its recipe is also what the framework's call of it hands
        # over** (plan 2026-11-08 N5, ruling R14): one more path BESIDE the callers in the
        # module, never before them, so a caller passing an argument stays its own path. With
        # no caller, it is the only path: the framework's fill is no longer outside the code.
        recipe = (
            self._walk.resolve((RECIPE_PATHS, method, index), trail, ())
            if self._recipe_calls.calls and (method, index) in self._parameter_values
            else ()
        )
        self._walk.depends((READ_CALLERS, method))
        callers = self._index.call_edges.callers.get((method, index), ())
        if not callers:
            return self._bindings.open_filled(
                method,
                index,
                trail,
                recipe
                or only(trail, Answer(kind=UNRESOLVED, reason=EXTERNAL, parameter=(method, index))),
            )
        reached: list[Reached] = []
        others = folded = False
        one_object = self._walk.reader.on_one_object
        own = self._classes.running(method) if on is None and one_object else on
        for caller, ordinal, argument in callers:
            if self._too_many(reached):
                folded = True
                if not self._folds(reached):
                    # The cap bounds the work, not only the answer (R39): past it no more paths
                    # are enumerated, and the parameter is one path, `non_enumerable`.
                    return self._bindings.open_filled(
                        method, index, trail, only(trail, unresolved(NON_ENUMERABLE))
                    )
            # The classes of the caller's own object, where this one is it: none for a call on
            # another object. Asked first, for a constructor of a base has thousands of callers.
            above = None if own is None else self._classes.calling((caller, ordinal), method, own)
            if above is not None and not above:
                others = True
                continue
            captured = self._index.edges.captured_as.get((caller, ordinal, argument)) == (
                method,
                index,
            )
            context = (CALLER_OF, method, CAPTURED) if captured else (CALLER_OF, method)
            step = Step(context, f"{caller}@{ordinal}")
            merged = combine(trail, (step,))
            if merged is None:
                # This path already crossed out of `method` through a different call, so
                # this caller is not on it. Another slot's path holds that caller.
                continue
            if argument == UNFILLED:
                rest = self._rest(method, index, (caller, ordinal), merged, frames)
                reached.extend(
                    rest
                    if rest is not None
                    else self._default(method, index, (caller, ordinal), merged, frames)
                )
                continue
            position = (SLOT, caller, ordinal, argument)
            if not one_object or above is None or above == self._classes.running(caller):
                reached.extend(self._walk.resolve(position, merged, frames))
                continue
            # One object runs both methods (`self.cached(u)`, whose body calls `self.fetch(u)`):
            # what the caller reads, it reads on an object that runs `method`.
            body = self._classes.body_with_self(caller)
            reached.extend(
                read_on(body, above, merged, frames, partial(self._walk.resolve, position))
            )
        reached.extend(recipe)
        if others and not reached:
            # Every call the walk read is made on another object: this one was handed its value
            # by a call it did not read, so the value is from outside, never nothing (OI-222).
            return only(trail, unresolved(EXTERNAL))
        if (folded or self._too_many(reached)) and not self._folds(reached):
            return self._bindings.open_filled(
                method, index, trail, only(trail, unresolved(NON_ENUMERABLE))
            )
        return self._bindings.open_filled(method, index, trail, tuple(reached))

    def _too_many(self, reached: list[Reached]) -> bool:
        """Whether `reached` is more paths than are kept. For the reader of types the calls that
        pass no value (`None`) are then one path, for they say nothing of the class."""
        if len(reached) > terms.PATH_CAP and self._walk.reader.declared_types:
            none = next((one for one in reached if one[1].null), None)
            reached[:] = [one for one in reached if one is none or not one[1].null]
        return len(reached) > terms.PATH_CAP

    def _folds(self, reached: list[Reached]) -> bool:
        """Makes `reached`, more paths than are kept, one path for each different answer, and says
        whether that is what the parameter may be: the reader asks which values, not on which
        call, and each call's value is known. One that is not leaves the others a guess."""
        kept: dict[Answer, Trail] = {}
        for path, answer in reached:
            kept.setdefault(answer, path)
        reached[:] = [(path, answer) for answer, path in kept.items()]
        return (
            self._walk.reader.declared_types
            and len(kept) <= terms.PATH_CAP
            and all(one.kind != UNRESOLVED for one in kept)
        )

    def _rest(
        self, method: str, index: int, call: tuple[str, int], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...] | None:
        """A `var_positional` parameter (`*methods`) at the call `call` (ruled 2026-12-01,
        decision 3 of the method test; the role of a JVM varargs array): the tuple of the
        positional arguments no parameter takes, in written order, read as a written tuple
        is, one path for each; no argument left over is the empty tuple. None for every other
        parameter, and where the call writes a `*` argument (its members are at no known
        place): the parameter is then not read, as before."""
        declared = self._index.declared.call_parameters.get(method, ())
        site = self._index.calls.sites.get(call)
        if index >= len(declared) or declared[index][1] != "var_positional" or site is None:
            return None
        arguments = site.get("arguments") or []
        if any(entry.get("keyword") == UNPACKED_SEQUENCE for entry in arguments):
            return None
        taken = set(self._index.code.argument_slots(call[0], call[1], method))
        left = [
            slot
            for slot, entry in enumerate(arguments)
            if entry.get("keyword") is None and slot not in taken
        ]
        if (
            call in self._index.calls.class_receivers
            and method in self._index.declared.instance_methods
        ):
            # `C.send(obj, ...)`: the first positional argument is the object (`call_slots`).
            left = left[1:]
        held = {"kind": "array", "symbol": TUPLE, "elements": [arguments[slot] for slot in left]}
        origin = (SLOT, call[0], call[1], left[0] if left else len(arguments))
        return self._walk.entry(held, call[0], origin, trail, frames)

    def _default(
        self, method: str, index: int, call: tuple[str, int], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """Parameter `index` of `method`, which the call at `call` fills with no argument: it
        passes the parameter's `default` (Python's rule, N1), resolved in the frame of the body
        that runs the `def` (`defining_body`), on this caller's path. The origin names the
        parameter and has no ordinal, so the `escapes` window is the rest of that body, as for
        a field a call's result is written to. `_unfilled` where there is no default (every
        JVM parameter), where the body is not known, and where the call's `*` or `**` argument
        may fill the parameter (`unpacked_may_fill`): then no default is passed for certain."""
        held = self._parameter_values.get((method, index))
        if held is None or held.default is None or held.body is None:
            return only(trail, _unfilled(method, index))
        site = self._index.calls.sites.get(call)
        declared = self._index.declared.call_parameters.get(method, ())
        kind = declared[index][1] if index < len(declared) else None
        if site is None or unpacked_may_fill(site.get("arguments") or [], kind):
            return only(trail, _unfilled(method, index))
        return self._walk.entry(held.default, held.body, (PARAMETER, method, index), trail, frames)

    def _filled_by(
        self, method: str, index: int, recipe: str, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """Parameter `index` of `method` is what `recipe` returns: each of its returns is a path,
        resolved in the recipe's own body with no frame pushed, because no call site in the
        module hands the value over. The recipe's own parameters are container-filled again,
        and a recipe that returns to a position already on the path ends as `cycle`."""
        reached: list[Reached] = []
        for return_ordinal, entry in self._index.returned.values.get(recipe, ()):
            step = Step((FILLED_BY, method, index), f"{recipe} returns {return_ordinal}")
            merged = combine(trail, (step,))
            if merged is None:
                continue
            reached.extend(
                self._walk.entry(entry, recipe, (RETURN_OF, recipe, return_ordinal), merged, frames)
            )
        return tuple(reached) if reached else only(trail, unresolved(NOT_READABLE))

    def recipe_paths(
        self, method: str, index: int, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """What the framework hands parameter `index` of `method` where a marker call names its
        recipe (N5): each recipe the parameter's markers name (`recipe_sites`), read as a value
        (`recipe_values`), then run (`_recipe_runs`), one path each. Empty where no marker
        names one, which is every JVM parameter and every Python one no `names_recipe` model
        reads."""
        markers = markers_of(self._walk, self._markers, (method, index))
        sites = recipe_sites(markers, self._recipe_calls.calls)
        # The framework's call of `method` is a calling context of it (`FRAMEWORK_CALL`).
        called = combine(trail, (Step((CALLER_OF, method), FRAMEWORK_CALL),))
        if not sites or called is None:
            return ()
        reached: list[Reached] = []
        for site in sites:
            for path, answer in recipe_values_for(
                self._walk, self._recipe_calls, self._recipes, site, (method, index)
            ):
                merged = combine(called, path)
                if merged is not None:
                    reached.extend(self._recipe_runs(answer, method, index, merged, frames))
        return tuple(reached)

    def _recipe_runs(
        self, answer: Answer, method: str, index: int, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """What calling the recipe `answer` hands parameter `index` of `method`, by the
        call-of-a-value rules: a class constructs an instance of it (ruling R37); a function
        gives its returns, a generator its yields (N10: the framework enters it as a context
        manager, which allows one yield per run, so every yield is a first one); an instance
        gives what its class's `__call__` returns (ruling R29). Each return is a path, read in
        the recipe's own body with no frame pushed, as `_filled_by` reads a container's recipe.
        A recipe whose body is not read is `external` where its lookup left the scanned code,
        else `not_readable`; an answer naming no callable keeps its own reason."""
        owner = bound_owner(answer)
        if called_function(answer) is None and owner is not None and answer.class_object:
            return only(trail, Answer(kind=LITERAL, value=owner, literal_kind=SYMBOL))
        if called_function(answer) is None and owner is None:
            return only(trail, answer if answer.kind == UNRESOLVED else unresolved(NOT_READABLE))
        reached: list[Reached] = []
        for body in recipe_runs(self._index, answer):
            reached.extend(self._walk.resolve((RECIPE_RUN, body), trail, frames))
        if reached:
            return tuple(reached)
        dispatch = self._index.dispatch
        if (
            owner is not None
            and dispatch is not None
            and dispatch.boundary(owner, CALL, ANY_ARGUMENTS)
        ):
            return only(trail, unresolved(EXTERNAL))
        return only(trail, unresolved(NOT_READABLE))

    def recipe_returns(self, body: str, trail: Trail, frames: "Frames") -> tuple[Reached, ...]:
        """What the recipe `body` hands the framework (`_recipe_runs`): each return, a
        generator's each yield, a path with a `filled-by` step naming it, read in the body's own
        frame with no frame pushed. One position per body, so it is read once and joined onto
        every parameter's path (R39); the framework runs a recipe once per request for every
        parameter it fills (`use_cache`), so two parameters of one execution agree on it."""
        entries = self._yielded.get(body) or self._index.returned.values.get(body, ())
        reached: list[Reached] = []
        for return_ordinal, entry in entries:
            step = Step((FILLED_BY, body), f"{body} returns {return_ordinal}")
            merged = combine(trail, (step,))
            if merged is not None:
                reached.extend(
                    self._walk.entry(entry, body, (RETURN_OF, body, return_ordinal), merged, frames)
                )
        return tuple(reached)


def _unfilled(method: str, index: int) -> Answer:
    """A parameter a caller's call fills with nothing that can be named (R2): its default,
    a `**` mapping, or a place the facts do not decide. `not_readable`, naming the
    parameter, so a reader can say which one."""
    return Answer(kind=UNRESOLVED, reason=NOT_READABLE, parameter=(method, index))
