"""Which method a call site can actually run — the JVM's own dispatch rule,
mirrored rather than approximated (DR-6).

**One rule, one place, because there is already going to be a second.**
[M04](docs/components/M04-resolver.md) §4 designs a `dispatch`/`dispatch_site`
pair with rapid type analysis narrowing candidates to types the program
constructs; none of it is built, and `docs/open-issues.md` OI-16 records that
the day it lands there will be two answers to one question. `G3` answered it
inline for `return_flows`; `G4` needs the identical answer for `call_edges`.
Deriving it twice would have made OI-16 a three-way disagreement, so the rule
moved here and both passes read it. This module is a MOVE of `return_flow`'s
own resolution, not a new rule: its behaviour, its comments and the two guards
that pin it are the ones `G3` shipped.

## The rule

The caller-to-callee join is **arithmetic, not a lookup** (`domain/symbols
.method_descriptor`): a `call_site` carries owner, name and JVM descriptor, and
a method's own symbol is that owner and name with the first four bytes of the
SHA-256 of the descriptor. So asking what one site calls costs a hash, and a
callee outside the workspace produces a descriptor that matches nothing rather
than an error.

- `invokestatic` and `invokespecial` name the method that runs, exactly. A
  private call, a `super.` call and a constructor have no virtual dispatch, so
  no implementation of anything is a candidate for them. A static method is
  HIDDEN by a subclass's, never overridden.
- `invokevirtual` and `invokeinterface` dispatch on the receiver's runtime
  class, so the candidates are the declared method **where it has a body** plus
  every in-module override of it. One candidate is `resolved`; several are
  `narrowed`, all listed, none picked — the roadmap's own rule for 2Q, and the
  same refusal the extractor already applies to a merged value.
- `invokedynamic` names no callee at all in its target: the target is the
  BOOTSTRAP factory, and the body the site creates is `call_site.implementation`
  (capability 9.17). What each reader does with that differs, so it is not
  decided here — `return_flow` excludes such sites whole, `call_edges` follows
  the implementation. Both need the constant, which is why it lives here.

## Where a candidate set stops

A call whose callee this workspace never scanned yields no candidate. That is
the third-party boundary as ruled: a mapper, a repository, a driver, anything
in the JDK — the call IS the terminal, and a candidate claiming to know its
body would be the cardinal sin. Measured on `macrozheng/mall`'s `mall-admin`,
it is also the common case.

A candidate is kept only where the workspace read its BODY, and "read its body"
is asked as "did the extractor emit a `method_return` fact for it": an abstract
or interface declaration is a scanned symbol with no returns, and every
analysable body has at least one return instruction, `void` included. That is
what lets a reader count candidates and get the dispatch tier right, and what
makes an in-module interface with no implementation — a data-access declaration
whose implementation the framework generates — correctly terminal.

## Termination

The one walk that could not terminate is the hierarchy descent, which keeps a
visited set. Valid bytecode cannot describe a cycle of types, and that is
exactly why an unbounded walk here would be a hang triggered by a file nobody
wrote by hand.
"""

import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.call_rules import CallRules, lookup_of, rules_of
from sextant.domain.facts import Lookup
from sextant.domain.symbols import (
    bare_descriptor,
    member_name,
    method_descriptor,
    method_name,
    names_a_package,
    owner_of,
)

# D00 §5's dispatch forms, as the extractor spells them (`CallTargets.invokeKind`).
# The two that dispatch on the receiver's RUNTIME class are the two that admit
# an override; the rest name what runs.
VIRTUAL_DISPATCH = frozenset({"virtual", "interface"})
# `invokedynamic`. Its target names the bootstrap factory rather than a callee,
# so every reader has to decide what to do with it and none of them can take
# the target at face value — see the module docstring.
# The one invoke kind whose owner the facts may leave to the resolver (D00 §5).
VIRTUAL = "virtual"
# A call that names the class whose method runs: no override.
STATIC = "static"
SPECIAL = "special"
DYNAMIC = "dynamic"
# What a call site's facts name its object by. A call on the method's own object has none.
_RECEIVERS = ("receiver", "receiver_parameter", "receiver_field")
# `G-52`: a throw site is call-site-shaped but dispatches to NO method — its target is
# the thrown exception TYPE and it carries no `name` and no `descriptor` (D00 §5). Every
# place that builds a method descriptor from a site, or asks dispatch to resolve one, has
# to say so: `str(None)` is `"None"`, and a published symbol reading
# `com/acme/OrderNotFound#None(sig_…)` is a method nobody wrote, matched by
# nothing, rendered into the document as an arrow labelled `None`.
THROW = "throw"
# Names that are never inherited, so an ancestor walk for one is always wrong (JLS 8.8).
NOT_INHERITED = frozenset({"<init>", "<clinit>"})
# Where every class and interface lookup ends (JVMS 5.4.3.3, 5.4.3.4). A wire name of the
# platform, recorded in the two language-confinement tests.
JAVA_OBJECT = "java/lang/Object#"
# The `c3` rule's own root (spec 2026-11-06 §3b): Python's `object`, which every class has
# and the scanner does not write as a parent. A complete C3 order ends at it. A wire name of
# that language, recorded as a confinement exception (ARCHITECTURE §10).
_C3_ROOT = "builtins/object#"
# Where a C3 order stops for a parent that was not read, tagged with the type whose parents
# were not read (spec §3b: "an unread parent ends the order with `external`").
type _Unread = tuple[str]
type _Linear = list[str | _Unread]


@dataclass(frozen=True)
class Dispatch:
    """Everything needed to answer "which method can this site run", read once
    per pass rather than per call site.

    `bodies` maps a BARE method descriptor to the module-prefixed symbols of
    every method the workspace read a body for under it, in symbol order
    (NFR-1). `declared` is every declared method symbol, bare. `subtypes` maps
    a bare TYPE descriptor to its transitive in-module descendants, sorted.
    """

    bodies: dict[str, list[str]]
    declared: set[str]
    subtypes: dict[str, list[str]]
    # F3 §4.2. `ancestors` maps a bare type to its direct supertypes in JVMS 5.4.3.3's
    # SEARCH ORDER — superclass first, then each declared interface — each carrying the
    # kind and whether this workspace read it. `scanned` is every type whose own class
    # file was read, which is what separates "external boundary" from "unresolved".
    ancestors: dict[str, list[tuple[str, str, bool]]]
    scanned: set[str]
    # The delivery register's `DefaultImpls` item. A bare INTERFACE-method descriptor to
    # the module-prefixed symbols of the static bodies a compiler-emitted holder
    # (`<Iface>$DefaultImpls`) carries for it — read only where `bodies` holds nothing
    # for that method, see `candidates`. Defaulted so a `Dispatch` built by hand
    # carries none.
    default_bodies: dict[str, list[str]] = field(default_factory=dict)
    # How a method is looked up (D00 §5 `module.lookup`): the JVM's own order, or C3 for a
    # Python module. One analysis is one module, so one rule. Defaulted, so a `Dispatch`
    # built by hand keeps the JVM's.
    lookup: Lookup = "jvm"
    # The Python classes whose written parents stop early (`SymbolFact.parents_unread`):
    # their C3 order ends where the parent not read would come in.
    parents_unread: frozenset[str] = frozenset()
    # The files of the module's own code, each as the type its names are members of.
    own_modules: frozenset[str] = frozenset()
    # The library types known by a `type_header` alone (D00 §5): their parents are read,
    # so C3 places them, and their methods are not, so a lookup ends at one.
    headers: frozenset[str] = frozenset()
    # A library type whose header read its class body, to the names of the functions it
    # defines (`type_header.methods`): a name it does not define is looked up past it, up
    # its parents, as a module class's order is (fix round 2). A header with no body read is
    # absent: what it defines is not known.
    header_names: dict[str, frozenset[str]] = field(default_factory=dict)
    # The headers of the platform's own types (`Iterator`, `dict`): their methods are read as
    # signatures, never as code, so a call through one ends there (`candidates`).
    platform: frozenset[str] = frozenset()
    # A bare type to the names of the methods it declares, every overload one name: `heirs`'
    # question, built once from `declared` with the `Dispatch` rather than by scanning every
    # declared symbol per type per call (GUIDELINES §8.7). Derived, so a `Dispatch` built by
    # hand carries the same answer.
    declared_names: dict[str, set[str]] = field(init=False, repr=False, compare=False)
    # Each type's C3 linearization, worked out once (`_linear`).
    _linears: dict[str, "_Linear | None"] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    # `next_owners`' answers, by the writer's class, the method's name and its descriptor.
    _nexts: dict[tuple[str, str, str], tuple[str, ...]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    # `_beside`'s answers.
    _besides: dict[tuple[str, str, str], tuple[str, ...]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        names: dict[str, set[str]] = defaultdict(set)
        for symbol in self.declared:
            owner = owner_of(symbol)
            if owner is not None:
                names[owner].add(method_name(symbol))
        object.__setattr__(self, "declared_names", dict(names))

    @property
    def rules(self) -> CallRules:
        """What the module's language lets a call do, from its lookup rule."""
        return rules_of(self.lookup)

    def resolve(self, owner: str, name: str, descriptor: str) -> tuple[str | None, str | None]:
        """Which type declares the method a site names, and — where none does — the
        first type the search could not read (JVMS 5.4.3.3). A declaring type means the
        body is in the workspace, so the second part is None. With no declaring type and
        no unread type, the search read everything it reached and found no declaration.

        **The defect this replaces.** The old rule asked whether the OWNER declared the
        method and answered `[]` otherwise, which is the same answer a genuinely
        third-party call gets. For a method the module declares one hop up, that is
        false: the body is in the workspace. It is 131 call sites in
        `spring-petclinic-rest`, and `Owner#setId` — `setId` on `BaseEntity` — is the
        whole shape.

        **The order is the specification, and a breadth-first walk is not it.** 5.4.3.3
        searches the class, then the ENTIRE superclass chain, and only then the
        superinterfaces. A frontier seeded with every direct supertype at once answers
        from a depth-1 interface while a depth-2 superclass holds the body — measured on
        `A extends B implements I`, `B extends C`, both `C` and `I` declaring the
        method: it returned `I`, where the JVM runs `C`'s. Worse, `candidates` then
        found no body under `I` and returned empty, which is this item's own defect
        recreated one level deeper, with `reason` claiming `inherited` beside a
        declaring class that declares nothing.

        The two arms are therefore walked separately and in order.
        """
        return self._search(owner, name, descriptor)

    def heirs(self, owner: str, name: str) -> list[str]:
        """The types a call naming `name` through them runs `owner`'s method for (JVMS
        5.4.3.3): every subtype of `owner` — through library types the workspace has headers
        for as well — that neither declares a method of that name itself nor inherits one
        from a type the workspace read between it and `owner`. javac writes the class a call
        is made through, so `this.newReceiveBuilder()` in a subclass names the subclass, and
        the method it runs is still `owner`'s.

        By NAME, every overload: a module type declaring any overload of `name` is read as
        answering the call with its own body. That can lose a match, never invent one.
        Sorted (NFR-1)."""
        below = self.subtypes.get(owner, [])
        if not below:
            return []
        between = set(below)
        declaring = {type_ for type_ in between if name in self.declared_names.get(type_, ())}
        found: list[str] = []
        for heir in below:
            path: set[str] = set()
            pending = [heir]
            while pending:
                current = pending.pop()
                if current in path or current not in between:
                    continue
                path.add(current)
                pending.extend(ancestor for ancestor, _, _ in self.ancestors.get(current, ()))
            if not path & declaring:
                found.append(heir)
        return found

    def boundary(self, owner: str, name: str, descriptor: str) -> str | None:
        """Where `resolve`'s search LEFT the workspace: the first type, in JVMS 5.4.3.3's
        order, that it reached and could not read — the owner itself, else the first
        unread class on the superclass chain, else the first unread superinterface. None
        wherever the search found a declaration or read everything it reached,
        the platform's root type included.

        `resolve` carries the same answer as its second part. A reader whose catalog
        states what one particular jar type does with the call (a framework template
        calling a subclass method) needs to know WHICH unread type. One search answers
        both, so the two can never disagree about the order."""
        return self._search(owner, name, descriptor)[1]

    def _search(self, owner: str, name: str, descriptor: str) -> tuple[str | None, str | None]:
        """`resolve`'s answer, and `boundary`'s beside it: the first type in `owner`'s
        lookup order that declares the method, else the type the order left the
        workspace at."""
        if method_descriptor(owner, name, descriptor) in self.declared:
            return owner, None
        if self.rules.c3_order and owner not in self.scanned and self._passes(owner, name):
            # A library type known by its header that does not define the function (`CharField`
            # has no `clean`): the lookup goes on up its own order (fix round 2).
            return self._c3_search((self._linear(owner, set()) or [])[1:], name, descriptor)
        if owner not in self.scanned:
            # Never read this type at all. The genuine third-party boundary: the call IS
            # the terminal, and nothing further is knowable from this workspace.
            return None, owner
        if not self.rules.c3_order and name in NOT_INHERITED:
            # A constructor is not inherited (JLS 8.8), so walking ancestors for one
            # could only ever produce a wrong answer. No corpus has yet contained a call
            # that would, which is why this is stated rather than discovered later.
            # Python's `__init__` IS inherited, so the `c3` order is walked for it.
            return None, None
        order, end = self._order(owner)
        for type_ in order[1:]:
            # An unread type is a position in the order, never a declaration. The JVM's
            # root type is asked whether it is read or not, as it always was.
            if (type_ in self.scanned or type_ == JAVA_OBJECT) and method_descriptor(
                type_, name, descriptor
            ) in self.declared:
                return type_, None
        # We know MORE than "external" where `end` is set: the body is inherited from
        # something we did not open, and `type_hierarchy` names which type that is.
        return None, end

    def _passes(self, type_: str, name: str) -> bool:
        """Whether a lookup of `name` goes on past `type_`, a library type known by its
        header: its body was read and defines no function of that name."""
        names = self.header_names.get(type_)
        return names is not None and name not in names

    def _c3_search(
        self, order: _Linear, name: str, descriptor: str
    ) -> tuple[str | None, str | None]:
        """`_search` on `order`, a part of a C3 order: the first type that declares the method (a
        library type whose bodies were read among them), a library type its header says does not
        define it read past (`_passes`); else the type the order left the workspace at, None
        where it read every type to `object`."""
        for type_ in order:
            if not isinstance(type_, str):
                return None, type_[0]
            # A library type whose functions' bodies were read declares them as a module
            # class does (`super().dispatch(...)`'s body).
            if method_descriptor(type_, name, descriptor) in self.declared:
                return type_, None
            if type_ not in self.scanned and not self._passes(type_, name):
                return None, type_
        if _C3_ROOT not in self.scanned:
            return None, _C3_ROOT
        if method_descriptor(_C3_ROOT, name, descriptor) in self.declared:
            return _C3_ROOT, None
        return None, None

    @property
    def root(self) -> str:
        """The type every type is, at the end of every lookup order of this module's rule."""
        return _C3_ROOT if self.rules.c3_order else JAVA_OBJECT

    def lookup_order(self, owner: str) -> list[str]:
        """The types a method is searched on for `owner`, in order, `owner` first: the
        JVM's order for a `jvm` module, C3 for a `c3` one. It ends early where a type in
        it was not read, and `boundary` names that type."""
        return self._order(owner)[0]

    def order_boundary(self, owner: str) -> str | None:
        """Where `owner`'s lookup order left the workspace, the root type aside: the first
        type in it that was not read, or None where every type it reached was read. What such
        a type declares or writes is not known."""
        end = self._order(owner)[1]
        return None if end == self.root else end

    def in_one_line(self, types: list[str]) -> bool:
        """Whether one of `types` is a parent of all the others, as one type alone is."""
        return any(
            all(one == top or one in self.subtypes.get(top, ()) for one in types) for top in types
        )

    def order_through_headers(self, owner: str) -> tuple[list[str], str | None]:
        """`owner`'s C3 order with the types known by a header placed too (their parents are
        read), `owner` first and the root type left out, and the first type whose parents
        were not read (None where every one was). Which of them had their methods read is
        the caller's question."""
        linear = self._linear(owner, set())
        if linear is None:
            return [owner], None
        order: list[str] = []
        for type_ in linear:
            if not isinstance(type_, str):
                return order, type_[0]
            order.append(type_)
        return order, None

    def ends_at_value(self, unread: str | None) -> bool:
        """Whether a lookup order that ends at `unread` ends at a value: a class with a parent
        written as one (`Base = make()`), or a name of the module's own code that is no class
        of it (`db.Model`, `db` an object). What the value holds may be a class of the module,
        so what a call past it runs is not known; past a library's class, the call leaves."""
        return unread is not None and (
            unread in self.parents_unread
            or (unread not in self.scanned and f"{unread.rpartition('/')[0]}#" in self.own_modules)
        )

    def order_past_unread(self, owner: str) -> list[str]:
        """`order_through_headers`'s order continued past each type whose parents were not
        read, as if it had none: the read types' own C3 order, where the true order may place
        that type's unknown parents between them."""
        return self._linear_past(owner, set()) or [owner]

    def _linear_past(self, type_: str, visiting: set[str]) -> list[str] | None:
        """`_linear` with no `_Unread` mark: a type whose parents were not read has none."""
        if type_ in visiting:
            return None
        if type_ not in self.scanned and type_ not in self.headers:
            return [type_]
        visiting.add(type_)
        parents: _Linear = [str(ancestor) for ancestor, _, _ in self.ancestors.get(type_, ())]
        lists: list[_Linear] = []
        for parent in parents:
            found = self._linear_past(str(parent), visiting)
            if found is None:
                visiting.discard(type_)
                return None
            lists.append(list(found))
        lists.append(list(parents))
        visiting.discard(type_)
        merged = _merge(lists)
        return None if merged is None else [type_, *(str(one) for one in merged)]

    def _order(self, owner: str) -> tuple[list[str], str | None]:
        """`lookup_order`, and the type the order left the workspace at (None where it
        read every type it reached)."""
        if self.rules.c3_order:
            return self._c3_order(owner)
        return self._jvm_order(owner)

    def _jvm_order(self, owner: str) -> tuple[list[str], str | None]:
        """JVMS 5.4.3.3. The class, then the superclass chain to exhaustion, then the
        superinterfaces, then the platform's root type.

        **The order is the specification, and a breadth-first walk is not it.** 5.4.3.3
        searches the class, then the ENTIRE superclass chain, and only then the
        superinterfaces. A frontier seeded with every direct supertype at once answers
        from a depth-1 interface while a depth-2 superclass holds the body — measured on
        `A extends B implements I`, `B extends C`, both `C` and `I` declaring the
        method: it returned `I`, where the JVM runs `C`'s. So the two arms are walked
        separately and in order."""
        # Step 2: the superclass chain, to exhaustion, before any interface. An unread
        # superclass ends the chain: its own parents are not known.
        chain: list[str] = []
        unread_parent: list[str] = []
        current: str | None = owner
        seen: set[str] = set()
        while current is not None and current not in seen:
            seen.add(current)
            chain.append(current)
            parent = next(
                (a for a, kind, _ in self.ancestors.get(current, ()) if kind == "extends"),
                None,
            )
            if parent is None:
                break
            if parent not in self.scanned:
                unread_parent.append(parent)
                break
            current = parent
        order = chain + unread_parent

        # Step 3: the superinterfaces of the class and of every superclass on that
        # chain, breadth-first — which is the right shape HERE, because interfaces form
        # a lattice rather than a chain and the JVM has no total order over them either.
        frontier = [
            ancestor
            for link in chain
            for ancestor, kind, _ in self.ancestors.get(link, ())
            if kind == "implements"
        ]
        visited: set[str] = set()
        while frontier:
            interface = frontier.pop(0)
            if interface in visited:
                continue
            visited.add(interface)
            order.append(interface)
            if interface in self.scanned:
                frontier.extend(a for a, _kind, _ in self.ancestors.get(interface, ()))

        # Last place, for a class (JVMS 5.4.3.3) and for an interface (5.4.3.4) alike:
        # the platform's root type, where every type the search reached was read. The
        # extractor writes no superclass fact for it, so no chain above reached it.
        # Read, it answers; unread, it is the type the search left at.
        if all(type_ in self.scanned for type_ in order[1:]) and JAVA_OBJECT not in order:
            order.append(JAVA_OBJECT)
        end = next((type_ for type_ in order[1:] if type_ not in self.scanned), None)
        return order, end

    def _c3_order(self, owner: str) -> tuple[list[str], str | None]:
        """Python's method resolution order: C3 linearization over the written parents,
        in written order, then `object`. A parent not read ends the order, and the type
        it ends at is the boundary. A hierarchy C3 cannot order (Python refuses to make
        such a class) has only the class itself in its order, and no boundary: the
        lookup is `not_readable`."""
        linear = self._linear(owner, set())
        if linear is None:
            return [owner], None
        order: list[str] = []
        for type_ in linear:
            if not isinstance(type_, str):
                return order, type_[0]
            order.append(type_)
            if type_ != owner and type_ not in self.scanned:
                # A type whose methods were not read (a library's, known by its header
                # alone): what it declares is not known, so the lookup ends at it.
                return order, type_
        if owner != _C3_ROOT:
            order.append(_C3_ROOT)
        return order, None if _C3_ROOT in self.scanned else _C3_ROOT

    def _linear(self, type_: str, visiting: set[str]) -> "_Linear | None":
        """`type_`'s C3 linearization without `object`, ending in an `_Unread` mark where
        its order is not known past that point; None where C3 has no answer."""
        if type_ in self._linears:
            return self._linears[type_]
        if type_ in visiting:
            return None
        if type_ not in self.scanned and type_ not in self.headers:
            # Its parents were never read: neither its own facts nor a header.
            return [type_, (type_,)]
        visiting.add(type_)
        parents: _Linear = [ancestor for ancestor, _, _ in self.ancestors.get(type_, ())]
        lists: list[_Linear] = []
        for parent in parents:
            found = self._linear(str(parent), visiting)
            if found is None:
                visiting.discard(type_)
                self._linears[type_] = None
                return None
            lists.append(list(found))
        if type_ in self.parents_unread:
            parents.append((type_,))
        lists.append(list(parents))
        visiting.discard(type_)
        merged = _merge(lists)
        result = None if merged is None else [type_, *merged]
        self._linears[type_] = result
        return result

    def candidates(self, site: dict[str, object]) -> list[str]:
        """Every method `site` can run and whose body this workspace read, as
        the module-prefixed symbols `method_return` spells them, in a fixed
        order.

        Empty is an ANSWER and the common one: the third-party boundary, or an
        in-module declaration nothing in this module implements. Neither is a
        failure to resolve — the call IS the terminal, and nothing further is
        knowable from this workspace.

        A `dynamic` site is not asked this question: its target names a
        bootstrap factory, so composing a descriptor from it would look up a
        method nobody calls. Callers handle that form themselves.
        """
        if site["owner"] is None:
            # A call whose owner the facts leave to the resolver (D00 §5) names no type to
            # look the method up on until it is bound (`resolve/passes/receiver_binding.py`), and a
            # bound reader asks again with the bound owner in its place.
            return []
        name, descriptor = str(site["name"]), str(site["descriptor"])
        owner = bare_descriptor(str(site["owner"]))
        if self._on_next_class(site, owner):
            return [
                body
                for one in self.next_owners(site)
                for body in self.candidates({**site, "owner": one, "caller": None})
            ]
        # The DECLARING type, not the named one (F3 §4.2). `Owner#setId` names `Owner`
        # and is declared on `BaseEntity`; asking only about the named owner returned
        # nothing and read as a third-party boundary.
        declaring, _ = self.resolve(owner, name, descriptor)
        if declaring is None:
            if self.rules.c3_order and owner in self.scanned and site["invoke_kind"] == VIRTUAL:
                # `self.run()` in a class that takes `run` from a library: a class below it may
                # write its own.
                return list(self._beside(owner, name, descriptor))
            return []
        declared_method = method_descriptor(declaring, name, descriptor)
        found = list(self.bodies.get(declared_method, ()))
        if not found:
            # The register's `DefaultImpls` item: an interface method with no body of
            # its own whose body the workspace DID read — in the `<Iface>$DefaultImpls`
            # holder its compiler emits, where the scanner marked it `bridge_of: "<name>"`
            # beside the holder's `implements_default_of`. Without this the site read as
            # the third-party boundary about a body sitting in the module. ONLY where the
            # interface holds no body, and that is a measurement, not caution: that
            # compiler's 2.2.0 default mode (`-jvm-default=enable`) emits BOTH a JVM
            # default method on the interface and a `@Deprecated` holder stub that calls
            # back into it, so joining the holder unconditionally would turn every call
            # to such an interface's default method from one candidate to two —
            # `resolved` to `narrowed` — on every module built with a current compiler.
            # Under `-jvm-default=disable` (2.4.10, measured) the interface method is
            # abstract and the holder has the body, which is the case this reaches.
            found = list(self.default_bodies.get(declared_method, ()))
        if site["invoke_kind"] not in VIRTUAL_DISPATCH:
            return found
        if owner in self.platform:
            # Any code can hand out an object of a platform type (`tuple.__iter__` gives an
            # `Iterator`), so the module's own overrides are no list of what may run. A JVM
            # platform type has no declaration here, and its call ended above (OI-17).
            return found
        for subtype in self.subtypes.get(owner, ()):
            for override in self.bodies.get(method_descriptor(subtype, name, descriptor), ()):
                if override not in found:
                    found.append(override)
        if self.rules.c3_order:
            found.extend(one for one in self._beside(owner, name, descriptor) if one not in found)
        return found

    def _on_next_class(self, site: Mapping[str, object], owner: str) -> bool:
        """Whether `site` is a `super().m()`: a `special` call on the method's own object, naming
        the first parent of the class that writes it. `Base.m(self)` names the method it runs
        (`implementation`)."""
        if (
            not self.rules.c3_order
            or site["invoke_kind"] != SPECIAL
            or site.get("caller") is None
            or site.get("implementation") is not None
            or any(site.get(key) is not None for key in _RECEIVERS)
        ):
            return False
        writer = owner_of(bare_descriptor(str(site["caller"])))
        if writer is None or (writer not in self.scanned and writer not in self.headers):
            return False
        parents = self.ancestors.get(writer)
        return owner == (parents[0][0] if parents else _C3_ROOT)

    def next_owners(self, site: Mapping[str, object]) -> list[str]:
        """The classes a call runs a method of, by what its facts name: its owner. A `super().m()`
        runs the next class after the writer's in the order of the object's own class, which is
        the writer's or one below it: in `class Both(Mixin, Base)`, `Mixin`'s runs `Base`'s."""
        owner = bare_descriptor(str(site["owner"]))
        if not self._on_next_class(site, owner):
            return [owner]
        writer = str(owner_of(bare_descriptor(str(site["caller"]))))
        key = (writer, str(site["name"]), str(site["descriptor"]))
        if key not in self._nexts:
            named = self._next(writer, writer, *key[1:])
            found, unread = self.resolve(owner, *key[1:])
            # The parent the facts name stands for the class it takes the method from.
            own = owner if named is None or named == (found or unread) else named
            below = (self._next(one, writer, *key[1:]) for one in self.subtypes.get(writer, ()))
            others = dict.fromkeys(one for one in below if one is not None and one != named)
            self._nexts[key] = (own, *others)
        return list(self._nexts[key])

    def _next(self, type_: str, writer: str, name: str, descriptor: str) -> str | None:
        """The class `super().name` written in `writer` finds the method on for a `type_`; the
        one the order left the workspace at where no class before it has the method."""
        linear = self._linear(type_, set())
        if linear is None or writer not in linear:
            return None
        found, unread = self._c3_search(linear[linear.index(writer) + 1 :], name, descriptor)
        return found or unread

    def _beside(self, owner: str, name: str, descriptor: str) -> tuple[str, ...]:
        """The bodies a class below `owner` takes from a parent that is not below it: in `class
        Both(Mixin, Base)`, a call through `Base` runs `Mixin`'s method on a `Both`. Never a
        constructor: a class takes its own arguments there, so what `kind: type[Base]` is called
        with says nothing of what the constructor of a parent beside `Base` is given."""
        if name in NOT_INHERITED:
            return ()
        key = (owner, name, descriptor)
        if key not in self._besides:
            below = self.subtypes.get(owner, ())
            types = (self.resolve(one, name, descriptor)[0] for one in below)
            declaring = dict.fromkeys(one for one in types if one is not None)
            self._besides[key] = tuple(
                body
                for one in declaring
                for body in self.bodies.get(method_descriptor(one, name, descriptor), ())
            )
        return self._besides[key]


def dispatch_of(workspace: Workspace) -> Dispatch:
    """Reads the three indices once. Every one of them is a compiler fact —
    there is no framework knowledge in a call site, so nothing here gates on a
    capability or reads a catalog. The lookup rule is the module fact's own."""
    ancestors, scanned = ancestry_of(workspace)
    bodies = _bodies_by_descriptor(workspace)
    headers = [str(row["symbol"]) for row in workspace.query("type_headers")]
    return Dispatch(
        bodies=bodies,
        declared=_declared(workspace),
        subtypes=_subtypes(workspace),
        ancestors=ancestors,
        scanned=scanned,
        default_bodies=_default_bodies(workspace, bodies),
        lookup=lookup_of(workspace),
        parents_unread=frozenset(
            bare_descriptor(str(row["symbol"])) for row in workspace.query("parents_unread")
        ),
        own_modules=_own_modules(workspace),
        headers=frozenset(bare_descriptor(symbol) for symbol in headers),
        platform=frozenset(bare_descriptor(s) for s in headers if not names_a_package(s)),
        header_names=_header_names(workspace),
    )


def _own_modules(workspace: Workspace) -> frozenset[str]:
    modules = {str(row["symbol"]) for row in workspace.query("module_types")}
    own = modules.intersection(str(row["symbol"]) for row in workspace.query("own_types"))
    return frozenset(bare_descriptor(symbol) for symbol in own)


def _header_names(workspace: Workspace) -> dict[str, frozenset[str]]:
    """Each library type whose header read its body, to the names it defines: its functions,
    and each name its class body writes, which the header document writes as `Owner#name.`
    (`run = fast`, typeshed's `Logger.fatal = critical`: the attribute holds a function the
    header's `methods` does not list, review 2), as `returns._listed` stops at it."""
    found: dict[str, set[str]] = {}
    for row in workspace.query("type_header_bodies"):
        listed = row["methods"]
        listed = json.loads(listed) if isinstance(listed, str) else listed
        if isinstance(listed, list):
            found[bare_descriptor(str(row["symbol"]))] = {
                str(entry.get("name")) for entry in listed if isinstance(entry, dict)
            }
    if found:
        for row in workspace.query("declared_symbols"):
            bare = bare_descriptor(str(row["symbol"]))
            owner = owner_of(bare) if bare.endswith(".") and not bare.endswith(").") else None
            if owner in found:
                found[owner].add(member_name(bare))
    return {owner: frozenset(names) for owner, names in found.items()}


def _merge(lists: list[_Linear]) -> _Linear | None:
    """C3's merge: take the first head, in list order, that is in no list's tail. An
    `_Unread` mark stands for parents not known, which may hold any type, so a head is
    taken past one only where the order is certain without them: the head is in that
    list, or another list puts it before that list's head (a consistent order cannot
    then have it among the unknown parents). Where it is not certain, the merge ends
    with the mark. None where no head can be taken: C3 has no order."""
    merged: _Linear = []
    lists = [one for one in lists if one]
    while lists:
        for candidate in (one[0] for one in lists):
            if not isinstance(candidate, str):
                return [*merged, candidate]
            if any(candidate in one[1:] for one in lists):
                continue
            unknown = next((one for one in lists if not _certain(candidate, one, lists)), None)
            if unknown is not None:
                return [*merged, next(m for m in unknown if not isinstance(m, str))]
            break
        else:
            return None
        merged.append(candidate)
        lists = [[m for m in one if m != candidate] for one in lists]
        lists = [one for one in lists if one]
    return merged


def _certain(candidate: str, one: _Linear, lists: list[_Linear]) -> bool:
    if all(isinstance(m, str) for m in one) or candidate in one:
        return True
    head = one[0]
    return isinstance(head, str) and any(
        candidate in other and head in other and other.index(candidate) < other.index(head)
        for other in lists
    )


# A method as a holder body is matched to its interface method, and as
# `engines/supertype_dispatch` selects a member: the name and the erased parameter
# symbols, in order, in the SCIP form the facts carry.
type Selector = tuple[str, tuple[str, ...]]


def selector_of(name: str, signature: object, *, drop: int = 0) -> Selector:
    """`name` plus the erased symbol of every parameter from `drop` on, bare.

    `erased_symbol` — the DESCRIPTOR's own answer — before `type.symbol`, for the
    reason `supertype_dispatch._members` gives: a generic parameter's `type` names a
    bare type variable, which is scoped to its own declaration and matches nothing.

    `signature` arrives DECODED (a dict) from `method_declarations`, whose JSON columns the
    storage parses once per resolve, and as TEXT from `default_bodies`, which it does not;
    both are accepted here rather than one caller re-encoding what the other decoded.
    """
    if signature is None:
        parsed: dict[str, Any] = {}
    elif isinstance(signature, dict):
        parsed = signature
    else:
        parsed = json.loads(str(signature))
    declared: list[dict[str, Any]] = list(parsed.get("parameters") or [])
    parameters = tuple(
        bare_descriptor(
            str(parameter.get("erased_symbol") or (parameter.get("type") or {}).get("symbol", ""))
        )
        for parameter in declared[drop:]
    )
    return (name, parameters)


def _default_bodies(workspace: Workspace, bodies: dict[str, list[str]]) -> dict[str, list[str]]:
    """Bare interface-method descriptor to the module-prefixed holder bodies that stand
    for it, in symbol order (NFR-1) — the register's `DefaultImpls` item.

    A holder body's own descriptor carries the interface instance at slot 0, so its
    `sig_…` cannot be rewritten into the interface method's: the join is by SELECTOR —
    the name the scanner recorded in `bridge_of`, and the body's erased parameter
    symbols with slot 0 dropped — against the interface's own declared methods, the way
    `supertype_dispatch._members` keys a member. A body is admitted only where the
    workspace read it (`bodies` holds its own descriptor), the same rule every other
    candidate meets; a holder whose interface declares no matching method contributes
    nothing rather than a guess.
    """
    holder_bodies = workspace.query("default_bodies")
    if not holder_bodies:
        # A module with no holder — the common case — skips the pass over
        # `method_declarations` below.
        return {}
    declared_by_type: dict[str, dict[Selector, str]] = defaultdict(dict)
    for row in workspace.query("method_declarations"):
        if row["enclosing"] is None:
            continue
        symbol = str(row["symbol"])
        selector = selector_of(method_name(bare_descriptor(symbol)), row["signature"])
        declared_by_type[bare_descriptor(str(row["enclosing"]))][selector] = bare_descriptor(symbol)
    result: dict[str, list[str]] = defaultdict(list)
    for row in holder_bodies:
        body = str(row["symbol"])
        if bare_descriptor(body) not in bodies:
            continue
        selector = selector_of(str(row["stands_for"]), row["signature"], drop=1)
        interface_method = declared_by_type.get(bare_descriptor(str(row["interface"])), {}).get(
            selector
        )
        if interface_method is not None and body not in result[interface_method]:
            result[interface_method].append(body)
    return {key: sorted(symbols) for key, symbols in result.items()}


def _declared(workspace: Workspace) -> set[str]:
    """Every method-like symbol this workspace scanned, bare — the conjunct
    that keeps a call THROUGH a library-declared type from picking up the
    module's own overrides of it (OI-17).

    **Constructors are in this set, and leaving them out was a silent
    under-report.** D00 §4 gives a constructor its own `construct_kind`, so
    `method_symbols` — whose own job is a receiver lookup — does not list one;
    the JVM does not make that distinction, and `invokespecial` to an in-module
    `<init>` is a call into a body this workspace read like any other. Without
    them every `new` on a type the module declares read as the third-party
    boundary, and a constructor that does real work — validation, defaulting —
    was invisible to a trace. Measured on `macrozheng/mall`'s `mall-admin`,
    including them turns 13 of 1,979 boundary edges into in-module ones — a
    small number precisely because most `new` in a service names a platform or
    dependency type, and the thirteen that do not are the module's own.

    It changes nothing for `return_flows`: a constructor call site carries no
    `result` (the object comes from the preceding `new`, not from `<init>`), so
    that pass drops the site before dispatch is asked anything.
    """
    scanned = workspace.query("method_symbols") + workspace.query("constructor_declarations")
    return {bare_descriptor(str(row["symbol"])) for row in scanned}


def _bodies_by_descriptor(workspace: Workspace) -> dict[str, list[str]]:
    """Bare descriptor to the module-prefixed symbols of every method the
    workspace read a body for, in symbol order (NFR-1) — **the join, and the
    one place a spelling is stripped.**

    **OI-4, discharged by stripping exactly one side.** `method_return.method`
    is a declaration this module made, so it carries the module-prefixed
    spelling — the same one `call_sites.caller` and the method's own symbol
    fact use, measured equal at G2. A call site's target, by contrast, is the
    JVM's own triple, from which `method_descriptor` composes a BARE
    descriptor, and it must stay bare: a callee may live in a library, and D00
    §1 requires that two modules seeing `String#trim` produce one symbol rather
    than two. So the strip happens here and nowhere else, and it is pinned
    against a MODULE-PREFIXED scan rather than a fixture that spells symbols
    bare — the exact shape that cost round 1's `F6` and 2O Task 10 six green
    tests and zero rows. G1 discharged the same trap in the opposite direction
    (`call_site.implementation` is bare), which is why "strip both sides
    always" is not the rule and each join has to say which side it strips.

    The **bare** key is what a call site's target composes to and what a
    subtype's override composes to; the module-prefixed value is what a row
    carries, so a reader can join a callee straight to that method's own
    `call_sites` and take the next hop. One key normally holds one symbol; it
    holds several where a workspace scanned two coordinates that declare the
    same class and method — an opted-in library beside the module's own output
    — and then both are candidates, because both are bodies this workspace
    actually read and choosing between them would be a claim about a classpath
    nobody measured.

    A `void` return counts here, unlike in `return_flow`'s own value index: the
    question this index answers is "did we read a body", and a method that
    hands nothing back has one. Excluding it would make every void call in the
    module read as the third-party boundary.
    """
    bodies: dict[str, list[str]] = defaultdict(list)
    for symbol in sorted({str(row["method"]) for row in workspace.query("method_returns")}):
        bodies[bare_descriptor(symbol)].append(symbol)
    return bodies


def ancestry_of(workspace: Workspace) -> tuple[dict[str, list[tuple[str, str, bool]]], set[str]]:
    """Every type's DIRECT supertypes in JVMS 5.4.3.3's search order, and the set of
    types this workspace actually read (F3 §4.2).

    `_subtypes` above walks the same two facts in the other direction — parent to child,
    for override candidates. This walks child to parent, for resolution. Both are needed
    and neither is the other reversed: `_subtypes` is transitive and sorted for a
    deterministic candidate list, while this is DIRECT and ordered by the search the JVM
    performs, because the first declaration found is the answer and the order decides
    which that is.

    **Order is the whole point.** 5.4.3.3 searches the class, then its superclass chain,
    then its superinterfaces. A dictionary of parents with no order would resolve a
    method declared both on a superclass and on an interface to whichever the iteration
    happened to reach, and that is a coin toss published as a resolution.

    `scanned` holds every type with a class file here. An ancestor absent from it is why
    a method can be genuinely unreachable while its subtype is fully known — the
    answer `resolve` gives with an unread ancestor, which the single old word could not
    express.
    """
    scanned = {bare_descriptor(str(row["symbol"])) for row in workspace.query("declared_symbols")}
    direct: dict[str, list[tuple[str, str, bool]]] = defaultdict(list)
    # The superclass first: position 0 in the search, and the arm the JVM exhausts
    # before it looks at any interface.
    for row in workspace.query("superclasses"):
        child = bare_descriptor(str(row["symbol"]))
        parent = bare_descriptor(str(row["superclass"]))
        direct[child].append((parent, "extends", parent in scanned))
    # Then the declared interfaces, in the order the class file lists them — which is
    # the order `interfaces` preserves, so nothing is sorted here.
    for row in workspace.query("implementations"):
        child = bare_descriptor(str(row["symbol"]))
        for parent in json.loads(str(row["interfaces"])):
            bare = bare_descriptor(str(parent))
            direct[child].append((bare, "implements", bare in scanned))
    return dict(direct), scanned


def superclasses(workspace: Workspace) -> dict[str, str]:
    """Each type's direct superclass, as bare symbols (the `superclasses` query), for
    `Workspace.once`."""
    return {
        bare_descriptor(str(row["symbol"])): bare_descriptor(str(row["superclass"]))
        for row in workspace.query("superclasses")
    }


def _subtypes(workspace: Workspace) -> dict[str, list[str]]:
    """The transitive descendants of every type the module declares, keyed by
    BARE type descriptor and sorted (NFR-1).

    Built from the two halves the symbol facts carry — `interfaces` (capability
    9.10, entries BARE) and `superclass` (capability 9.13, module-prefixed) —
    normalised to one spelling here rather than at each comparison. A type
    outside the module appears only as a PARENT: nothing declares it, so it has
    no row of its own, and asking for its descendants correctly yields only the
    in-module ones.

    The walk keeps a visited set. Valid bytecode cannot describe a cycle of
    types, and that is exactly why an unbounded walk here would be a hang
    triggered by a file nobody wrote by hand.
    """
    children: dict[str, list[str]] = defaultdict(list)
    for row in workspace.query("implementations"):
        child = bare_descriptor(str(row["symbol"]))
        for parent in json.loads(str(row["interfaces"])):
            children[bare_descriptor(str(parent))].append(child)
    for row in workspace.query("superclasses"):
        children[bare_descriptor(str(row["superclass"]))].append(
            bare_descriptor(str(row["symbol"]))
        )
    return {parent: _descendants(parent, children) for parent in children}


def _descendants(root: str, children: dict[str, list[str]]) -> list[str]:
    reached: set[str] = set()
    frontier = [root]
    while frontier:
        for child in children.get(frontier.pop(), ()):
            if child in reached:
                continue
            reached.add(child)
            frontier.append(child)
    return sorted(reached)
