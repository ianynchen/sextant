"""Crosses from a parameter to what its callers pass."""

from typing import TYPE_CHECKING, Any

from sextant.application.resolve.beans import Ambiguous, ProvidedBy
from sextant.application.resolve.value_index import (
    _UNPACKED_SEQUENCE,
    LITERAL,
    SYMBOL,
    UNFILLED,
    UNRESOLVED,
    Answer,
    _Reached,
    _Step,
    _Trail,
)
from sextant.application.resolve.value_walk import terms
from sextant.application.resolve.value_walk.paths import _combine, _only, _unresolved
from sextant.application.resolve.value_walk.recipes import _recipe_values, recipe_runs
from sextant.application.resolve.value_walk.rows import called_function, unpacked_may_fill
from sextant.application.resolve.value_walk.terms import (
    _ANY_ARGUMENTS,
    _CALL,
    _CALLER_OF,
    _CAPTURED,
    _FILLED_BY,
    _FRAMEWORK_CALL,
    _PARAMETER,
    _PRODUCED,
    _RECIPE_PATHS,
    _RECIPE_RUN,
    _RETURN_OF,
    _SLOT,
    _TUPLE,
    EXTERNAL,
    NON_ENUMERABLE,
    NOT_READABLE,
    READ_CALLERS,
    Producer,
    _Frames,
)
from sextant.application.resolve.written_types import bound_owner

if TYPE_CHECKING:
    from sextant.application.resolve.value_walk.core import _Walk


class Parameters:
    """Crosses from a parameter to what its callers pass.

    One per walk: it reaches every other position through the `_Walk` it holds."""

    def __init__(self, walk: "_Walk") -> None:
        self._walk = walk
        self._index = walk._index
        self._deps = walk._deps

    def _parameter(
        self, method: str, index: int, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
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
        """
        frame = self._walk.objects._frame_in(frames, method)
        if frame is not None:
            slot = self._index.argument_slot(frame[0], frame[1], method, index)
            if slot == UNFILLED:
                rest = self._rest(method, index, frame, trail, frames)
                if rest is not None:
                    return rest
                return self._default(method, index, frame, trail, frames)
            return self._walk._resolve((_SLOT, frame[0], frame[1], slot), trail, frames)
        if method in self._walk._stop_at_parameters_of:
            return _only(trail, Answer(kind=_PRODUCED, value=Producer(parameter=(method, index))))
        # **A parameter the container fills receives what the container's recipe makes** (spec
        # 2026-11-05 di-recipe-hop §2), before any caller: its callers are the container's
        # generated code, which the hop mirrors and does not follow. Several recipes of its key
        # in the module is `non_enumerable` (which one the container uses is not in the module).
        # A parameter with no recipe in the module reads as before.
        injected = self._index.injected.get((method, index))
        if isinstance(injected, ProvidedBy):
            return self._filled_by(method, index, injected.provider, trail, frames)
        if isinstance(injected, Ambiguous):
            return _only(trail, _unresolved(NON_ENUMERABLE))
        # **A parameter that names its recipe is also what the framework's call of it hands
        # over** (plan 2026-11-08 N5, ruling R14): one more path BESIDE the callers in the
        # module, never before them, so a caller passing an argument stays its own path. With
        # no caller, it is the only path: the framework's fill is no longer outside the code.
        recipe = (
            self._walk._resolve((_RECIPE_PATHS, method, index), trail, ())
            if self._index.recipes.calls and (method, index) in self._index.parameter_values
            else ()
        )
        self._walk._depends((READ_CALLERS, method))
        callers = self._index.callers.get((method, index), ())
        if not callers:
            return self._walk.bindings._open_filled(
                method,
                index,
                trail,
                recipe
                or _only(
                    trail, Answer(kind=UNRESOLVED, reason=EXTERNAL, parameter=(method, index))
                ),
            )
        reached: list[_Reached] = []
        for caller, ordinal, argument in callers:
            if len(reached) > terms.PATH_CAP:
                # The cap bounds the work, not only the answer (R39): past it no more paths
                # are enumerated, and the parameter is one path, `non_enumerable`.
                return self._walk.bindings._open_filled(
                    method, index, trail, _only(trail, _unresolved(NON_ENUMERABLE))
                )
            captured = self._index.captured_as.get((caller, ordinal, argument)) == (method, index)
            context = (_CALLER_OF, method, _CAPTURED) if captured else (_CALLER_OF, method)
            step = _Step(context, f"{caller}@{ordinal}")
            merged = _combine(trail, (step,))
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
            reached.extend(self._walk._resolve((_SLOT, caller, ordinal, argument), merged, frames))
        reached.extend(recipe)
        if len(reached) > terms.PATH_CAP:
            return self._walk.bindings._open_filled(
                method, index, trail, _only(trail, _unresolved(NON_ENUMERABLE))
            )
        return self._walk.bindings._open_filled(method, index, trail, tuple(reached))

    def _rest(
        self, method: str, index: int, call: tuple[str, int], trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...] | None:
        """A `var_positional` parameter (`*methods`) at the call `call` (ruled 2026-12-01,
        decision 3 of the method test; the role of a JVM varargs array): the tuple of the
        positional arguments no parameter takes, in written order, read as a written tuple
        is, one path for each; no argument left over is the empty tuple. None for every other
        parameter, and where the call writes a `*` argument (its members are at no known
        place): the parameter is then not read, as before."""
        declared = self._index.call_parameters.get(method, ())
        site = self._index.sites.get(call)
        if index >= len(declared) or declared[index][1] != "var_positional" or site is None:
            return None
        arguments = site.get("arguments") or []
        if any(entry.get("keyword") == _UNPACKED_SEQUENCE for entry in arguments):
            return None
        taken = set(self._index.argument_slots(call[0], call[1], method))
        left = [
            slot
            for slot, entry in enumerate(arguments)
            if entry.get("keyword") is None and slot not in taken
        ]
        if call in self._index.class_receivers and method in self._index.instance_methods:
            # `C.send(obj, ...)`: the first positional argument is the object (`call_slots`).
            left = left[1:]
        held = {"kind": "array", "symbol": _TUPLE, "elements": [arguments[slot] for slot in left]}
        origin = (_SLOT, call[0], call[1], left[0] if left else len(arguments))
        return self._walk._entry(held, call[0], origin, trail, frames)

    def _default(
        self, method: str, index: int, call: tuple[str, int], trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
        """Parameter `index` of `method`, which the call at `call` fills with no argument: it
        passes the parameter's `default` (Python's rule, N1), resolved in the frame of the body
        that runs the `def` (`defining_body`), on this caller's path. The origin names the
        parameter and has no ordinal, so the `escapes` window is the rest of that body, as for
        a field a call's result is written to. `_unfilled` where there is no default (every
        JVM parameter), where the body is not known, and where the call's `*` or `**` argument
        may fill the parameter (`unpacked_may_fill`): then no default is passed for certain."""
        held = self._index.parameter_values.get((method, index))
        if held is None or held.default is None or held.body is None:
            return _only(trail, _unfilled(method, index))
        site = self._index.sites.get(call)
        declared = self._index.call_parameters.get(method, ())
        kind = declared[index][1] if index < len(declared) else None
        if site is None or unpacked_may_fill(site.get("arguments") or [], kind):
            return _only(trail, _unfilled(method, index))
        return self._walk._entry(
            held.default, held.body, (_PARAMETER, method, index), trail, frames
        )

    def _filled_by(
        self, method: str, index: int, recipe: str, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
        """Parameter `index` of `method` is what `recipe` returns: each of its returns is a path,
        resolved in the recipe's own body with no frame pushed, because no call site in the
        module hands the value over. The recipe's own parameters are container-filled again,
        and a recipe that returns to a position already on the path ends as `cycle`."""
        reached: list[_Reached] = []
        for return_ordinal, entry in self._index.returned_values.get(recipe, ()):
            step = _Step((_FILLED_BY, method, index), f"{recipe} returns {return_ordinal}")
            merged = _combine(trail, (step,))
            if merged is None:
                continue
            reached.extend(
                self._walk._entry(
                    entry, recipe, (_RETURN_OF, recipe, return_ordinal), merged, frames
                )
            )
        return tuple(reached) if reached else _only(trail, _unresolved(NOT_READABLE))

    def _recipe_paths(
        self, method: str, index: int, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
        """What the framework hands parameter `index` of `method` where a marker call names its
        recipe (N5): each recipe the parameter's markers name (`recipe_sites`), read as a value
        (`recipe_values`), then run (`_recipe_runs`), one path each. Empty where no marker
        names one, which is every JVM parameter and every Python one no `names_recipe` model
        reads."""
        # Imported here: `parameter_markers` reads every value through this module's walk.
        from sextant.application.resolve.parameter_markers import (
            building,
            parameter_markers,
            recipe_sites,
        )

        parameter_markers(self._index)
        markers = (
            ()
            if building(self._index)
            else self._index.markers_kept.get((method, index), self._deps, _none_kept)
        )
        sites = recipe_sites(markers, self._index.recipes.calls)
        # The framework's call of `method` is a calling context of it (`_FRAMEWORK_CALL`).
        called = _combine(trail, (_Step((_CALLER_OF, method), _FRAMEWORK_CALL),))
        if not sites or called is None:
            return ()
        reached: list[_Reached] = []
        for site in sites:
            for path, answer in _recipe_values(
                self._index, site, (method, index), self._deps, self._walk
            ):
                merged = _combine(called, path)
                if merged is not None:
                    reached.extend(self._recipe_runs(answer, method, index, merged, frames))
        return tuple(reached)

    def _recipe_runs(
        self, answer: Answer, method: str, index: int, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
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
            return _only(trail, Answer(kind=LITERAL, value=owner, literal_kind=SYMBOL))
        if called_function(answer) is None and owner is None:
            return _only(trail, answer if answer.kind == UNRESOLVED else _unresolved(NOT_READABLE))
        reached: list[_Reached] = []
        for body in recipe_runs(self._index, answer):
            reached.extend(self._walk._resolve((_RECIPE_RUN, body), trail, frames))
        if reached:
            return tuple(reached)
        dispatch = self._index.dispatch
        if (
            owner is not None
            and dispatch is not None
            and dispatch.boundary(owner, _CALL, _ANY_ARGUMENTS)
        ):
            return _only(trail, _unresolved(EXTERNAL))
        return _only(trail, _unresolved(NOT_READABLE))

    def _recipe_returns(self, body: str, trail: _Trail, frames: "_Frames") -> tuple[_Reached, ...]:
        """What the recipe `body` hands the framework (`_recipe_runs`): each return, a
        generator's each yield, a path with a `filled-by` step naming it, read in the body's own
        frame with no frame pushed. One position per body, so it is read once and joined onto
        every parameter's path (R39); the framework runs a recipe once per request for every
        parameter it fills (`use_cache`), so two parameters of one execution agree on it."""
        entries = self._index.yielded_values.get(body) or self._index.returned_values.get(body, ())
        reached: list[_Reached] = []
        for return_ordinal, entry in entries:
            step = _Step((_FILLED_BY, body), f"{body} returns {return_ordinal}")
            merged = _combine(trail, (step,))
            if merged is not None:
                reached.extend(
                    self._walk._entry(
                        entry, body, (_RETURN_OF, body, return_ordinal), merged, frames
                    )
                )
        return tuple(reached)


def _unfilled(method: str, index: int) -> Answer:
    """A parameter a caller's call fills with nothing that can be named (R2): its default,
    a `**` mapping, or a place the facts do not decide. `not_readable`, naming the
    parameter, so a reader can say which one."""
    return Answer(kind=UNRESOLVED, reason=NOT_READABLE, parameter=(method, index))


def _none_kept() -> tuple[tuple[Any, ...], bool]:
    """What `parameter_markers` kept nothing for answers: a parameter with no markers, which
    read nothing."""
    return (), False
