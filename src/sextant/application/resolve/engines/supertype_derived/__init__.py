"""`supertype_derived` engine for endpoint derivation (D02 §2's
`supertype_derived` style, 2O design §1b).

No shipped engine before this one derives from a SUPERCLASS:
`interface_implementation` is registration-gated and joins direct
`implemented_interfaces` only, and gRPC's own generated server base
(`<Service>ImplBase`) is neither — a Spring/net.devh gRPC service registers
by BEAN SCANNING, so there is no registration call to gate on, and it is
reached by `extends`, not `implements`. The evidence this style reads instead
is structural and pattern-free: protoc compiles the generated
`<Service>Grpc`/`<Service>ImplBase` classes INTO the module's own output, so
both the extends edge (capability 9.13's `superclass`, D00 §4's
`relationship_kind: extends`) and the identity-building call sites the
generated class makes are already in the workspace's own facts — no glob
grammar naming a class, no JVM-form name matching either would break D02's
naming rules and neither is needed here.

**Where the identity comes from** — R11, superseding the brief's original
`identity_marker: {constant: SERVICE_NAME}` shape (`shapes/identity_calls.py`
states the general mechanism and why): the service identity is
`ServiceDescriptor.newBuilder("<protoPackage>.<Service>")`'s own first
argument, read on the class whose facts declare the marker call — never a
field-value read. The wire method name is `MethodDescriptor.
generateFullMethodName(SERVICE_NAME, "<Method>")`'s own SECOND argument
(CP-8(d)), proto-cased, verbatim — **never derived by casing the compiled
override's own method name**, which is not invertible (a `mixedLower`-shaped
transform can collapse more than one proto spelling onto one compiled
identifier, `scripts/probes/cp3_cp8_grpc_facts.md`'s own caution). The one
casing operation this module performs runs the OTHER way — decapitalizing
the proto-cased wire name it already read to find the matching CANDIDATE
override name — and its result is used only to LOOK UP a name bytecode
itself already declared (`overridden_public_methods`, below); the row's own
`path`/wire method name always carries the literal call-site string, never
the computed candidate. **That lookup is not injective either, and it
REFUSES rather than guesses** (fix round 2, I-1, `_correlated`): where two
wire names decapitalize onto one override, both are refused — the row would
otherwise attribute one handler to two RPCs, at least one of them falsely —
and where an override no wire name reaches (`mixedLower` moved further than
decapitalization) is found beside siblings that correlated, it is filed as a
`service_identity` gap instead of dropped.

**The match itself is gated on the marker CALL's presence, before any of
that** (fix round 2, C-1). Extending a module-local class and publicly
overriding one of its methods is ordinary class inheritance, not evidence of
a gRPC service — every abstract-base/template-method pair in a real
repository is shaped that way — so the supertype's own outer class must be
one this workspace's facts show MAKING the identity-building marker call
before anything matches at all. Whether that call's ARGUMENTS can be read is
a separate question, answered after the match, and it decides only
resolved-versus-unresolved: 2O design §1b states the match as "a class whose
extends target is itself in the module's facts AND declares the marker", and
both conjuncts are load-bearing. No marker call is NO ROW AND NO QUESTION;
an unreadable marker argument is the unresolved row plus the question.

**`overridden_public_methods`** (D02 §2's catalog word for this style's
`members` block) is evidence-shaped, not name-shaped: a method the
implementing class declares under the SAME NAME as one the supertype
INHERITS-OR-DECLARES — its own methods plus those of every type above it, its
superclasses and the interfaces it implements, transitively, default methods
included (module-local facts, `superclasses`/`implementations`/
`method_visibility`; `_inherited_names`). Not the supertype's own declarations
alone: protoc's gRPC plugin puts every handler as a default method on
`<Service>Grpc$AsyncService`, which `<Service>ImplBase` implements while
declaring only its constructor and `bindService`. With the implementer's OWN
declared visibility `public` — never the supertype's,
since an overriding method may only be at least as visible as the one it
overrides (never narrower), so checking the implementer's own copy is both
sufficient and the only fact this style needs to read once.

**The published-stubs-jar boundary** (2O design §1b, COVERAGE §5.7): a module
whose `OrderServiceImpl` extends a `<Service>ImplBase` shipped in a
dependency jar still carries the extends EDGE — capability 9.13 reads it off
the implementer's own class file regardless of where the target lives — but
that target's own facts never reach this workspace unless the shipped
`.sextant.yml` library opt-in (D02 §4a) is used, so nothing here can read its
`SERVICE_NAME` constant, and inventing an identity from the class's simple
name would be exactly the glob-grammar guess this style refuses. Such a
class derives NOTHING from this engine — not even the unresolved fallback,
which is reserved for a supertype this workspace CAN see but whose marker
calls could not be read (CP-8(b)/(d) falsifying, not the supertype being
absent altogether). COVERAGE states the boundary; the `@GrpcService`/net.devh
annotation corroboration spec §1b describes for this exact case — surfacing
the class as a `service_identity` question when the supertype match sees
nothing at all — now ships beside it, on `annotation_driven.gaps`
(`grpc-spring.yml`), so silence is no longer the outcome for an annotated
service built against published stubs.

**Three optional `matches` keys** (spec 2026-10-25 §3a, §3b, CP-53) serve a
generated WRAPPER around the generated service class, where the wrapper's own
outer class makes no marker call:
- `service_supertype`: a supertype implementing this type matches too, when
  its nest's code reaches exactly one marked class (`delegated_outers`); the
  identity and wire names are that class's.
- `served_by_annotation`: an implementer matches only if it declares this
  annotation itself.
- `delegating_bean`: a module class implementing `implements` and holding a
  `delegate_field` is a generated bean that forwards to a module class; that
  class is the handler, under the bean's base's identity. The bean itself is
  never a handler, because it carries no `served_by_annotation`.
A catalog declaring none of them matches exactly as before.

**`binding_method`** (ruled 2026-10-30, option B) serves the other half of what protoc
generates: a class implementing the nested `<Service>Grpc$AsyncService` directly, never
extending `<Service>ImplBase`. Such a class is not a `BindableService`, so nothing serves it
until the code hands an instance of it to the generated static `<Service>Grpc.bindService`,
and that call is the evidence. Every static call of that name owned by a marked class is
read through the value walk (`resolve_site`): each path's argument that resolves to a
constructed class names an implementer, matched against what the call's own parameter type
declares, exactly as an `extends` match is against its base. A class nothing binds derives
nothing. The `ImplBase` path does not ask this, because frameworks register a
`BindableService` bean with no call in the module's code at all (OI-252)."""

from sextant.application.resolve.engines.supertype_derived.catalog_words import (
    CLIENT_KEYS,
    validate_client_keys,
)
from sextant.application.resolve.engines.supertype_derived.engine import gaps, run

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["CLIENT_KEYS", "gaps", "run", "validate_client_keys"]
