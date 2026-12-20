"""The `bean_conditions` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import EVIDENCE, GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# 2Q `G4`: the call graph a trace walks (D01 §3's Edges). One row per (call
# site, candidate callee), and one row for a call site whose callee's body this
# workspace never read — because THAT is the terminal, and a trace that
# reported nothing there would be indistinguishable from a call nobody made.
#
# **`return_flows` is the value chain; this is the control one, and the second
# is the larger.** A return flow exists only where a call produced a value, so
# a method that hands nothing back — a write, a publish, a delete — contributes
# no row there at all. A trace has to see those: they are frequently the whole
# point of the work.
#
# **Which method a site can run is answered once**, in
# `resolve/base/dispatch.py`, and both this table and `return_flows` read it. M04 §4
# designs a third answer that is not built; the open register carries that as a
# known future disagreement rather than this table quietly minting a second one.
#
# Replaced WHOLE per resolve through call_edges_reset +
# call_edges_insert, both run from the one pass that writes here — the
# return_flows discipline. Pre-declared empty like every table above it.
# JVMS 5.4.3.3's two halves, computed in ONE pass and never cached (F3 §4.2).
#
# **Why two tables and not one.** Storing RESOLUTIONS rather than only ancestors is
# required, not a convenience: a reader holding a flat ancestor list cannot tell which
# ancestor answered, and the answer depends on a search order the list does not carry.
# `type_hierarchy` says what the shape is; `method_resolution` says what the shape
# ANSWERED, per method actually called.
#
# **5.4.3.4's maximal-specificity rule is NOT implemented**, and saying so is the point
# of a stated reason. Where two unrelated interfaces both declare a signature the walk
# takes the first in the class file's own `interfaces` order; the JVM's answer is that
# two maximally-specific non-abstract candidates are an `IncompatibleClassChangeError`,
# i.e. there is no single body to name. No corpus measured so far contains the shape.
# An earlier draft of this comment cited 5.4.3.4 as a REASON for the two tables, which
# claimed an implementation that does not exist.
#
# Both are replaced whole per resolve, like `call_edges` and `return_flows`, from the
# same pass that writes those — the one place "which method can this site run" is
# answered.
#
# ---------------------------------------------------------------------------------------
#
# NOT DECLARED HERE, AND DOCUMENTED HERE SO THE OMISSION IS DELIBERATE: `channel_bindings`
# (spec 2026-09-21 §3b), the channel edge as data, is a TEMP table
# (`channel_bindings_reset`), like `route_requirements` and `endpoint_candidates`:
# working state of one resolve, never a bundle table, left out of `schema_objects` by
# name.
#
#     channel_bindings(channel TEXT, role TEXT, symbol TEXT, protocol TEXT,
#                      direction TEXT, destination TEXT, catalog_id TEXT, resolution TEXT)
#
# `channel` is the in-process channel's name; `role` is one of `fed_by` (an adapter or
# flow that feeds the channel — `symbol` the constructing method, `protocol` and
# `destination` the wire behind it), `read_by` (a handler whose annotation names the
# channel — `symbol` the handler, `protocol`/`destination` NULL: a reader knows nothing
# about the wire) and `sends_to` (a handler's OUTPUT channel — a link a flow captures
# after its handler; written by fluent, read by nothing yet, and the slot for a gateway
# or a direct send); `direction` is the direction the edge means for the endpoint row it
# may become; `resolution` is role-dependent (D01 §3): the channel NAME's on `read_by` —
# a name spelled as a configuration placeholder is resolved before it is written, and
# one configuration never answered stays as written, `unresolved`, and can join nothing —
# and the WIRE's on `fed_by`, the edge standing in for the row the chain would have
# written. `resolve/passes/channel_bindings.py` joins `fed_by` to
# `read_by` on `channel` once per resolve and mints one `endpoints` row per pair (and
# one with `handler` NULL for a feeder nobody reads); `config_join.gaps` files a
# `channel_destination` question only for a channel no `fed_by` row names.
#
# ---------------------------------------------------------------------------------------
#
# F5 §6.2 (W29). What an outbound call carries BESIDE its address and payload: an HTTP
# header or query parameter, a Kafka record header or partition key, an AMQP routing key,
# a JMS property, an SQS message attribute, a Pub/Sub attribute. It is what makes an
# outbound row identifiable — two calls to one path with different headers are two calls.
# And, since spec 2026-09-19 §5, what an INBOUND endpoint's framework demands of a
# request beside its address — the same columns, `caller` the handler, `requirement`
# stating what is enforced.
#
# **A side table, not columns on `endpoints`**, for the reason `scheduled_work` is its own
# table: the count is unbounded and per-entry. One row per entry, each carrying its OWN
# resolution and evidence, so a header whose value could not be read is visibly
# unresolved rather than absent — which is the difference between "this call sends no
# Authorization header" and "it sends one we could not read".
# A bean that exists in some environments only (spec 2026-10-22-conditional-beans §2, §2a;
# the general rule spec 2026-10-21-conditional-controllers was a case of): the CONDITION
# Spring evaluates when it registers a bean, stated as a fact about the BEAN — structured
# for a machine, one row per (bean, registration route, condition, environment the module
# resolves) — and never deciding whether any row derived from it exists. `bean` is the
# class whose code runs, spelled as `symbols.symbol` spells a type (the spelling
# `symbols.enclosing` uses, which is how every derived row finds it); `bean_kind` is `class`
# (a condition on a scanned class), `factory` (on the `@Bean` method that constructs and
# returns it), `configuration` (on that method's configuration class) or `proxy` (on an
# INTERFACE the framework registers and implements at run time, CP-46 — the bean is the
# interface); `via` is that method, NULL for `class` and `proxy` — except on an inherited
# body's rows, copies of each heir's that keep its `bean_kind` with `via` the heir's own or the
# heir class (D01; `inherited` marks only a body no bean runs). `kind`, `expression` and
# `holds` are the conditions pass's encoding (CP-42, CP-43, CP-44): `profile`, `property`,
# `presence` (a bean-presence condition judged from the module's own beans, `resolution =
# partial` with the reason in `evidence`, spec §2c) or `other`, the expression JSON typed per
# kind, and the framework's own verdict for that environment or `unresolved`. A route with
# NO condition — an unconditional scan or factory of a class that also has a conditional
# route, or a plain `new` of it outside any factory (`bean_kind = constructed`) — is one row
# per environment with `kind` NULL: `true`, or `unresolved` for a plain `new`. Written only
# for a class with at least one conditional route. Replaced whole per resolve, as
# `endpoint_metadata` is.
TABLE = Table(
    name="bean_conditions",
    columns=(
        Column("bean", "TEXT", PLAIN),
        Column("bean_kind", "TEXT", PLAIN),
        Column("via", "TEXT", PLAIN),
        Column("kind", "TEXT", PLAIN),
        Column("expression", "TEXT", GRAMMAR),
        Column("environment", "TEXT", PLAIN),
        Column("holds", "TEXT", PLAIN),
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", EVIDENCE),
    ),
    # Spec 2026-10-22-conditional-beans §2: the conditions every bean carries, keyed by the
    # bean. Ordered on the whole row — one bean may be reached by several routes, each a
    # (bean_kind, via), and several conditions per route.
    order=(
        "bean",
        "bean_kind",
        "via",
        "kind",
        "expression",
        "environment",
        "holds",
        "resolution",
        "evidence",
    ),
    form=STORED,
    derivations={
        # Replaced WHOLE per resolve, the `endpoint_metadata` discipline: a condition row surviving
        # from a previous pass would state it about a bean that may no longer carry it.
        # The interface beans are the same pass's, replaced with it.
        "bean_conditions_reset": Reset("bean_conditions", "interface_beans"),
        # The conditions pass's rows (`resolve/passes/bean_conditions.py`), deduplicated on the
        # whole row:
        # the table is a SET (D01 §3), and the one pass that writes it runs after the reset.
        "bean_conditions_insert": Rows(distinct=True),
    },
)
