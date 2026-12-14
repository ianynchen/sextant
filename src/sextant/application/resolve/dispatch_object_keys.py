"""Resolves the key of the object a registration is made on."""

from collections.abc import Iterator, Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.values import CYCLE, RECEIVER, cached_value_index, producer_paths
from sextant.domain.symbols import bare_descriptor, descriptor_slots, parameter_types

# The constructor name D00 §5 normalises every language's to: a construction makes an object.
_CONSTRUCTOR = "<init>"
# A JVM descriptor slot naming a class or interface type (JVMS 4.3.2), the only kind a null
# check hands back an object of.
_REFERENCE = "L"
# A receive's `object` naming the receiver; anything else is `argN`.
_RECEIVER_OBJECT = "receiver"


class ObjectKeys:
    """Which channel object a call site acts on, as the call that made it (spec 2026-11-05 §3):
    `<caller>#<ordinal>` of each producer the object at a site's position (its receiver, or
    an argument a static helper is handed) reaches, None for each path that reaches none. Two
    sites act on one object exactly when they reach the same producer.

    The object is followed by the value walk's object reader (`values.producer_paths`,
    `which_object`: a call made ON the object does not make it another), through locals,
    parameters across callers, helper returns and fields (a field read answered by each write
    of that field, in its writer's frame). Where it ends is any call that makes an object: a
    construction (`<init>`, the module's or a library's), or a call whose body is not here
    (`ValueIndex.unscanned`, the unseen-object rule's producers: a library factory such as
    `Queues.newLinkedBlockingQueue()`, or a getter handing back an object we cannot follow
    further). A path ending anywhere else — a parameter nothing in the module calls, the
    object a container injects — is None: the object is not read.

    **A null check is not where an object is made.** A call the catalogs declare takes its
    value without handing it off (`not_hand_offs`, `value-models/compiler-null-checks.yml`:
    `Objects.requireNonNull`, a compiler's own null checks) and that returns a reference is
    followed on into its arguments of the type it returns, rather than ending at the call (a
    structural rule over the descriptor, never a model of one method). For a check returning
    its argument (`this.q = Objects.requireNonNull(q)`) that argument is the object. One entry
    returns null instead: the compiler's write of null into a spilled slot it read the value
    from (`nullOutSpilledVariable`, CP-59 finding 21). Followed into its argument, the walk
    comes back to that slot, a cycle adding no object, so it is never named as the object's
    maker either; it adds no object it was not already given. **Where every path past a null
    check ends at an object not read** (`this.q = Objects.requireNonNull(q)`, `q` a parameter
    a container fills), the check's own call is the key: every reference it hands back is the
    one object, so a put and a take through it still meet (final review, deferred minor).

    **A view is the object it views.** A call the catalog declares under `dispatch_views`
    (CP-59 finding 22: a read-only wrapper of a flow, a flow reading a channel) hands back
    another reference to the object at its declared position, so the walk continues into that
    position rather than ending at the call. Catalog data, so the walk names no library type. A null check no catalog declares (Guava's
    `Preconditions.checkNotNull`) still ends the walk: one queue becomes two keys, a missing
    hop.

    **A path that comes back to where it started adds no object** (`terms.CYCLE`): a field
    copied back into itself — a compiled closure copying its captured value into a fresh
    instance of its own class, a copy constructor — carries only the values the other paths reaching
    that field bring, so it is skipped rather than read as an object not read. Where every path
    is one, no object was read.

    **Stated bounds** (D01 `hops`, D02 §2m, spec 2026-11-05 §4 item 7), each over-linking:
    a field read is answered by every write of that field, so two instances of one class each
    holding its own queue in that field are one object; two objects one module helper makes
    (`newQueue()` called twice) are one; and two objects one library call site hands back are
    one.

    Cost (GUIDELINES §8.7): the resolve's one shared value index, one walk per site and
    position asked (and one more per null check passed through), each answer kept."""

    def __init__(self, workspace: Workspace, catalog: Catalog) -> None:
        self._index = cached_value_index(
            workspace,
            catalog.not_hand_offs,
            catalog.hand_off_effects,
            catalog.bean_models,
            catalog.value_annotations,
            returns_arguments=catalog.returns_arguments,
        )
        self._made = self._index.unscanned | frozenset(
            (built, _CONSTRUCTOR) for built in self._index.constructed
        )
        self._keys: dict[tuple[str, int, int | str], tuple[str | None, ...]] = {}
        # The catalog's declared views, by owner, name and parameter types: the position of
        # the object each hands back a view of.
        self._views: dict[tuple[str, str, str], int | str] = {
            (view["owner"], view["method"], parameter_types(view["descriptor"])): (
                RECEIVER
                if view["object"] == _RECEIVER_OBJECT
                else int(str(view["object"])[len("arg") :])
            )
            for view in catalog.dispatch_views
        }

    def of(self, site: Mapping[str, Any], slot: int | str = RECEIVER) -> tuple[str | None, ...]:
        """Each object at `slot` of `site` (its receiver by default) can be, once each, in the
        walk's order."""
        at = (str(site["caller"]), int(site["ordinal"]), slot)
        if at not in self._keys:
            self._keys[at] = tuple(dict.fromkeys(self._ends(site, slot, frozenset()))) or (None,)
        return self._keys[at]

    def _ends(
        self, site: Mapping[str, Any], slot: int | str, passed: frozenset[tuple[str, int]]
    ) -> Iterator[str | None]:
        for producer, _ in producer_paths(self._index, site, slot, self._made, which_object=True):
            if producer.reason == CYCLE:
                continue
            if producer.caller is None or producer.ordinal is None:
                yield None
                continue
            at = (producer.caller, producer.ordinal)
            if at in passed:
                # Back at a null check this walk passed through: a cycle, adding no object.
                continue
            made = self._index.sites.get(at)
            viewed = () if made is None else self._viewed(made)
            checked = () if made is None or viewed else self._checked_arguments(made)
            if made is None or not (viewed or checked):
                yield f"{producer.caller}#{producer.ordinal}"
                continue
            ends = [
                end
                for argument in viewed or checked
                for end in self._ends(made, argument, passed | {at})
            ]
            # A null check over an object read on no path (a parameter a container fills) is
            # still one object on every reference it hands back: its own call is the key.
            if checked and ends and all(end is None for end in ends):
                yield f"{producer.caller}#{producer.ordinal}"
                continue
            yield from ends

    def _viewed(self, site: Mapping[str, Any]) -> tuple[int | str, ...]:
        """The position of the object a declared view call hands back a view of (class
        docstring), or nothing for any other call."""
        recorded = site.get("descriptor")
        if recorded is None or site.get("owner") is None:
            return ()
        key = (str(site.get("owner")), str(site["name"]), parameter_types(str(recorded)))
        return (self._views[key],) if key in self._views else ()

    def _checked_arguments(self, site: Mapping[str, Any]) -> tuple[int | str, ...]:
        """The arguments a declared null check hands back (class docstring): where `site`
        calls a `not_hand_offs` owner or method and returns a reference, each argument whose
        declared type is the type it returns. Empty for any other call."""
        if site.get("owner") is None:
            return ()
        owner, descriptor = str(site.get("owner")), site.get("descriptor")
        declared = self._index.not_hand_offs
        if descriptor is None or (
            owner not in declared and owner + str(site["name"]) not in declared
        ):
            return ()
        slots, returned = descriptor_slots(str(descriptor))
        if not returned.startswith(_REFERENCE):
            return ()
        return tuple(index for index, slot in enumerate(slots) if slot == returned)


class _Declarations:
    """The module's declared methods, read once per resolve: each bare symbol's own symbol
    as the fact wrote it, signature and modifiers, and each bare type's methods, bare."""

    def __init__(self, workspace: Workspace) -> None:
        self.symbols: dict[str, str] = {}
        self.signatures: dict[str, dict[str, Any] | None] = {}
        self.modifiers: dict[str, dict[str, Any] | None] = {}
        self.by_type: dict[str, list[str]] = {}
        for row in workspace.query("method_declarations"):
            bare = bare_descriptor(str(row["symbol"]))
            self.symbols[bare] = str(row["symbol"])
            self.signatures[bare] = row["signature"]  # type: ignore[assignment]
            self.modifiers[bare] = row["modifiers"]  # type: ignore[assignment]
            if row["enclosing"] is not None:
                self.by_type.setdefault(bare_descriptor(str(row["enclosing"])), []).append(bare)


def _declarations(workspace: Workspace) -> _Declarations:
    return _Declarations(workspace)
