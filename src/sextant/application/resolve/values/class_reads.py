"""Reads the class model the value index holds."""

from collections.abc import Mapping
from typing import Any

from sextant.application.resolve.base.dispatch import NOT_INHERITED, Dispatch
from sextant.application.resolve.base.value_index import (
    GUARDS,
    INIT,
    Code,
    Trail,
    constructed,
    object_of,
)
from sextant.application.resolve.base.written_types import TypeReads
from sextant.application.resolve.values.paths import Path
from sextant.application.resolve.values.rows import (
    defining_body,
    made_on_self,
    named_type,
    owner_and_name,
)
from sextant.application.resolve.values.terms import CLASS_BODY, POST_INIT
from sextant.domain.symbols import bare_descriptor, method_name, owner_of


class ClassReads:
    """What the classes of a module say of a read or a write of an attribute. A fold of `Code`:
    it reads nothing a binding round changes, so its answers stay for as long as the `Code`."""

    def __init__(self, code: Code) -> None:
        self._dispatch = code.dispatch
        self._rules = code.rules
        self._sites = code.calls.sites
        self._edges = code.edges
        self._declared = code.declared
        self._writes = code.writes
        self._header_methods = code.fold(TypeReads).header_methods
        # Each function and method of a `c3` module by the name it binds, `(owner, name)` -> bare
        # descriptors: what the call reader answers a read of that name with where nothing else
        # writes it (`Bindings.binding`). Empty for a JVM module, whose names a `def` binds none.
        self.named_functions = (
            _named_functions(code.dispatch)
            if code.dispatch is not None and code.rules.attributes_by_name
            else {}
        )
        # Each class with the name of a method its code calls with `super().m()` (a `special` site
        # that is no constructor): `_calls_up`.
        self._super_called = frozenset(
            (owner_of(bare_descriptor(str(row["caller"]))), str(row["name"]))
            for row in self._sites.values()
            if row.get("invoke_kind") == "special" and row["name"] != INIT
        )
        # A class -> the class its constructor's `super().__init__(...)` names, where that call is
        # made under no test of the constructor's body (`_class_values`).
        self._init_supers = {
            str(owner_of(bare_descriptor(str(row["caller"])))): str(row["owner"])
            for row in self._sites.values()
            if row["name"] == INIT
            and row.get("invoke_kind") == "special"
            and row.get("owner") is not None
            and object_of(row) is None
            and row.get(GUARDS) is None
            and method_name(bare_descriptor(str(row["caller"]))) == INIT
        }
        # `namespace_of`'s answers, per field symbol.
        self._namespaces: dict[str, tuple[tuple[str, ...], bool]] = {}
        # `bound_functions`' answers, per field symbol.
        self._bound: dict[str, tuple[tuple[str, ...], bool]] = {}
        # `declaring`'s answers, per field symbol.
        self._declaring: dict[str, tuple[tuple[str, str | None], ...]] = {}
        # `own_object`'s answers, per reading method.
        self._own: dict[str, frozenset[str] | None] = {}
        # `running`'s answers, per method.
        self._running: dict[str, frozenset[str] | None] = {}
        # `calling`'s answers, per method and classes, then per call.
        self._calling: dict[
            tuple[str, frozenset[str]], dict[tuple[str, int], frozenset[str] | None]
        ] = {}
        # `_class_values`' answers, per attribute name and classes.
        self._looked_up: dict[tuple[str, frozenset[str]], frozenset[str]] = {}
        # `type_and_below`'s answers, per type.
        self._below: dict[str, frozenset[str]] = {}
        # The constructors run here, and `constructors_of`'s answers, per type.
        self._constructed = constructed(code)
        self._constructors = frozenset((one, INIT) for one in self._constructed)
        self._constructors_of: dict[str, frozenset[tuple[str, str]]] = {}
        # The names of the methods each class has a body for, by class; and `whole`'s answers.
        self._with_body: dict[str, set[str]] = {}
        for symbol in () if code.dispatch is None else code.dispatch.bodies:
            if (owner := owner_of(symbol)) is not None:
                self._with_body.setdefault(owner, set()).add(method_name(symbol))
        self._whole: dict[str, bool] = {}

    def whole(self, type_: str) -> bool:
        """Whether an object written to be a `type_` is of that class and no other: a class of
        the code read, none below it, and each method it has with a body. What implements a
        `Protocol` or an abstract class need not be below it."""
        found = self._whole.get(type_)
        if found is None:
            found = self._whole[type_] = self._is_whole(type_)
        return found

    def _is_whole(self, type_: str) -> bool:
        dispatch = self._dispatch
        if dispatch is None or type_ not in dispatch.scanned or dispatch.subtypes.get(type_):
            return False
        read = [one for one in dispatch.lookup_order(type_) if one in dispatch.scanned]
        with_body = NOT_INHERITED.union(*(self._with_body.get(one, ()) for one in read))
        return all(dispatch.declared_names.get(one, set()) <= with_body for one in read)

    def class_body_only(self, written_ones: list[str]) -> bool:
        """Whether every write of the attribute is made by its own class's body, so the object
        is found on the class, where Python runs `__get__` (review R2-2); an object an instance
        holds (`self.tool = Tool()`) is read as itself."""
        for one in written_ones:
            body = f"{owner_of(one)}{CLASS_BODY}"
            writers = [
                *(method for method, _ in self._edges.writers.get(one, ())),
                *(method for method, _ in self._writes.produced.get(one, ())),
                *(method for method, _ in self._writes.constants.get(one, ())),
            ]
            if any(
                writer is None or not bare_descriptor(writer).startswith(body) for writer in writers
            ):
                return False
        return True

    def class_body_writes(
        self, field: str
    ) -> tuple[
        tuple[tuple[str | None, Mapping[str, Any]], ...], tuple[tuple[str, Mapping[str, Any]], ...]
    ]:
        """The constant and the call-result writes of `field` its own class's body makes."""
        body = f"{owner_of(field)}{CLASS_BODY}"
        return (
            tuple(
                one
                for one in self._writes.constants.get(field, ())
                if one[0] is not None and bare_descriptor(one[0]).startswith(body)
            ),
            tuple(
                one
                for one in self._writes.produced.get(field, ())
                if bare_descriptor(one[0]).startswith(body)
            ),
        )

    def defined_only(self, written_ones: list[str]) -> bool:
        """Whether each of the fields `written_ones` is a `def` with a decorator and nothing
        else writes it."""
        return self.class_body_only(written_ones) and all(
            owner_and_name(one) in self.named_functions
            and not self._writes.constants.get(one)
            and len(self._writes.produced.get(one, ())) == 1
            for one in written_ones
        )

    def own_kept(
        self, symbol: str, own: frozenset[str]
    ) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
        """`_own_writes`' writes of `symbol`, as their places in the index's parameter
        writes, constants and call-result writes of it."""
        owner = owner_of(bare_descriptor(symbol))
        looked_up = self._class_values(bare_descriptor(symbol)[len(owner or "") :], own)

        def on_own(by: str | None) -> bool:
            if by is not None and CLASS_BODY in by and not self.on_another(by, symbol):
                return owner_of(bare_descriptor(by)) in looked_up
            return self.writes_on(by, own, symbol) is not None

        return (
            tuple(
                at
                for at, (by, _) in enumerate(self._edges.writers.get(symbol, ()))
                if self.writes_on(by, own, symbol) is not None
            ),
            tuple(
                at
                for at, (by, _) in enumerate(self._writes.constants.get(symbol, ()))
                if on_own(by)
            ),
            tuple(
                at for at, (by, _) in enumerate(self._writes.produced.get(symbol, ())) if on_own(by)
            ),
        )

    def _class_values(self, name: str, own: frozenset[str]) -> frozenset[str]:
        """The classes whose class attribute `name` an object of one of `own` reads (Python's
        rule): for each class, the first in its lookup order whose body writes `name`, unless a
        constructor that runs on its objects writes `name` on the object on every path (under no
        test, or in both arms of one, `covers`), which then shadows every class attribute."""
        key = (name, own)
        found = self._looked_up.get(key)
        if found is not None:
            return found
        dispatch = self._dispatch
        looked_up: set[str] = set()
        for type_ in own:
            if dispatch is None or self._shadowed(type_, name):
                continue
            for each in dispatch.lookup_order(type_):
                written = (
                    *self._writes.constants.get(each + name, ()),
                    *self._writes.produced.get(each + name, ()),
                )
                if any(by is not None and CLASS_BODY in by for by, _ in written):
                    looked_up.add(each)
                    break
        found = self._looked_up[key] = frozenset(looked_up)
        return found

    def holds_as_declared(self, symbol: str, made: str) -> bool:
        """Whether an object of `made` holds the field `symbol` as its class declares it: no
        constructor writes the name on the object, and no class nearer in its lookup order has it."""
        dispatch, owner = self._dispatch, owner_of(symbol)
        name = symbol[len(owner or "") :]
        if dispatch is None or self._shadowed(made, name):
            return False
        for each in dispatch.lookup_order(made):
            field = each + name
            if field in self._writes.instance_fields:
                return each == owner
            if self._writes.constants.get(field) or self._writes.produced.get(field):
                return False
        return False

    def finding(self, symbol: str) -> frozenset[str]:
        """The classes whose objects read the class attribute `symbol` where they hold none: its
        class and each one below it that no nearer class writes the name for."""
        owner = owner_of(bare_descriptor(symbol)) or ""
        name = bare_descriptor(symbol)[len(owner) :]
        return frozenset(
            one
            for one in self.type_and_below(owner)
            if self._class_values(name, frozenset((one,))) == {owner}
        )

    def _begins_with(self, type_: str, name: str) -> bool:
        """Whether code read here gives every object of `type_` a value for `name` from the
        beginning: a constructor, written or generated, or a class body. A class nothing here
        builds, with a class below it, has no object of its own."""
        dispatch = self._dispatch
        if dispatch is None:
            return False
        if type_ not in self._constructed and dispatch.subtypes.get(type_):
            return True
        return (
            self._shadowed(type_, name)
            or bool(self._class_values(name, frozenset((type_,))))
            or any(
                each + name in self._writes.instance_fields for each in dispatch.lookup_order(type_)
            )
        )

    def _shadowed(self, type_: str, name: str) -> bool:
        """Whether every object of `type_` holds `name` itself: the constructor its lookup
        order runs, or one that constructor's `super().__init__(...)` runs (each on every path: under no test or in both arms of one), writes it."""
        seen: set[str] = set()
        current: str | None = self._constructor_of(type_)
        while current is not None and current not in seen:
            seen.add(current)
            if (current + name, current) in self._writes.init_writes:
                return True
            parent = self._init_supers.get(current)
            if parent is None:
                return False
            current = self._constructor_of(parent)
        # No constructor is written there: the generated one runs `__post_init__` last.
        after = None if current is not None else self.run_after(type_)
        writer = None if after is None else owner_of(bare_descriptor(after))
        return writer is not None and (writer + name, writer) in self._writes.init_writes

    def run_after(self, type_: str) -> str | None:
        """The `__post_init__` a generated constructor runs on the `type_` it makes, once it
        has given the fields their values."""
        dispatch = self._dispatch
        for each in () if dispatch is None else dispatch.lookup_order(type_):
            for bare in self.named_functions.get((each, POST_INIT), ()):
                return next(iter(dispatch.bodies[bare]), None) if dispatch is not None else None
        return None

    def _constructor_of(self, type_: str) -> str | None:
        """The first class in `type_`'s lookup order that declares a constructor."""
        dispatch = self._dispatch
        if dispatch is None:
            return None
        for each in dispatch.lookup_order(type_):
            if INIT in dispatch.declared_names.get(each, ()):
                return each
        return None

    def on_another(self, writer: str | None, symbol: str) -> bool:
        """Whether `writer` writes the field `symbol` on an object it is handed (`hub.reg = v`),
        never its own: Python names a write on `self` after the class whose body makes it."""
        return (
            self._rules.attributes_by_name
            and writer is not None
            and owner_of(bare_descriptor(writer)) != owner_of(bare_descriptor(symbol))
        )

    def writes_on(
        self, writer: str | None, own: frozenset[str], symbol: str
    ) -> frozenset[str] | None:
        """The classes of `own` an object `writer` writes `symbol` on can be: all of `own` where
        the writer is no method of an object (a class body, a module), and None where it writes
        it on an object of a class none of whose objects is one of `own`."""
        if self.on_another(writer, symbol):
            owner = owner_of(bare_descriptor(symbol))
            return own if owner is None else own & self.type_and_below(owner) or None
        if writer is None or writer not in self._declared.instance_methods:
            return own
        classes = own & self._class_and_below(writer)
        return classes or None

    def runs_on(
        self, writer: str, own: frozenset[str] | None, symbol: str
    ) -> frozenset[str] | None:
        """The classes of `own` the object `writer` runs on can be, where they are known and it
        writes `symbol` on that object."""
        if own is None or self.on_another(writer, symbol):
            return None
        return self.writes_on(writer, own, symbol)

    def narrower(
        self, writer: str, own: frozenset[str] | None, symbol: str
    ) -> frozenset[str] | None:
        """`runs_on`, None too where that is every class that runs `writer`: a value read on any
        object it runs on and on one of these is one value, worked out once."""
        found = self.runs_on(writer, own, symbol)
        return None if found == self.running(writer) else found

    def _class_and_below(self, method: str) -> frozenset[str]:
        """The class declaring `method` and each of its subtypes: the classes an object a
        method runs on can be, whatever overrides it (`super().m()` runs it below them too)."""
        owner = owner_of(bare_descriptor(method))
        return frozenset() if owner is None else self.type_and_below(owner)

    def type_and_below(self, type_: str) -> frozenset[str]:
        """The classes an object read as a `type_` can be of: it and each of its subtypes."""
        found = self._below.get(type_)
        if found is None:
            dispatch = self._dispatch
            below = () if dispatch is None else dispatch.subtypes.get(type_, ())
            found = self._below[type_] = frozenset((type_, *below))
        return found

    def constructors_of(self, type_: str) -> frozenset[tuple[str, str]]:
        """The constructors that end the walk to an object read as a `type_`: those of it and of
        each class below it that run here. Where a class above reads the names its objects hold
        (`attributes_by_name`), the object can be of another class of the family, and every
        constructor ends the walk: one set for all types. Empty where nothing here builds one of
        the family. The root type makes no family."""
        found = self._constructors_of.get(type_)
        if found is None:
            if self._rules.attributes_by_name and self._dispatch is not None:
                above = set(self._dispatch.lookup_order(type_)) - {self._dispatch.root}
                family = (self.type_and_below(one) for one in (type_, *above))
                built = any(not self._constructed.isdisjoint(one) for one in family)
                found = self._constructors if built else frozenset()
            else:
                here = self._constructed & self.type_and_below(type_)
                found = frozenset((one, INIT) for one in here)
            self._constructors_of[type_] = found
        return found

    def built_as(self, path: Trail, writer: str, classes: frozenset[str]) -> bool:
        """Whether the object the parameter write of `writer` was made on, followed up the
        calls `path` crossed out through, can be of one of `classes`. A `special` call with no
        receiver in the facts (`super().__init__(...)`, a JVM `super(...)` or private call on
        `this`) is made on the caller's own object, which is then also of the caller's class or
        below; a construction is an object of the class it names (a class object called,
        `cls()`, of that class or below). So is a call Python makes on the method's own object
        (`calls_self`), and a call it makes on another object is of the class the call names or
        below. Anything else is not told apart: True, as is no crossing."""
        chosen = Path(path).calls_into()
        method = writer
        # Taken out: a method that calls itself (`self.walk(u)`) leads back to its own call.
        while (call := chosen.pop(method, None)) is not None:
            above = self.calling(call, method, classes)
            if above is None:
                return True
            if not above:
                return False
            method, classes = call[0], above
        return True

    def calling(
        self, call: tuple[str, int], method: str, classes: frozenset[str]
    ) -> frozenset[str] | None:
        """The classes the caller's own object can be of, where the call at `call` runs `method`
        on an object of one of `classes`: none where it runs it on no such object, None where
        the object is not the caller's own, or nothing is known of it (`built_as`)."""
        known = self._calling.setdefault((method, classes), {})
        if call not in known:
            known[call] = self._called(call, method, classes)
        return known[call]

    def _called(
        self, call: tuple[str, int], method: str, classes: frozenset[str]
    ) -> frozenset[str] | None:
        """`calling`'s answer."""
        row = self._sites.get(call)
        if row is None:
            return None
        if self._makes_function(row):
            # A function made in a method reads that method's `self`.
            own = self.own_classes(call[0])
            return None if own is None else _both(classes, own)
        if row["name"] == INIT and object_of(row) is not None:
            owner = row.get("owner")
            if owner is None:
                return None
            built = (
                frozenset((str(owner),))
                if row.get("invoke_kind") == "special"
                else self.type_and_below(str(owner))
            )
            return None if classes & built else frozenset()
        if self.calls_super(row):
            return _both(classes, self._class_and_below(call[0]))
        own = self.running(call[0]) if self.calls_self(row) else None
        if own is not None:
            return _both(classes, own)
        owner = row.get("owner")
        if self._rules.attributes_by_name and owner in self._class_and_below(method):
            # Another object, of a class the call names: `second.push(...)`.
            return None if classes & self.type_and_below(str(owner)) else frozenset()
        return None

    def _makes_function(self, row: Mapping[str, Any]) -> bool:
        """Whether `row` is where a Python body makes a function of its own (a nested `def`, a
        lambda), which is handed the values it reads there."""
        return self._rules.attributes_by_name and row.get("invoke_kind") == "dynamic"

    def calls_self(self, row: Mapping[str, Any]) -> bool:
        """Whether the call `row` is made on its method's own object (`self.m()`), which a
        `virtual` call with no receiver is in Python. The JVM writes none for a receiver with two
        producers either (`r = c != null ? c : new Row(); r.set(...)`): there it is not known."""
        return self._rules.attributes_by_name and made_on_self(row)

    def calls_super(self, row: Mapping[str, Any]) -> bool:
        """Whether `row` is a `special` call on its method's own object: `super().m()`, a JVM
        `super(...)` or private call on `this`."""
        return (
            row.get("invoke_kind") == "special"
            and row.get("receiver") is None
            and row.get("receiver_parameter") is None
            and row.get("receiver_field") is None
            and str(row["caller"]) in self._declared.instance_methods
        )

    def namespace_of(self, symbol: str) -> tuple[tuple[str, ...], bool]:
        """The bindings a read of `symbol` takes the writes of, and whether code nothing
        scanned may write it too (ruling R33).

        **In Python an object's attributes are one namespace**, whichever class's code wrote
        them: `self.d` read in `B` is what `B.__init__` wrote on a `B`, and what `D.__init__`
        wrote over it on a `D(B)`; a class attribute `D` overrides is `D`'s on a `D`. The
        scanner names each write after the class whose body makes it, so a read in `C` takes
        the writes of the same name on every type in the lookup order of `C` and of each of
        its subtypes: `C`, its ancestors, its subtypes, and their other parents. Several are a
        closed list, one answer each. A type in one of those orders that was not read (a
        library parent, `parents_unread`) may write it as well: `external` beside them, but for
        an object that begins with a value code read here gives it (`_begins_with`).

        Only for a `c3` module, and only for a field of a class: javac names the field a JVM
        read resolves to, and a module-level name has no other class. Everywhere else, the
        symbol alone."""
        dispatch = self._dispatch
        if dispatch is None or not self._rules.attributes_by_name:
            return (symbol,), False
        cached = self._namespaces.get(symbol)
        if cached is not None:
            return cached
        owner = owner_of(symbol)
        found: tuple[tuple[str, ...], bool] = ((symbol,), False)
        if owner is not None and (owner in dispatch.ancestors or owner in dispatch.subtypes):
            name = symbol[len(owner) :]
            types: dict[str, None] = {}
            beyond = False
            for type_ in (owner, *dispatch.subtypes.get(owner, ())):
                for each in dispatch.lookup_order(type_):
                    if each != dispatch.root:
                        types[each] = None
                beyond = beyond or (
                    dispatch.order_boundary(type_) is not None
                    and not self._begins_with(type_, name)
                )
            found = (tuple(type_ + name for type_ in types), beyond)
        self._namespaces[symbol] = found
        return found

    def declaring(self, symbol: str) -> tuple[tuple[str, str | None], ...]:
        """The fields whose written type a read of `symbol` has, each with the class it is read
        on: for its class and each subtype, the first in its lookup order that writes one
        (`objects: Mine` on `Site` replaces `objects: Manager` of its parent). A decorated name's
        type (`f = dec(f)`, U4), in the module's own class or a library's, answers its call
        (`declared_answers`), not a read of it: a `@property` reads its getter. `symbol` alone
        where no class is read."""
        cached = self._declaring.get(symbol)
        if cached is not None:
            return cached
        dispatch, owner = self._dispatch, owner_of(symbol)
        name = symbol[len(owner or "") :]

        def declares(type_: str) -> bool:
            own = () if dispatch is None else dispatch.declared_names.get(type_, ())
            read = name.removesuffix(".")
            return type_ + name in self._declared.declared_fields and not (
                read in own or (type_, read) in self._header_methods
            )

        found: tuple[tuple[str, str | None], ...] = ((symbol, owner),)
        if owner is not None and not declares(owner):
            found = ()
        if (
            dispatch is not None
            and owner is not None
            and self._rules.attributes_by_name
            and (owner in dispatch.ancestors or owner in dispatch.subtypes)
        ):
            readers = (owner, *dispatch.subtypes.get(owner, ()))
            firsts = ((next(filter(declares, dispatch.lookup_order(t)), None), t) for t in readers)
            found = tuple(
                dict.fromkeys((first + name, t) for first, t in firsts if first is not None)
            )
        self._declaring[symbol] = found
        return found

    def bound_functions(self, symbol: str) -> tuple[tuple[str, ...], bool]:
        """The functions a read of `symbol` that nothing writes names: the `def` the name binds
        on its class and, on each subtype, the first class of its lookup order that defines it
        (an object read as the class may be any subtype, so a handler runs the override, as a
        method reference on a declared type does), and whether one of those classes has none
        before a type of its order that was not read, which may define it: a `def` of the class
        itself comes first, as for a call (`Dispatch.resolve`). The name alone where no class is
        read."""
        cached = self._bound.get(symbol)
        if cached is not None:
            return cached
        bare = bare_descriptor(symbol)
        found = self.named_functions
        dispatch = self._dispatch
        owner, name = owner_and_name(bare)
        if (
            dispatch is None
            or not self._rules.attributes_by_name
            or not (owner in dispatch.ancestors or owner in dispatch.subtypes)
        ):
            return found.get((owner, name), ()), False
        methods: dict[str, None] = {}
        beyond = False
        for type_ in (owner, *dispatch.subtypes.get(owner, ())):
            for each in dispatch.lookup_order(type_):
                if (each, name) in found:
                    methods.update(dict.fromkeys(found[(each, name)]))
                    break
            else:
                beyond = beyond or dispatch.order_boundary(type_) is not None
        self._bound[symbol] = answer = tuple(methods), beyond
        return answer

    def named_type_in(self, symbol: str) -> str | None:
        """The type a binding nothing writes IS, where it is one (spec 2026-11-06 §3b): a
        name a file imports from another and uses as a value is read as that module's field
        (`app/a#Session.`), because the file cannot see that the name is a class, and no field
        of that name exists. So a binding with no write, declared as no field, whose name is
        a type of its owner's module (`field_type`) that the workspace declares or holds a
        header for, is that type — the answer a `class` entry gives. None anywhere else, so
        `no_writer` keeps its meaning: a declared field, or a name that is no type. On the JVM
        a read field is declared wherever its class was read, and no type is named after a
        member of a class (`member_type`), so nothing there reaches this."""
        return named_type(symbol, self._dispatch)

    def own_object(self, symbol: str, reader: str) -> frozenset[str] | None:
        """The classes the object a read of `symbol` in the method `reader` is made on can
        be, where the read is of the reading method's own object (`self.f`, `this.f`: a field
        of an instance of the reading method's own class): that class and each subtype that
        runs `reader` (`Dispatch.heirs`), never one whose override replaces it (rule 6, "a
        field is read per object"; follow-the-object ruling 1). A subtype too where a
        class between them calls it by `super().m()` (`_calls_up`). None where the read is not on an
        object of that class: a static field, a method with no `self`, a field of another
        class."""
        found = self.own_classes(reader)
        if (
            found is None
            or (symbol in self._declared.static_fields and not self._rules.attributes_by_name)
            or owner_of(bare_descriptor(symbol)) != owner_of(bare_descriptor(reader))
        ):
            return None
        return found

    def own_classes(self, reader: str) -> frozenset[str] | None:
        """`own_object`'s classes for any field of `reader`'s own class."""
        if reader not in self._own:
            self._own[reader] = self._own_classes(self.body_with_self(reader))
        return self._own[reader]

    def body_with_self(self, reader: str) -> str:
        """The method whose `self` a read in `reader` is of. A Python function nested in a
        method (or a lambda in it) closes over that method's: its own object is that
        method's."""
        while (
            self._rules.attributes_by_name
            and "$" in method_name(bare_descriptor(reader))
            and reader not in self._declared.instance_methods
        ):
            outer = defining_body(reader, self._declared.call_parameters.keys())
            if outer is None:
                break
            reader = outer
        return reader

    def running(self, method: str) -> frozenset[str] | None:
        """The classes whose objects, or which themselves (`cls.m()`), run `method`; None for a
        function of no class."""
        if method not in self._running:
            self._running[method] = self._run_on(self.body_with_self(method))
        return self._running[method]

    def _own_classes(self, reader: str) -> frozenset[str] | None:
        """`own_classes` of a method that holds its own `self`."""
        return self._run_on(reader) if reader in self._declared.instance_methods else None

    def _run_on(self, method: str) -> frozenset[str] | None:
        dispatch = self._dispatch
        bare = bare_descriptor(method)
        owner, name = owner_of(bare), method_name(bare)
        if dispatch is None or owner is None or name not in dispatch.declared_names.get(owner, ()):
            return None
        below = self.type_and_below(owner)
        # A constructor runs below its class through every `super().__init__(...)`.
        if name == INIT:
            return below
        member = bare[len(owner) :]
        return frozenset(
            type_
            for type_ in below
            if self._runs(type_, owner, member) or self._calls_up(type_, owner, name)
        )

    def _calls_up(self, type_: str, owner: str, name: str) -> bool:
        """Whether a class before `owner` in `type_`'s lookup order calls its parent's `name`
        (`super().m()`), which runs `owner`'s on its own objects too."""
        dispatch = self._dispatch
        assert dispatch is not None
        for each in dispatch.lookup_order(type_):
            if each == owner:
                return False
            if (each, name) in self._super_called:
                return True
        return False

    def run_by(self, row: Mapping[str, Any], method: str, classes: frozenset[str]) -> bool:
        """Whether the call `row`, made in a method run on an object of one of `classes`, can run
        `method`: a call on that object (`calls_self`) runs no override of another class."""
        bare = bare_descriptor(method)
        owner = owner_of(bare)
        if owner is None or not self.calls_self(row):
            return True
        return any(
            self._runs(type_, owner, bare[len(owner) :])
            for type_ in classes & self.type_and_below(owner)
        )

    def _runs(self, type_: str, owner: str, member: str) -> bool:
        """Whether an object of `type_` runs `owner`'s `member`: no type before `owner` in
        `type_`'s lookup order declares it. True where the order leaves the workspace first
        (a type not read may override it or not)."""
        dispatch = self._dispatch
        assert dispatch is not None
        for each in dispatch.lookup_order(type_):
            if each == owner:
                return True
            if each + member in dispatch.declared:
                return False
        return True


def _both(classes: frozenset[str], own: frozenset[str]) -> frozenset[str]:
    """The classes in both: `own` itself where it is whole, so that one set is one object."""
    return own if own <= classes else classes & own


def _named_functions(dispatch: Dispatch) -> dict[tuple[str, str], tuple[str, ...]]:
    """`ClassReads.named_functions`: every method the module declares a body for, by the name
    its `def` binds, sorted (NFR-1)."""
    found: dict[tuple[str, str], list[str]] = {}
    for method in sorted(dispatch.bodies):
        found.setdefault(owner_and_name(method), []).append(method)
    return {key: tuple(value) for key, value in found.items()}
