"""Names the vocabulary of the value walk."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any, NamedTuple

from sextant.application.resolve.base.value_index import BOOL, NUMBER, STRING, Answer, Trail

# §1d's CLOSED vocabulary. Each names a different thing a reader can act on, which is the
# whole point of having six words where today there is one: COVERAGE can say "we cannot
# see the jar" or "the code branches", and a catalog author debugging a NULL address can
# tell which they are looking at. `fan_out` and `depth` are absent by ruling, not by
# oversight. `DEPTH_CAP` and `WALK_BUDGET` reuse `non_enumerable` on `PATH_CAP`'s precedent
# (no new word): a walk cut short by either cap has not enumerated, which is what the word says.
NOT_READABLE = "not_readable"
NON_ENUMERABLE = "non_enumerable"
ESCAPES = "escapes"
# **What this means TODAY, said where the reason is defined.** §1d reads "a binding nothing
# in this module writes", and the facts now report a write from a parameter, a constant or a
# call's result (`binding` has the history). A write of any other shape — a value built with
# `new`, one parked in a local first, a container's reflective injection — is still not
# reported, so the answer is *no reported write was found to follow* — NOT *this binding is
# never written*. A reader acting on it is reading the fact's reach, not a property of the code.
NO_WRITER = "no_writer"
EXTERNAL = "external"
CYCLE = "cycle"
REASONS = (NOT_READABLE, NON_ENUMERABLE, ESCAPES, NO_WRITER, EXTERNAL, CYCLE)
# What a generated constructor of Python runs last on the object it makes.
POST_INIT = "__post_init__"

# **Not one of §1b's answer kinds, and it never leaves this module.** The producer reader
# (`producers_of`) runs the same walk with one more stop, and a path that ends at a declared
# call carries that call here as its `value` (a `Producer`) until the reader turns the path
# into its record. The value walk declares nothing, so it never mints one.
PRODUCED = "produced"


# The one slot that is not an argument index (§1b: one entry point, not two — a receiver
# is a slot like any other, and splitting them is how a third form gets added later).
RECEIVER = "receiver"


# A class body's own method (D00 §5a): a write it makes puts the value on the class.
CLASS_BODY = "<clinit>("
# How many decorators deep `bindings._wrapped_return` looks for the function a decorator wraps.
WRAPPING_DEPTH = 4
# The name the facts give a call of a value (`f(x)` on a value `f`, D00 §5).
CALL = "__call__"
# `returns_argument`'s three forms (`Catalog.returns_arguments`).
RETURNS = "returns"
RESULT_RETURNS = "result_returns"
RESULT_CALLS = "result_calls"
RETURNS_RECEIVER = "returns_receiver"
# The call returns a new object of the type the entry writes (`StatedReturns.new`).
RETURNS_NEW = "returns_new"
# The forms a call on a subclass of the entry's owner is read by (`_stated_on_ancestor`).
INHERITED_FORMS = (RETURNS, RETURNS_RECEIVER, RETURNS_NEW)
# A call that reads a deployment-set key by name (`Catalog.returns_arguments`, form
# `environment_read`, plan 3 Task 3): its value is the expression `${KEY}`.
ENVIRONMENT_READ = "environment_read"
# An object whose attribute read is the configuration key of that name (`Catalog
# .returns_arguments`, form `key_read`, ruling R3 of 2026-11-25): its value is `${NAME}`.
KEY_READ = "key_read"

# D00 §5's argument grammar, read as answers. `long` answers `int` because the
# distinction is a storage width and not a kind of value a consumer branches on; a catalog
# reading a port wants the number either way.
ANSWER_KIND_OF = {"string": STRING, "number": NUMBER, "boolean": BOOL}
# The three kinds `names_declaration` is built from (`value_edges.sql`): a type reference,
# a named constant of its own type, and the concrete type a constructed value was built
# from. A `lambda` is NOT one of them, on meaning rather than shape — it names a body, and
# a walk handed that symbol would have a method descriptor where it asked for a value.
DECLARATION_KINDS = ("class", "enum", "instance")

# Position kinds. A position is what the walk resolves; the memo and the cycle check are
# both keyed on one, so the set is spelled out rather than left to whatever tuple shape a
# call site happens to build.
SLOT = "slot"
VALUE = "value"
PARAMETER = "parameter"
BINDING = "binding"
# The mark a `BINDING` position carries where the field is read on an object from outside
# (`Objects.unseen_object`): a position of its own, so its answer is never shared with the
# same field's ordinary read.
UNSEEN = "unseen"
# Contexts a path records a CHOICE for. Two slots of one site may disagree about nothing:
# if both cross out of the same method, they cross through the same call (M-1); if both
# read the same value, they read the same return of the same callee. Different contexts
# are independent, and combining them is not a fabrication but the code's own product.
CALLER_OF = "caller-of"
# The third part of a `CALLER_OF` context for a crossing out of a function to the place
# that made it, for what it captured: that place fills the captured value whichever call
# runs the body, so it is a choice of its own beside the call's.
CAPTURED = "captured"
RETURN_OF = "return-of"
TUPLE = "builtins/tuple#"
# A function value stood for the function its body hands the request on to
# (`Elements.runs_captured`): the label is the body the call runs through.
RUNS_THROUGH = "runs-through"
# A call a value model states hands its argument or receiver on (`returns`, `returns_receiver`,
# `result_calls`, a decorator made by a `result_returns` call), passed on the way to the value (`StatedValues.stated_value`):
# the context names the call that STATES it, so a reader of what that call states (the methods
# a `require_POST` allows) reads the calls of this path (`Path.passed`).
PASSED = "passed"
# Which recipe's return a container-filled parameter receives (spec 2026-11-05 di-recipe-hop
# §2): one context per parameter, because the container fills each parameter on its own.
FILLED_BY = "filled-by"
# The framework's own call of a method whose parameters name their recipes (plan 2026-11-08 N5):
# a calling context of that method, as a caller's `caller@ordinal` is, so one execution takes
# every parameter from the framework's fill or every one from one direct caller. Written as a
# `caller@ordinal` label naming no call of the module; it crosses out to no caller in the module
# (`Path.crossed_out_of` leaves it out).
FRAMEWORK_CALL = "<framework>@-1"
# What a recipe body hands back, its own position, so it is read once per body however many
# parameters it fills (`Parameters._recipe_runs`).
RECIPE_RUN = "recipe-run"
# What the framework's call hands one parameter (`Parameters.recipe_paths`), its own position read
# with no frame: the framework runs the recipe as an execution of its own, so no call the walk
# descended through is on its stack, and the answer is one for every frame stack that reaches
# the parameter.
RECIPE_PATHS = "recipe-paths"
# The parts of the index a binding round changes (`receiver_binding._with_new_callers`), as a
# walk records reading them (`Walk.depends`, `suffixes_kept`): a method's callers, a site's
# callees, whether a site reached a body, a writer's calls.
READ_CALLERS = "callers"
READ_CALLEES = "callees"
READ_REACHED = "reached"
READ_CALLED_AT = "called_at"
# Whether a field's list is changed by a call the facts do not state as a write
# (`changes.changed_lists`), which a round changes where a new edge enters a body that changes
# the list it is handed: the walk records reading it per field, and the round puts each field
# whose answer it changed into what it changed (`changes.lists_compared`).
READ_LISTS = "lists"
# A field read through a getter on one object (ruling 1, `Objects.object_writes`): WHICH
# construction the read's receiver is, and WHICH write of the field the read takes. Both are
# keyed on the receiver as the reading method holds it, never on the field's class: two
# reads on one receiver are one object and read one write, and two receivers are free to be
# two objects (`pair(a.getCron(), b.getCron())` is `(A, B)`).
OBJECT_OF = "object-of"
WRITE_OF = "write-of"
# The classes the object a writing method runs on can be, where its write is read for an own-object
# read (`BindingWrites.binding_writes`): a call it makes on that object runs their method
# (`Producers._produced`). It is on the path only inside the writer, never on an answer's.
RUNS_ON = "runs-on"
ELEMENT_OF = "element-of"
# What the label of such a step starts with where the member is an entry of a dict: its key follows.
ENTRY = "entry "
# A write of a binding the path read its value from, where that write runs under tests of its
# own body (D00 §5 `field_write.guards`, ruling R1 of 2026-11-25): one context per writing
# method and test set, so two paths through one such write agree and two writes never
# conflict (`Path.written_under`). `GUARDS` is the key the index keeps those tests under, on
# the written entry.
WRITTEN_UNDER = "written-under"
# The label of such a step for a write, by which `Path.writes_under` tells it from a return.
A_WRITE = " written under a test"
# The label of the step `BindingWrites._replaced` names for a plain write a write under a test replaces.
NOT_AGAIN = " not written again under a test"
# What a test read, as the origin of that read (`Decided.decided`): no place in control flow,
# so the `escapes` window of the value is the rest of the testing method.
TEST_OF = "test-of"
# What of its one value makes a test true (D00 §5 `guards[].when`), over what the value is:
# (it is true, it is `None`).
WHEN: Mapping[str, Callable[[bool, bool], bool]] = {
    "true": lambda true, null: true,
    "false": lambda true, null: not true,
    "null": lambda true, null: null,
    "not_null": lambda true, null: not null,
}
# Which candidate of a merge with no root a path took (ruling 7, `Merges._branched`).
BRANCH_OF = "branch-of"
# Which body a hand-off with several callees ran (spec 2026-11-02 rule 1, `Windows._handed_to`):
# one path per callee, never one answer for all of them.
HANDED_TO = "handed-to"
# A hand-off to a call a catalog STATES the effect of (spec 2026-11-02 rule 7,
# `Catalog.hand_off_effects`): no `escapes`, a step of its own on the path, so a reader of
# the part the call binds finds the call (`Path.stated`).
STATED = "stated"
# A configuring call gathered INSIDE a body a hand-off entered (spec 2026-11-02 rule 1;
# item 1's review, concern 6): `(GATHERED, method, ordinal, *entered)`, the calls that entered
# that body innermost first, as `STATED` carries them. A reader of the call's own arguments
# reads a parameter of that body at the call that entered it on THIS path
# (`Path.entered_into`, `entered_position`), never across every caller of the body.
GATHERED = "gathered"
# Whether a call that is NOT on every path to the use ran on this path (spec 2026-11-02 rule
# 9, `Flow.paths`): one path where it ran, one where it did not, recorded as a choice so two
# reads on one path agree on it. The context is `(SPLIT, method, ordinal, counts)`: whether
# the split counts for the reader's row is decided where the split is made, from what the
# call sets (`_counted`), and travels with it.
SPLIT = "split"
RAN = "ran"
SKIPPED = "skipped"
# A split path the facts do not prove a run takes to the use (rule 9, ruled by the user
# 2026-11-03, "A: add post_dominator"): the path is kept, its answers inexact (`partial`).
UNPROVEN = "unproven"
# A window two or more of whose calls split it (review 3, M2): every path from it is inexact
# whichever way each call went, so the paths are not told apart by their choices — one mark
# instead, and paths that gather the same calls are one.
SEVERAL = "several"
# The most paths one window enumerates (review 3, M2): each split doubles them, and twenty
# guarded setters on one object were a million paths, 30.9 s and 2.15 GB. Past it the window
# is one path ending `non_enumerable`, stated, never dropped. Measured: the eleven corpora's
# worst window holds 5 paths.
PATH_CAP = 256


# The types nothing can change through a reference to them (spec 2026-11-02 rule 3): the
# primitives, `String` and the boxed primitives, as a descriptor spells a type. A property of
# the TYPE, never of a method: read off the site's own descriptor for the parameter a value is
# handed to, and off the facts for the VALUE's own type (fix round 1, M1 — `windows._type_of`).
# Python's own (ruled 2026-11-26): `str`, `bytes` and the numbers, as `slot_of_type` spells
# the type a parameter is written with (`key: str`).
UNCHANGEABLE = frozenset(
    {
        "Z",
        "B",
        "C",
        "S",
        "I",
        "J",
        "F",
        "D",
        "Ljava/lang/String;",
        "Ljava/lang/Boolean;",
        "Ljava/lang/Byte;",
        "Ljava/lang/Character;",
        "Ljava/lang/Short;",
        "Ljava/lang/Integer;",
        "Ljava/lang/Long;",
        "Ljava/lang/Float;",
        "Ljava/lang/Double;",
        "Lbuiltins/str;",
        "Lbuiltins/bytes;",
        "Lbuiltins/int;",
        "Lbuiltins/float;",
        "Lbuiltins/bool;",
    }
)
# Where in a body a field write sits, which the fact does not say (D00 §5's `field_write`
# carries no ordinal): read only where the window runs to the body's end, it sorts last.
END_OF_BODY = 2**63 - 1

# §2's `identified_by` table, as the walk is handed it: `{owner?, method, arg, arity?,
# descriptor?, role?}` per producing call, built once by the loader (`yaml_source
# .value_model`) from `value-models/` plus every hop declaration still written on a
# catalog. It is DATA the caller passes in, never knowledge this module holds — the rule
# the module docstring states, and the reason the parameter exists at all.
Identities = Sequence[Mapping[str, Any]]

# A type's DIRECT supertypes, by bare type descriptor, as `dispatch.Dispatch.ancestors` holds
# them: `(supertype, kind, scanned)` in the JVM's search order. Handed to `producers_of` by a
# reader that turns `past_accessors` on; this module never reads the hierarchy itself.
Ancestors = Mapping[str, Sequence[tuple[str, str, bool]]]

# Which splits count for a reader's row (ruled by the user 2026-11-03, option A): a call on a
# branch at `(method, ordinal)` counts toward the several-splits rule only where it sets a part
# the reader's row publishes. None, a reader that states no published parts: every split counts.
Counting = Callable[[str, int], bool] | None

# The key a hoisted WRAPPER entry carries and a `_via` entry deliberately does not, and
# what it decides here. `role` says "argument N of this producer is the CHANNEL" or "the
# PAYLOAD" — a statement about one of several things a constructed value holds, which the
# consuming row is what selects. A role-free entry says something else and stronger: this
# argument IS the value the call stands for, which is the only claim a walk resolving "what
# is this value" can act on. `new ProducerRecord(topic, …, payload)` carries TWO roled
# entries, and a walk that read them would answer one value twice; `ProjectSubscriptionName
# .of(project, id)` carries one role-free entry, and argument 1 is what that object is.
ROLE = "role"

# The PLURAL identity spelling: `arg: all_strings` says the producer's result IS the
# collection of its own arguments, so one producer answers with SEVERAL values. That is a
# statement of the same KIND as a role-free `arg: int` — "this argument IS the value the
# call stands for" — only not singular, which is why it reads here and not as a sixth edge
# kind: §1c's multiplicity is already paths, and `_all_arguments` resolves it into them.
#
# **Spelled in six places** (here, `shadow.py:190`, `shapes/arguments.py`, and the three
# engines' validators), which is §0a's two-spellings disease and is logged as such rather
# than deduplicated in passing — the engines' literals are theirs until their migration
# reaches them, and a cleanup that touches five modules is not this fix (§3).
ALL_STRINGS = "all_strings"

# An `identified_by` entry saying its call's result stands for whatever its RECEIVER stands
# for, rather than for one of its own arguments (`OI-142`). The third form, beside an `arg`
# index and the `all_strings` rule.
FROM_RECEIVER = "from_receiver"

# The marker `ArgumentJson.concatTemplate` writes for a runtime operand it could not fold —
# one per `\u0001` in the bootstrap's recipe. Spelled once here because `joined` both
# COUNTS them (to check the template against the operand list) and SPLITS on them.
HOLE = "{}"


@dataclass(frozen=True)
class Binding:
    """One call site's slots, as ONE path reaches them (§1b).

    `path` is the crossings the walk made to reach these answers, outermost first: a call
    it stepped out through, or a callee return it stepped into. An engine reads whichever
    slots it cares about OUT OF ONE binding, so it never sees a loose per-slot set and
    cannot recombine across paths — M-1's fabrication is structurally impossible rather
    than contractually forbidden.

    `slots` is keyed by argument index, or by `RECEIVER`. A site whose facts name no
    receiver has no such key: a slot answering `not_readable` about a position that does
    not exist is noise a reader would have to learn to ignore.
    """

    path: tuple[str, ...]
    slots: dict[int | str, Answer]


@dataclass(frozen=True)
class Producer:
    """Where one path of the producer reader ENDED (`producers_of`).

    `caller` and `ordinal` name the call site, which is a site's identity everywhere in D01,
    and `identity` is the declared `(owner, method)` it matched. A path that ends anywhere
    else leaves all three None and says where in exactly one of the other two:

    * `reason` — one of §1d's reasons and nothing else (`external`, `no_writer`, …), where
      the path ends unresolved;
    * `ended_at` — the `Answer` itself, where the path ends at a value the code states
      (`literal`, `expression`, `absent`): not a call anyone built, and kept whole so a
      literal end still carries its literal.

    `parameter` says which parameter a path ended at, beside an `external` reason or alone
    where the reader asked the walk to stop there (`stop_at_parameters_of`).
    """

    caller: str | None = None
    ordinal: int | None = None
    identity: tuple[str, str] | None = None
    reason: str | None = None
    ended_at: Answer | None = None
    # Set only by a reader walking ALONG RECEIVERS (`producers_of(..., CHAIN)`):
    # every declared call of the chain that built the value, `(caller, ordinal)`, ROOT FIRST
    # and ending at `caller`/`ordinal` — across methods, in the path's own calling contexts.
    # `rooted` says the first one is a call on no receiver at all (a static factory), so the
    # chain is whole; False where its first call's receiver is something the walk could not
    # follow to another declared call.
    chain: tuple[tuple[str, int], ...] = ()
    rooted: bool = False
    # A branch was passed through on the way (`Producers.passed_through`): the chain is the
    # shared receiver's, and which of the branch's own calls ran is not known.
    inexact: bool = False
    # The parameter a path ENDED at, `(method symbol, parameter index)`: one nothing in the
    # module calls (with `reason` `external`), or one of a method the reader named in
    # `stop_at_parameters_of` (with no reason — the path ended where it was asked to). After
    # a lambda's capture crossing, the method named is the CAPTURING method, never the body.
    # None everywhere else.
    parameter: tuple[str, int] | None = None
    # The library call an `external` path ended at, `(method, ordinal)` (`Answer.made_by`).
    # Outside equality: two paths ending `external` at two library calls are still one end
    # to every reader that deduplicates them, as before it existed.
    made_by: tuple[str, int] | None = dataclass_field(default=None, compare=False)


# The method a body-level `lambda` or nested function is named after where that method is a
# module or class body (`static`) or a constructor (`new`) (D00 §5a, M03).
NAMED_AFTER = {"static": "<clinit>", "new": "<init>"}
LAMBDA = "lambda$"


Position = tuple[Any, ...]
# One path through the `escapes` window (`Windows.window`): the choices it made at hand-offs
# with several callees, and either the configuring calls it gathered — `(method, ordinal)`, in
# the order they run — or the reason it ended (`escapes`, `cycle`).
Window = tuple[Trail, tuple[tuple[str, int], ...] | str]
# One thing done to a value in a window (`Windows._events`, `Flow.paths`): its ordinal, the paths
# it takes (`Window`s), and the configuring call whose result it is made on, None for one made
# on the value itself.
Event = tuple[int, tuple[Window, ...], int | None]


# The argument kinds whose fact IS the value, wherever it is written: two entries handing a
# call one of these alike hand it one value.
STATED_KINDS = frozenset({"string", "number", "boolean"})


# The step `async for` takes (`__anext__`); what it gives is awaited (`type_solving.AWAITABLES`).
ANEXT = "__anext__"


# The descriptor every Python method is called by (D00 §5a): its arguments are bound by name and
# position at the call, not by a written signature.
ANY_ARGUMENTS = "(*)"
# The reader a recipe's value is read by (`recipe_values`): the call reader, its upward paths
# shared under this key.
RECIPE_READER = "values:recipe"


# The callee frames the walk descended through: (method, the site that called it),
# innermost last. A method appears more than once only where the walk descended into it
# twice on one path, and the innermost is the one that answers.
Frames = tuple[tuple[str, tuple[str, int]], ...]

# One end of an object read (`Objects._objects`): the construction the receiver is, or None
# where the path ends anywhere else; the path as the walk took it; the same path as
# `producer_paths` writes it (`entered_trail`), which is what two object reads compare; and
# whether the path ends at a construction of a subtype of the field's type built here
# (`built` is None there: the object is not one of the type's own constructions).
End = tuple[tuple[str, int] | None, Trail, Trail, str]
# One call of a method writing a field (`Objects._setter_calls_of`): the writing method, the
# call site, and the objects the call was made on.
SetterCall = tuple[str, tuple[str, int], tuple[End, ...]]
# One call that writes a field by its name (`AttributeStores`): the call site, the slot of the value
# it writes, the objects it writes on, and whether the code states the name.
StoreCall = tuple[tuple[str, int], int, tuple[End, ...], bool]


class WriterCalls(NamedTuple):
    """The calls that write one field: of its writing methods, and those that name it."""

    setters: tuple[SetterCall, ...]
    stores: tuple[StoreCall, ...]


# One method's writes of one field, in the three shapes `BindingWrites.binding_writes` answers.
Writes = tuple[
    tuple[tuple[str, int], ...],
    tuple[tuple[str | None, Mapping[str, Any]], ...],
    tuple[tuple[str, Mapping[str, Any]], ...],
]


# What an object walk read of its asker's frames (`AskerFrames.reads`): the frame of a method, the
# innermost frame, or the frames whole.
FRAME = "frame"
LAST = "last"
WHOLE = "whole"
