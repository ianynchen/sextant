"""Walks one site's receiver back to the type at each path's end."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.declared_types import written_parameter_types
from sextant.application.resolve.base.dispatch import VIRTUAL
from sextant.application.resolve.base.named_targets import NamedTargets, named_targets
from sextant.application.resolve.base.overloads import Overloads
from sextant.application.resolve.base.reads_below import WRITTEN_OWNER
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import ABSENT, Answer, ValueIndex
from sextant.application.resolve.base.written_types import bound_owner
from sextant.application.resolve.passes.handed_on_values import (
    function_of,
    handed_on_as_values,
    stated_calls_of,
    unread_sites,
)
from sextant.application.resolve.passes.receiver_ends import NONE_ON_A_BRANCH, Found, Walked
from sextant.application.resolve.values import (
    ESCAPES,
    EXTERNAL,
    NOT_READABLE,
    PRODUCER_CALLED_OBJECT,
    READ_WRITTEN,
    RECEIVER,
    TYPE,
    TYPE_OF_BODIES,
    Reader,
    called_function,
    never_return,
    producer_paths,
)
from sextant.application.resolve.values.paths import Path
from sextant.domain.closed_sets import Evidence
from sextant.domain.symbols import (
    ANY_TYPE,
    TYPE_OF_TYPE,
    UNION_TYPE,
    bare_descriptor,
    is_type_descriptor,
    method_descriptor,
    read_class_object,
)

_CALL = "__call__"
# The calls the scanner writes for syntax (`xs[i]`, `for x in xs`), which Python looks up on
# the value's type: on a class object that is the metaclass, or `__class_getitem__` for a
# subscript, never the class body's own method (ruling R37).
_PROTOCOL = frozenset({"__getitem__", "__iter__", "__next__", "__aiter__", "__anext__"})
# The receiver reader's key in the index's shared upward paths (`values.core.suffixes`, R39):
# every site's walk over one round's index reads them.
_RECEIVER_READER = "receiver"
_BODIES_READER = "receiver, bodies read"

# What a path's crossings are joined by in `path_id`, outermost first.
_JOIN = " > "

# A written union a parameter carries: its member types, each with whether the value IS the
# class (a `type[X]` member, A11), and whether `None` is one.
_Union = tuple[tuple[tuple[str, bool], ...], bool]


@dataclass(frozen=True)
class Context:
    """What every round reads and no round changes: the functions handed on as values, and
    each parameter's written union."""

    handed_on: frozenset[tuple[str, str]]
    unions: Mapping[tuple[str, int], _Union]
    # Which class has which names.
    names: NamedTargets
    # The methods, bare, that some call site in the module names, and those with no normal
    # return (`values.never_return`): a parameter of one is called, though no edge may
    # reach it.
    named: frozenset[str] = frozenset()
    never_return: frozenset[str] = frozenset()


def context_of(resolve: Resolve, index: ValueIndex) -> Context:
    """What every round of `resolve`'s binding reads and no round changes (`Context`), read
    off `index`."""
    workspace = resolve.workspace
    open_types = {ANY_TYPE} | ({index.dispatch.root} if index.dispatch is not None else set())
    return Context(
        frozenset(
            handed_on_as_values(index, unread_sites(workspace), stated_calls_of(resolve.catalogs))
        ),
        declared_unions(workspace, frozenset(open_types)),
        named_targets(workspace),
        frozenset(
            method_descriptor(str(site["owner"]), str(site["name"]), str(site["descriptor"]))
            for site in index.calls.sites.values()
            if site.get("owner") is not None and site.get("name") is not None
        ),
        never_return(index.code),
    )


def calls_a_library_wrapper(
    index: ValueIndex, key: tuple[str, int], site: Mapping[str, Any]
) -> bool:
    """Whether `site` calls a value whose type the facts name and whose `__call__` no body
    here has: a library type's, such as `functools.cache`'s `_lru_cache_wrapper` or a
    parameter written `Callable[...]`. Calling a function value runs it (ruling R29), and a
    value model may state that calling a wrapper runs the function it wraps (`result_calls`,
    design 2026-11-06-reading-decorators §3e), so the call is walked for the functions its
    receiver is, and only for them: its owner is already known."""
    return (
        site.get("name") == _CALL
        and site.get("owner") is not None
        and not index.call_edges.callees.get(key)
    )


def wrapped(index: ValueIndex, site: Mapping[str, Any]) -> Walked:
    """The function bodies a call of a library-typed value runs (`calls_a_library_wrapper`):
    the ends of its receiver's paths that name a function — a function passed in, or the one a
    `result_calls` wrapper runs. No path names an owner here, so the site keeps the one its
    facts name and gets no `bound_receivers` row."""
    functions: list[str] = []
    depends_on: set[Any] = set()
    for producer, _ in producer_paths(
        index, site, RECEIVER, PRODUCER_CALLED_OBJECT, reads=depends_on
    ):
        body = None if producer.ended_at is None else called_function(producer.ended_at)
        if body is not None and body not in functions:
            functions.append(body)
    return Walked((), frozenset(depends_on), tuple(functions))


def paths(index: ValueIndex, site: Mapping[str, Any], context: Context) -> Walked:
    """The types `site`'s receiver is: a call on the way gives its written return. The bodies are
    read too only where that is not enough: a written return was taken, and a class found does
    not have the called name (`-> Base`, whose body makes the `Sub` that has it)."""
    name = str(site["name"])
    found = _walked(index, site, context, TYPE, _RECEIVER_READER)
    without = found.owners - _having(found, name, context)
    if without and found.depends_on is not None and READ_WRITTEN in found.depends_on:
        bodies = _walked(index, site, context, TYPE_OF_BODIES, _BODIES_READER)
        found = replace(
            _with_bodies(index, found, bodies, without, _having(bodies, name, context)),
            depends_on=found.depends_on | (bodies.depends_on or frozenset()),
        )
    return _without_lacking(found, name, context)


def _with_bodies(
    index: ValueIndex,
    found: Walked,
    bodies: Walked,
    without: frozenset[str],
    having: frozenset[str],
) -> Walked:
    """`found`, each class of `without` in the place of the classes `having` the called name that
    the `bodies` give for it: those that can be an object of it. Where no class of `found` has
    the name, all that the bodies say."""
    if without == found.owners and not found.functions:
        return bodies if having or bodies.functions else found
    overloads = index.code.fold(Overloads)
    given = {
        one: {
            held
            for held in having
            if overloads.is_a(held, one) is not False or overloads.is_a(one, held) is not False
        }
        for one in without
    }
    more = frozenset().union(*given.values())
    return replace(
        found,
        found=tuple(
            dict.fromkeys(
                (
                    *(end for end in found.found if not given.get(end[1] or "")),
                    *(end for end in bodies.found if end[1] in more),
                )
            )
        ),
    )


def _having(walked: Walked, name: str, context: Context) -> frozenset[str]:
    """The classes `walked` found that are not known to lack `name`."""
    names = context.names
    return frozenset(
        owner
        for owner in walked.owners
        if not names.lacks(owner, name) and not names.may_have(owner, name)
    )


def _without_lacking(walked: Walked, name: str, context: Context) -> Walked:
    """`walked` without each class a body makes that does not have `name`, beside one that does:
    the call never runs on it. A written class stays."""
    lacking = {owner for owner in walked.owners if context.names.lacks(owner, name)}
    if not lacking or (lacking == walked.owners and not walked.functions):
        return walked
    return replace(
        walked,
        found=tuple(
            end
            for end in walked.found
            if end[1] not in lacking or (len(end) > 4 and end[4] == Evidence.DECLARED)
        ),
    )


def _walked(
    index: ValueIndex,
    site: Mapping[str, Any],
    context: Context,
    reader: Reader,
    shared: str,
) -> Walked:
    """Every path the walk reaches `site`'s receiver by, as the type it is there or the
    reason it is none — `which_object`, since what is done to an object never makes it an
    object of another type — and what the walk read that a binding round can change."""
    name = str(site["name"])
    parameter = site.get("receiver_parameter")
    stated = site.get("receiver_field") is not None or site.get("receiver_value") is not None
    if parameter is not None and not stated:
        union = context.unions.get((str(site["caller"]), int(str(parameter))))
        if union is not None:
            return _members(index, site, name, union)
    found: list[Found] = []
    if site.get(WRITTEN_OWNER) is not None:
        # The class the method is called through may be one that takes the attribute as is.
        found.append(("", str(site[WRITTEN_OWNER]), None, None))
    depends_on: set[Any] = set()
    handed_on = context.handed_on
    functions: list[str] = []
    named: set[str] = set()
    objects: set[str] = set()
    for producer, path in producer_paths(
        index, site, RECEIVER, reader, shared=shared, reads=depends_on
    ):
        path_id = _JOIN.join(path.labels())
        crossed = path.crossed_out_of()
        ended = producer.ended_at
        owner = None if ended is None else bound_owner(ended)
        body = None if ended is None or name != _CALL else called_function(ended)
        if owner is not None and name == _CALL and ended is not None and ended.class_object:
            # Calling a class constructs it (ruling R37): the call runs the class's
            # constructor, found by its lookup order, never the instance's `__call__`. A
            # written `type[X]` may hold a subclass too, as `cls()` may (A11).
            if path.passed():
                # `Items.as_view()` stands for `Items`, and what it gives is a function.
                found.append((path_id, None, NOT_READABLE, _passed_detail(name, owner)))
                continue
            built = _constructors(index, site, owner, virtual=ended.declared)
            functions.extend(body for body in built if body not in functions)
        elif owner is not None and name in _PROTOCOL and ended is not None and ended.class_object:
            found.append(
                (
                    path_id,
                    None,
                    NOT_READABLE,
                    _class_object_detail(name, bare_descriptor(owner)),
                )
            )
        elif owner is not None:
            # A written `type[X]` may hold a subclass, as an object of `X` may be of one.
            exact = ended is not None and ended.class_object and not ended.declared
            (named if exact else objects).add(owner)
            if ended is not None and ended.declared:
                found.append((path_id, owner, None, None, Evidence.DECLARED))
            else:
                found.append((path_id, owner, None, None))
        elif body is not None:
            if body not in functions:
                functions.append(body)
        elif ended is not None and ended.kind == ABSENT:
            found.append((path_id, None, NOT_READABLE, _absent_detail(name, ended, path)))
        else:
            found.append(
                (
                    path_id,
                    None,
                    *_reason(
                        name,
                        site.get("receiver_field"),
                        producer.reason,
                        producer.parameter,
                        context,
                        _library_call(index, name, producer.made_by),
                    ),
                )
            )
        # A path through a function handed on as a value has callers besides the ones it
        # crossed through or the call that left a parameter unfilled: that function's own,
        # which the module does not show. (One that ended at no caller says so itself.)
        through = list(crossed)
        if producer.parameter is not None and producer.reason != EXTERNAL:
            through.append(producer.parameter[0])
        for method in through:
            if function_of(method) in handed_on:
                found.append(_escapes(name, method))
    if not found and not functions:
        found.append(("", None, NOT_READABLE, _unreached_detail(name)))
    return Walked(
        tuple(dict.fromkeys(found)),
        frozenset(depends_on),
        tuple(functions),
        frozenset(named - objects),
    )


def _unreached_detail(name: str) -> str:
    """Why a call no path reaches binds nothing (`TypeTests`)."""
    return (
        f"no object reaches the receiver of {name}: "
        "the tests before the call rule out each class it can be"
    )


def _absent_detail(name: str, ended: Answer, path: Path) -> str:
    """Why a path whose value the code states binds nothing: `None` (a default the call leaves,
    `= None`, ruling R16, or a `None` written), which has no method to bind, or an empty
    collection (`()`, `[]`), whose type the facts do not write. A `None` read through a test not
    decided (`Path.written_under`: an arm of `x if c else None`, a class attribute an unrun write
    would replace) is a known value, one of several on the site's paths, not an open path (ruling
    R18 (c))."""
    if not ended.null:
        return (
            f"receiver of {name} is an empty collection on this path, of a type "
            "the facts do not write"
        )
    if path.written_under():
        return f"receiver of {name} {NONE_ON_A_BRANCH}"
    return f"receiver of {name} is None on this path"


def _members(
    index: ValueIndex,
    site: Mapping[str, Any],
    name: str,
    union: _Union,
) -> Walked:
    """A written union's members, one row each (carried item (c)); a `None` member has no
    method, which the detail says. A member that is a class object (`type[X]`) is the class:
    calling it constructs it, by its lookup order, as a class object the walk reaches does
    (ruling R37; a fix U5 kept)."""
    members, nullable = union
    written = " | ".join(f"type[{m}]" if of_class else m for m, of_class in members) + (
        " | None" if nullable else ""
    )
    detail = f"receiver of {name} is declared {written}" + (
        f"; None has no {name}, so it is left out" if nullable else ""
    )
    found: list[Found] = []
    functions: list[str] = []
    for member, of_class in members:
        if of_class and name == _CALL:
            built = _constructors(index, site, member, virtual=True)
            functions.extend(body for body in built if body not in functions)
        elif of_class and name in _PROTOCOL:
            found.append(("", None, NOT_READABLE, _class_object_detail(name, member)))
        else:
            found.append(("", member, None, detail))
    return Walked(tuple(dict.fromkeys(found)), frozenset(), tuple(functions))


def declared_unions(
    workspace: Workspace, open_types: frozenset[str]
) -> dict[tuple[str, int], _Union]:
    """Each parameter whose written type is a union of two or more types, every one a type
    and none of `open_types` — the unknown type, or the root type every value is — either of
    which makes the list open, by (method, index). An implemented symbol's are its
    implementation's (ruling R29), or its stubs' union where it writes none (R30)."""
    found: dict[tuple[str, int], _Union] = {}
    written_types = written_parameter_types(workspace.query("method_declarations"))
    for (symbol, position), written in written_types.items():
        if written.get("symbol") not in (UNION_TYPE, TYPE_OF_TYPE):
            continue
        # Counted as written: `Iterable[int] | Iterable[str]` is a union of two members, one
        # class, as before the members carried their class-object mark.
        members = tuple(_union_members(written, of_class=False))
        if len(members) > 1 and all(
            is_type_descriptor(member) and member not in open_types for member, _ in members
        ):
            nullable = bool(read_class_object(written).get("nullable"))
            found[(symbol, position)] = (tuple(dict.fromkeys(members)), nullable)
    return found


def _union_members(written: Mapping[str, Any], *, of_class: bool) -> list[tuple[str, bool]]:
    """A written type's members, nested unions flattened, each with whether it is a class
    object: `type[A] | type[B | C]` is A, B and C, as classes."""
    symbol = written.get("symbol")
    held = [one for one in written.get("arguments") or [] if isinstance(one, Mapping)]
    if symbol == UNION_TYPE and held:
        return [found for one in held for found in _union_members(one, of_class=of_class)]
    if symbol == TYPE_OF_TYPE and len(held) == 1:
        return _union_members(held[0], of_class=True)
    return [(str(symbol), of_class)]


def _constructors(
    index: ValueIndex, site: Mapping[str, Any], owner: str, *, virtual: bool = False
) -> list[str]:
    """The constructor bodies a call of the class `owner` runs: its `<init>` by lookup
    order, as a construction of it is dispatched; `virtual`, of `owner` or any subclass, as
    the scanner writes `cls()` and a call of a value written `type[X]` (R37). A class whose
    constructor no code writes (a data class) or no one read is still constructed: its own
    `<init>`, as a call of the class by its name is written."""
    dispatch = index.dispatch
    kind = VIRTUAL if virtual else "special"
    construction = {**site, "owner": owner, "name": "<init>", "invoke_kind": kind}
    written = [] if dispatch is None else dispatch.candidates(construction)
    return [bare_descriptor(callee) for callee in written] or [
        method_descriptor(owner, "<init>", str(site["descriptor"]))
    ]


def _passed_detail(name: str, owner: str) -> str:
    """Why a call of what a stated call gives for a class constructs no object of it."""
    return (
        f"receiver of {name} is what a library call gives for the class {bare_descriptor(owner)}, "
        "which is not read, not the class itself"
    )


def _class_object_detail(name: str, owner: str) -> str:
    """Why a call syntax makes on a class object binds no method of the class (ruling R37):
    a subscript of a class makes a type; iterating a class runs its metaclass's method."""
    if name == "__getitem__":
        return (
            f"receiver of {name} is the class {owner} itself: a subscript of a class is a "
            "type form (`__class_getitem__`), and the class's own method runs only on an "
            "instance"
        )
    return (
        f"receiver of {name} is the class {owner} itself: iterating a class runs its "
        "metaclass's method, which is not read, not the class's own"
    )


def _reason(
    name: str,
    field: object,
    reason: str | None,
    parameter: tuple[str, int] | None,
    context: Context,
    made_by: str | None = None,
) -> tuple[str, str]:
    """The reason and the detail of a path that reached no type. `field` is the field the
    receiver is read from, where it is one, for the detail. A parameter no edge binds is
    `external` only where no call in the module names its method: a method that never
    returns normally has no body the edges reach, so a call of it binds nothing, and that is
    the code we have, not followed (`not_readable`)."""
    if reason == EXTERNAL and parameter is not None:
        method, position = parameter
        shown = bare_descriptor(method)
        if shown in context.never_return:
            return (
                NOT_READABLE,
                (
                    f"receiver of {name} is parameter {position} of {shown}, which never "
                    "returns normally, so no call of it reaches its body"
                ),
            )
        if shown in context.named:
            return (
                NOT_READABLE,
                (
                    f"receiver of {name} is parameter {position} of {shown}, which a call in "
                    "the module names, but no edge reaches its body"
                ),
            )
        if function_of(method) in context.handed_on:
            return (
                ESCAPES,
                (
                    f"receiver of {name} is parameter {position} of {shown}, "
                    "which the module hands on as a value"
                ),
            )
        return (
            EXTERNAL,
            (
                f"receiver of {name} is parameter {position} of {shown}, "
                "which nothing in the scanned code calls"
            ),
        )
    if reason == EXTERNAL and made_by is not None:
        return (
            EXTERNAL,
            (
                f"receiver of {name} is what the library call {made_by} returns, which no "
                "value model states"
            ),
        )
    if reason == EXTERNAL:
        return EXTERNAL, f"receiver of {name} comes from code outside the scanned module"
    if reason == NOT_READABLE and parameter is not None:
        method, position = parameter
        return (
            NOT_READABLE,
            (
                f"receiver of {name} is parameter {position} of {bare_descriptor(method)}, "
                "which a call fills with no argument that can be named (a default, a ** "
                "mapping, or a place the facts do not decide)"
            ),
        )
    if reason is not None:
        read = "" if field is None else f" reading {field}"
        return reason, f"receiver of {name} not followed{read}: the walk ended at {reason}"
    return NOT_READABLE, f"receiver of {name} is a value of no type the scanned code declares"


def _library_call(index: ValueIndex, name: str, made_by: tuple[str, int] | None) -> str | None:
    """The library call a `__call__`'s receiver path ended at, as `owner#name` (a decorator
    such as `click/decorators#pass_context`), for the detail; None for any other call, whose
    detail is as before."""
    row = None if made_by is None or name != _CALL else index.calls.sites.get(made_by)
    if row is None or row.get("owner") is None:
        return None
    return f"{row['owner']}{row['name']}"


def _escapes(name: str, method: str) -> Found:
    return (
        f"{method}@value",
        None,
        ESCAPES,
        (
            f"receiver of {name} may also come from callers of {bare_descriptor(method)}, "
            "which the module hands on as a value"
        ),
    )
