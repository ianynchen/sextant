"""Derives one row per matching call site."""

from collections.abc import Sequence

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.engines.single_call.arguments import (
    _body_of,
    _first_written,
    _lambda_arguments,
    _producer_conforms,
    _record_arguments,
    _verb_from_answer,
    _verb_of,
    _written_slot,
)
from sextant.application.resolve.engines.single_call.catalog_words import (
    _ADDRESS_ARG_2,
    _ADDRESS_PARTS,
    _DESCRIPTOR,
    _IDENTITY,
    _LAMBDA_ARG,
    _LAMBDA_STEPS,
    _METHOD_CASE,
    _matching_method,
)
from sextant.application.resolve.engines.single_call.context import Matched, SingleCallRun
from sextant.application.resolve.engines.single_call.destination import (
    _argument_type_identity,
    _channel_declared,
    _declaring_type,
    _inexact_but_whole,
    _is_narrowed,
    _narrowed_if,
    _paired_destination,
    _sent_to,
)
from sextant.application.resolve.engines.single_call.tables import start_run
from sextant.application.resolve.shapes.arguments import (
    QUERY_KIND,
    CallFacts,
    _arg_at,
    _bare_reference,
    _capture_resolved,
    address_argument,
    argument_descriptor,
    channel_of,
    channel_of_answer,
    channels_of,
    peer_of,
    query_entries,
    url_of,
    url_of_answer,
    with_authority,
)
from sextant.application.resolve.shapes.contracts import _payload_descriptor
from sextant.application.resolve.shapes.mounts import weaker
from sextant.application.resolve.values import resolve_site
from sextant.domain.closed_sets import Resolution
from sextant.domain.paths import canonical_http_path, serves_urls
from sextant.domain.redaction import Redactor

# The redactor every ORIGIN writer of `endpoint_metadata` holds, built as
# `engines/fluent/side_rows.py`, `resolve/endpoint_attributes.py` and
# `resolve/request_requirements.py` build theirs: the built-ins alone, because no redactor
# reaches a resolve engine from the composition root (`OI-71`).
#
# `schema.sql`'s `value` column states the invariant — a metadata value is masked AT THE
# ORIGIN, because nothing downstream masks one and `endpoint_metadata` is exported whole.
# This engine became a fourth origin with `OI-151`'s query parameters and had no redactor;
# `test_every_origin_writing_endpoint_metadata_holds_a_redactor` is what said so, and it said
# so because the first draft built the row in a shared helper, which would have satisfied
# that rule for nobody.
_REDACTOR = Redactor.from_rules()

# D00 §5's argument kind for a string the code ASSEMBLES — javac's
# `makeConcatWithConstants` recipe, read by the extractor into `pieces` and a
# template. `fluent` spells it once too; the two are the same word from the same
# extractor capability.
_CONCAT = "concat"

# D00 §5's argument kind for a value read out of a named mutable location, which the walk
# calls a BINDING and §5a is careful not to name after one language's word for it. Its value
# is reached by the sixth edge.
_FIELD = "field"
_UNRESOLVED = "unresolved"
# D00 §5's argument kind for a value with several producers; one whose candidates carry the
# Python tests they are chosen under (`candidates[].guards`) is read by the walk per candidate.
_MERGE = "merge"


def run(workspace: Workspace, catalog: Catalog) -> None:
    """Derives one endpoint row per matching call site, via `call_endpoints`
    — a parameterised insert-if-absent on the same wire identity every other
    style uses (D02 §5). `caller` is the calling method symbol, unless the
    matched row's own `direction` is `inbound`, in which case it lands in
    `handler` instead (D02 §2); `peer` is NULL unless the row declares
    `url_arg` and that argument is itself an absolute URL (CP-2) — a
    `channel_arg` destination is never split, so its `peer` is always NULL;
    `method` is NULL where the verb itself
    could not be read (I2) or the row is verbless by declaration; `protocol`
    is the catalog's own declared field, exactly as `annotation_driven`
    forwards it, and `direction` is the catalog's own declared field unless
    the matched row overrides it."""
    per_run = start_run(workspace, catalog)
    for position in per_run.positions:
        matched = _matched(per_run, position)
        if matched is None:
            continue
        destinations: Sequence[tuple[str | None, str | None, str]]
        # **The verb per destination, where the walk answered it** (spec 2026-10-21 merged
        # values, measured on `apollo-portal`): the wrapper's `exchange(parseHost + path,
        # method, …)` takes its VERB as a parameter too, and `_verb_of` reads the argument
        # verbatim, so 51 of its 61 walked rows carried a path and no verb. The walk resolves
        # every slot of a site per binding, so the verb's answer is already in the same
        # binding as the path's — read from there, it is the enum literal the wrapper's own
        # `post()`/`put()`/`delete()` handed in, on the same calling path as the path. None
        # here means the loop below mints `(verb, destination)` pairs as it always has.
        walked_pairs: list[tuple[str | None, tuple[str | None, str | None, str]]] | None = None
        # Whether each walked pair's path was read inexactly (rule 9), in `walked_pairs`' order.
        walked_inexact: list[bool] = []
        read_destination = channel_of if _channel_declared(matched.method) else url_of
        # 2I design §4, form 1: THE IDENTITY IS NOT AT THE CALL. Some
        # protocols name the operation on the payload rather than in the
        # address — the declared type of the argument the call hands over
        # carries it, on an annotation this catalog names. Where a row asks
        # for that, the address stops being an identity and becomes the peer
        # alone (`peer_of`), and the `path` it would have filled is the
        # identity's to fill instead. The two captures are independent: an
        # unreadable address still leaves the operation named, and an
        # unreadable operation still leaves the peer.
        identity_type: str | None = None
        if _IDENTITY in matched.method:
            peer, address_resolution = peer_of(matched.url_argument)
            path, identity_type = _argument_type_identity(
                matched.arguments, matched.method[_IDENTITY], matched.caller, per_run.identity_facts
            )
            resolved = path is not None and (
                not matched.address_declared or address_resolution == "resolved"
            )
            destinations = [(peer, path, "resolved" if resolved else "unresolved")]
        elif _ADDRESS_ARG_2 in matched.method:
            # THE PAIRED DESTINATION. `_validate_methods` already refused this
            # row alongside `url_arg`, `record_arg` and `channel_via`, so the
            # first half is always `channel_arg`'s verbatim read and the
            # second is read the same way — a routing key is an opaque
            # destination fragment exactly as an exchange is, and CP-2's
            # peer/path split has nothing to say about either.
            destinations = [
                _paired_destination(
                    read_destination(matched.url_argument),
                    address_argument(
                        _arg_at(matched.arguments, matched.method[_ADDRESS_ARG_2]),
                        per_run.field_sources,
                        matched.facts,
                        matched.caller,
                    ),
                    str(per_run.address_separator),
                )
            ]
        elif "channel_via" in matched.method:
            # **The backward walk, in place of this engine's own `channel_of`-then-
            # `linked_channels`** (spec §2b, Task 8). The ladder it replaces was two rungs,
            # each capped at one hop: the literal at the declared position, then ONE
            # `source` link back to a `channel_via`-named call. `resolve_site` answers the
            # same position with no cap and no direction named per catalog, and where the
            # value came from a producer whose result is opaque, the identity table the
            # loader hoisted (`catalog.value_model`, §2) says which of that producer's
            # arguments IS the value — the same two statements `channel_via` welded
            # together (§0b), with the distance half now the walk's and the meaning half
            # still catalog data.
            #
            # **THE LADDER STAYS A LADDER.** The literal read runs FIRST, through the same
            # reader every other branch uses, and the walk answers only where it did not
            # resolve — which is also what preserves the 2F field ladder above: where
            # `address_argument` replaced this argument with a configuration expression,
            # that expression resolves HERE and the walk is never consulted, exactly as
            # before. Fixture-neutral for every catalog shipped so far, for the reason the
            # ladder comment gives: these `channel_arg` positions are never themselves
            # string literals.
            #
            # **One tuple per distinct destination, not one per path** (§1c, and Task 7's
            # own wording). Several paths are several bindings by design — several callers,
            # several returns of a callee read through — and they routinely AGREE about
            # this one slot while differing elsewhere. Two paths that both read `raw-t1`
            # are one destination; keeping them apart would mint a second row for a
            # subscription declared once, and two paths that both read NOTHING would mint
            # two unresolved rows where this ladder minted one. Order is the walk's own,
            # which is deterministic (NFR-1), and `dict.fromkeys` keeps it.
            #
            # `channel_of_answer` and not `read_destination`: `_validate_methods` already
            # refuses `channel_via` beside `url_arg`, so a `channel_via` row is
            # channel-only by construction and the url reader can never be the right one
            # here. There is deliberately no `url_of_answer` to reach for.
            # **The type gate, and it is what makes the SHARED identity table safe.**
            # `channel_via` used to be read per ROW, so a row could only follow producers
            # it declared. The hoisted table is per SOURCE, so without a gate
            # `subscribe(Pattern)` — which declares only `Pattern.compile` — would reach
            # the sibling row's `List.of` entry and publish two topic names it cannot
            # carry. That is a wrong address at `resolved`, the one failure spec §7 says
            # this work risks.
            #
            # The gate is the discriminator the LANGUAGE ITSELF uses rather than one invented
            # here (§8.1 rule 5): this row's `descriptor` declares the type it accepts at
            # the destination position, the producing call declares what it returns, and a
            # producer whose return type cannot stand there did not produce this value.
            # `catalog.type_model` carries the conformance facts a repository cannot read
            # for itself, each measured by `javap`.
            #
            # Checked BEFORE the walk and not inside it: `resolve/values/` names no
            # language by architecture test, and type conformance is language knowledge. The
            # immediate producer is the only one that matters — it is what hands the value
            # to the declared slot — so one look at the argument's own `source` settles it
            # and the walk needs no new parameter.
            literal = read_destination(matched.url_argument)
            # `_validate_methods` already refuses `channel_via` on a row declaring neither
            # position, so the slot is always there; narrowed rather than cast so the
            # guarantee stays checkable if that validator ever changes.
            declared_slot = matched.method.get("url_arg", matched.method.get("channel_arg"))
            # The written argument the catalog's reference names (`argument_slot`), which is
            # what the walk's slots are keyed by: a position counts positional arguments.
            channel_slot = _written_slot(matched.site, declared_slot)
            if literal[2] == "resolved" or not matched.method["channel_via"]:
                destinations = [literal]
            elif not _producer_conforms(
                matched.url_argument, matched.method, matched.facts.caller_call_sites, catalog
            ):
                destinations = [(None, None, "unresolved")]
            else:
                values = per_run.value_index()
                destinations = list(
                    dict.fromkeys(
                        channel_of_answer(
                            None if channel_slot is None else binding.slots.get(channel_slot)
                        )
                        for binding in resolve_site(
                            workspace, matched.site, values, catalog.value_model
                        )
                    )
                ) or [(None, None, "unresolved")]
        else:
            # A `channel_arg` slot may hold a whole ARRAY of destinations —
            # `addHandler(handler, String... paths)` registers one handler at
            # several dispatch paths in one call — and since extractor
            # capability 9.15 that array carries its own `elements` (2O Task
            # 13). `channels_of` reads them, one destination tuple per
            # registered path, and answers `channel_of`'s single verbatim
            # tuple for every slot that is not an array; the loop below
            # already mints one row per tuple.
            #
            # `url_arg` deliberately does NOT get the same treatment: an
            # address is one URL per call in every catalog shipped, no
            # `url_arg` position is varargs, and CP-2's peer/path split has no
            # meaning applied element-wise to an array nobody has measured.
            destinations = (
                channels_of(matched.url_argument)
                if _channel_declared(matched.method)
                else [read_destination(matched.url_argument)]
            )
            # **AN ASSEMBLED ADDRESS IS THE CATALOG'S OWN POSITION, SO IT NEEDS NO
            # DECLARATION** (spec 2026-10-18 §2, `OI-143`). Every branch above consults the
            # walk only where the row declares a hop — `channel_via` — and that gate is
            # right for a hop and wrong for a join: `channel_via` says the value lives on
            # some OTHER call's argument, which a catalog must say because a hop moves the
            # value to a position the row never named. A `concat` is neither. The catalog
            # already named THIS position and the operands are the concat site's own
            # arguments, so there is nothing left for a declaration to permit. **A call's
            # result at the named position is read the same way** (rulings R17, R19, plan 3):
            # the walk follows its `source` to the producing call, which an identity entry or
            # a read body states or does not, and it answers `unresolved` where neither does.
            # Url and channel rows alike; `test_call_result_arguments` pins both.
            #
            # **This was found and fixed in `fluent` on 2026-10-17 and never carried here**,
            # which is the whole of `OI-143`: `apolloconfig/apollo` funnels 64 calls into
            # `restTemplate.exchange(parseHost(service) + path, …)` — a `single_call` row —
            # and published 8 addressless rows where 64 carry a real path.
            #
            # **With NO identity entries**, exactly as `fluent` asks: an `identified_by`
            # entry says what a value STANDS FOR while a join renders text as an ADDRESS,
            # and the two part company (`String.valueOf(x)` is `x.toString()`, so a
            # destination whose identity is `"orders"` renders as a vendor debug string —
            # `OI-142`). An empty table holds this arm to text the code states.
            #
            # **The literal read stays first**, so this can only ADD an answer: a `concat`
            # is never a `string`, and the 2F field ladder has already replaced a
            # config-fed field with its expression above, so neither reaches here.
            #
            # **Read from the row's OWN declared position**, re-read here rather than
            # taken from `url_argument`: that variable may have travelled — a
            # `lambda_arg` row's address lives in a synthetic method whose frame is not
            # this `site`'s, and a `default_address` row's came off the receiver's
            # configuration. Walking `site` for either would resolve a slot of the wrong
            # call. A `concat` is never a `field`, so the 2F ladder above cannot have
            # replaced it, and this re-read is the same argument the literal read saw.
            # **AND THE SAME ARGUMENT FOR A VALUE HELD IN A BINDING** (spec
            # 2026-10-18-the-sixth-edge-design.md): a `field` argument is not a hop either.
            # The catalog named this position, the value was written into that binding
            # somewhere in this module, and the walk's sixth edge is what reaches it — so a
            # row declaring `channel_arg`/`url_arg` and no `channel_via` consults the walk
            # for a field read exactly as it does for a concat. Without this the edge
            # changes nothing a reader sees: `kafkaTemplate.send(topic, payload)` publishes
            # no destination however well the walk can answer, because nothing asks it.
            #
            # **The 2F ladder still answers first**, and that ordering is what keeps every
            # shipped row still: where `address_argument` replaced the field with its
            # configuration expression, `url_argument` is a `string` here and neither this
            # arm nor the concat one is reached.
            declared_url = matched.method.get("url_arg", matched.method.get("channel_arg"))
            url_slot = _written_slot(matched.site, declared_url)
            assembled_kinds = (_CONCAT, _FIELD)
            if (
                url_slot is not None
                # **The address must be at THIS site's declared position**, and the two
                # exclusions are what makes that true rather than assumed. A `lambda_arg`
                # row's address lives in a synthetic method whose frame is not this
                # `site`'s (W57's Critical, one layer out), and a `default_address` row's
                # came off the receiver's configuration rather than any argument. Walking
                # `site` for either resolves a slot of the wrong call.
                and _LAMBDA_ARG not in matched.method
                and not matched.configured
                and isinstance(matched.url_argument, dict)
                and (
                    matched.url_argument.get("kind") in assembled_kinds
                    # **A merge a test chose between** (design 2026-12-03 §4c.1): the walk
                    # reads each candidate on its own path, where its test holds.
                    or (
                        matched.url_argument.get("kind") == _MERGE
                        and any(
                            candidate.get("guards") is not None
                            for candidate in matched.url_argument.get("candidates") or ()
                        )
                    )
                    # **A call's result is a value the walk can state** (R17): the argument
                    # names the call that made it (`source`), as a `concat` names its pieces.
                    or (
                        matched.url_argument.get("kind") == _UNRESOLVED
                        and matched.url_argument.get("source") is not None
                    )
                )
            ):
                values = per_run.value_index()
                # One tuple per DISTINCT destination, as the `channel_via` branch above:
                # several paths routinely agree about this slot (§1c), and 64 callers
                # handing in 64 paths are 64 destinations while two paths reading the same
                # path are one. Rows stay distinct per caller downstream — `caller` is in
                # the dedup key (F5 §6.1, W27's fix).
                # `channel_of_answer` for a channel row and `url_of_answer` for a url one
                # — the same split `read_destination` makes above, and for the same reason:
                # a destination is an opaque identity kept whole, never a URL to split.
                read_answer = (
                    channel_of_answer if _channel_declared(matched.method) else url_of_answer
                )
                method_slot = matched.method.get("method_arg")
                # **Whether either slot the row reads is one of several branches** (ruling 7):
                # a `narrowed` verb or path makes the row `narrowed`, decided per binding
                # because `with_authority` below re-derives the resolution from the text.
                verb_slot = (
                    None if matched.verb is not None else _written_slot(matched.site, method_slot)
                )
                walked = list(
                    dict.fromkeys(
                        (
                            matched.verb
                            if verb_slot is None
                            else _verb_from_answer(
                                binding.slots.get(verb_slot), matched.method.get(_METHOD_CASE)
                            ),
                            read_answer(binding.slots.get(url_slot)),
                            _is_narrowed(binding.slots.get(url_slot))
                            or (
                                verb_slot is not None and _is_narrowed(binding.slots.get(verb_slot))
                            ),
                            _inexact_but_whole(binding.slots.get(url_slot), read_answer),
                        )
                        for binding in resolve_site(workspace, matched.site, values, ())
                    )
                )
                # The walk may never take an answer away. Where it reached nothing the
                # literal read above stands, which for a `concat` is the addressless row
                # this engine has always derived.
                answered = [
                    (row_verb, found, narrowed, inexact)
                    for row_verb, found, narrowed, inexact in walked
                    if found[1] is not None
                ]
                if answered:
                    # **The PEER is its own question** (`OI-138` cause 3). The walk above is
                    # handed NO identities on purpose, so an address assembled from an object
                    # answers the text the code states and nothing an identity claims. Who is
                    # CALLED is asked separately, of the first operand alone, and only an
                    # answer that yields an authority is taken — the user's ruling of
                    # 2026-10-17, "peer and path from separate evidence".
                    walked_pairs = [
                        (
                            row_verb,
                            _narrowed_if(
                                with_authority(
                                    found,
                                    matched.url_argument,
                                    str(matched.site["caller"]),
                                    workspace,
                                    values,
                                    catalog.value_model or (),
                                    inexact,
                                ),
                                narrowed,
                            ),
                        )
                        for row_verb, found, narrowed, inexact in answered
                    ]
                    walked_inexact = [inexact for *_, inexact in answered]
                    # **A candidate of a merge a test chose is a path of its own** (design
                    # 2026-12-03 §4c.1; "enumerable is exact"): where the walk reads no address
                    # for one, its row is the one the literal read gives, beside the others,
                    # never dropped for them (`if url is None: url = DEFAULT`, `url` from
                    # configuration).
                    if matched.url_argument.get("kind") == _MERGE:
                        unread = [
                            (row_verb, destination)
                            for row_verb in dict.fromkeys(
                                row_verb for row_verb, found, _, _ in walked if found[1] is None
                            )
                            for destination in destinations
                        ]
                        walked_pairs += unread
                        walked_inexact += [False] * len(unread)
                    destinations = [destination for _, destination in walked_pairs]
        response_argument = _arg_at(matched.arguments, matched.method.get("response_arg"))
        # `direction` on a row overrides the catalog's own declared
        # direction (D02 §2) — Pub/Sub's `subscribe` is inbound even inside
        # an otherwise outbound file.
        row_direction = matched.method.get("direction", catalog.direction)
        # An inbound row's deriving method is the consumer, not the caller
        # (D02 §2): it lands in `handler`, and `caller` stays NULL — the
        # same handler/caller split `derive_endpoints.sql` keeps for the
        # annotation-driven styles, applied here per row rather than per
        # catalog.
        inbound = row_direction == "inbound"
        # Computed once, outside the destinations loop: neither depends on
        # `peer`/`path`/`url_resolution`, and `argument_descriptor` appends
        # to the shared `referenced` accumulator (deduped downstream,
        # `contracts.py`'s own `list(dict.fromkeys(...))`), so calling it
        # once per row rather than once per destination tuple keeps that
        # list from carrying the same shape root once per topic.
        request_shape = argument_descriptor(
            matched.body_argument, matched.facts, per_run.carrier_rules
        )
        # The identity rule already resolved the DECLARED type of the argument
        # handed over, so the payload is known even though the argument itself
        # is a bare `parameter` naming no value (`_UNREAD_KINDS`). Describing
        # it here rather than declaring `body_arg` beside the rule is what
        # keeps the row `resolved`: a declared `body_arg` over a parameter is
        # a capture that failed (I1), and it would fail on exactly the rows
        # whose payload this pass DID read.
        if request_shape is None and identity_type is not None:
            request_shape = _payload_descriptor(
                _bare_reference(identity_type),
                per_run.carrier_rules.rules,
                per_run.carrier_rules.enums,
                per_run.referenced,
                per_run.carrier_rules.rules.wrappers,
            )
        response_shape = argument_descriptor(
            response_argument, matched.facts, per_run.carrier_rules
        )
        # One row per destination tuple (the same multi-topic precedent
        # `annotation_driven.engine._derive_replies` already keeps for a listener's
        # declared reply destinations) — every row shares the same verb/body
        # /response captures; only the destination itself varies.
        minted = (
            walked_pairs
            if walked_pairs is not None
            else [(matched.verb, destination) for destination in destinations]
        )
        # **A relative address joins the client's base** (spec 2026-10-26 §3g item 2), and an
        # address one of several parts is kept unjoined (item 4). Only for a catalog declaring
        # either, so every other row is minted exactly as before.
        if per_run.client_base is not None or _ADDRESS_PARTS in matched.method:
            if per_run.client_base is not None:
                per_run.value_index()
            minted = [
                (
                    row_verb,
                    _sent_to(
                        destination,
                        matched.site,
                        matched.method,
                        per_run.client_base,
                        workspace,
                        per_run.values,
                        inexact,
                    ),
                )
                for (row_verb, destination), inexact in zip(
                    minted, walked_inexact or [False] * len(minted), strict=True
                )
            ]
        for row_verb, (peer, path, url_resolution) in minted:
            # 2O design §8: identity is the URL the framework serves, so the
            # path is canonicalized HERE — before the dedup key below is built
            # from it, and before the row is written. `domain/paths.py` states
            # the rule, what it refuses to touch (a whole address, a
            # placeholder-bearing composition), and why the gate is INBOUND
            # `http` alone (ruling R8).
            #
            # `row_direction`, never `catalog.direction`: a `methods` row may
            # override its catalog's direction (above, and live vocabulary —
            # `jakarta-jms.yml` declares both in one file, `spring-pubsub.yml`
            # makes `subscribe` inbound inside an outbound catalog), and the
            # direction this row is WRITTEN with is the one R8 rules on. The
            # column below and the dedup key both read `row_direction`; a gate
            # reading anything else would answer about a different row than
            # the one being minted.
            if path is not None and serves_urls(catalog.protocol, row_direction):
                path = canonical_http_path(path)
            # **The query string is not part of the address** (`OI-151`), off HERE: after the
            # canonicaliser and before the dedup key, which is built from the path and must be
            # built from the one the row publishes. `fluent` makes the same call at the same
            # point in its own loop, through the same function — `OI-144`'s lesson about two
            # engines and one piece of evidence.
            path, query = query_entries(path)
            # Checkpoint ruling I1: any DECLARED capture that failed to
            # resolve drops the *row's* resolution, even when the url itself
            # read fine — `path` still carries the known template regardless
            # (it is the url's own answer, untouched by a body/response
            # capture's own failure), but a resolved row promises every
            # declared capture was read, not only the url. `path` stays
            # NULL-safe: this only ever narrows resolution from `resolved`
            # to `unresolved`, never the other way. A `record_arg` row's own
            # payload is exactly as "declared" as a `body_arg` row's
            # (`body_declared` stands in for either), so a linked
            # constructor whose payload slot could not be read narrows this
            # row's resolution the same way.
            captures_read = (
                (row_verb is not None or matched.verbless)
                # The descriptors are what these captures PRODUCED, and passing them is
                # what stops a row claiming a read failure over a column that was read
                # (`OI-77`, W43's review).
                and _capture_resolved(matched.body_declared, matched.body_argument, request_shape)
                and _capture_resolved(
                    matched.method.get("response_arg") is not None,
                    response_argument,
                    response_shape,
                )
            )
            # **THE ROW CARRIES THE ADDRESS'S OWN WORD** (spec 2026-10-18 §5), where it
            # used to recompute `resolved`/`unresolved` from it. The two agree on both
            # words the readers answered before, and the pass-through is what lets `url_of`
            # add a third: `partial`, for an address the walk assembled and read part of —
            # `{}/services/admin`. `resolved` would promise the whole address and
            # `unresolved` denies the half that WAS read, which is what made real paths
            # invisible.
            #
            # I1's rule is untouched and is the other half of the condition: every declared
            # capture must still have read, so `partial` is a statement about the ADDRESS
            # and never a licence for an unread body.
            resolution = (
                url_resolution
                if captures_read and url_resolution != str(Resolution.UNRESOLVED)
                else str(Resolution.UNRESOLVED)
            )
            if position in per_run.unowned_paths:
                resolution = weaker(resolution, str(Resolution.PARTIAL))
            elif position in per_run.branched_paths:
                resolution = weaker(resolution, str(Resolution.NARROWED))
            # Only a *whole* resolved wire identity dedups, so an unreadable
            # verb keeps each row its own for the same reason an unreadable
            # url does: `NULL = NULL` is unknown in the table this batch is
            # inserted into, and two calls whose verbs nobody could read are
            # not known to be the same call. A verbless row dedups on
            # `(protocol, row_direction, path)` alone — there is no method to
            # distinguish them by — hence `verb or ""` rather than `verb`:
            # every shipped HTTP row declares `http_method` or `method_arg`,
            # so `verbless` is always False and `verb` is never None
            # wherever this key is built for them, making `verb or ""` equal
            # to `verb` and this change a no-op for those catalogs; likewise
            # no shipped row declares its own `direction`, so `row_direction`
            # is always `catalog.direction` there too.
            row = {
                "protocol": catalog.protocol,
                "direction": row_direction,
                "method": row_verb,
                "path": path,
                "handler": matched.caller if inbound else None,
                "caller": None if inbound else matched.caller,
                "peer": peer,
                "handler_signature": None,
                "resolution": resolution,
                "evidence": "compiler",
                "catalog_id": catalog.id,
                "request_shape": request_shape,
                "response_shape": response_shape,
                "consumes": None,
                "produces": None,
                "path_kind": None,
                "method_kind": None,
            }
            if path is not None and (matched.verb is not None or matched.verbless):
                # F5 §6.1 rule 1 (W27 fix): `caller` and `peer` are IN the key. Without
                # them `seen` spans the whole module, so a second caller reaching one
                # path was dropped outright — measured on a two-caller probe, two hosts
                # (`alpha.internal`, `bravo.internal`) and one path derived ONE row with
                # `bravo` gone: no row, no peer, no gap, no question. That is the RC-5
                # defect W27 removed from the inbound/outbound merge, in this engine, and
                # with a worse failure mode — the merge at least carried the caller onto
                # the surviving row.
                #
                # "Collapse only within one caller, where both sides are observable"
                # (§6.1): one method calling one target twice is still one row, because
                # the caller and the peer are equal there.
                key = (catalog.protocol, row_direction, row_verb or "", path, matched.caller, peer)
                if key in per_run.seen:
                    # One identity read on several paths: the strongest word stands. An exact
                    # path proves the value; a path read on routes not told apart (or less)
                    # approximates the same value and adds nothing.
                    kept = per_run.seen[key]
                    if weaker(kept["resolution"], resolution) != resolution:
                        # The stronger row's CONTENTS, so its word never sits over columns the
                        # other site left unread; the kept row keeps its place in the output.
                        kept.clear()
                        kept.update(row)
                    continue
            # Below the dedup `continue`: a row the key already saw writes no second copy
            # of its own query parameters either. **Masked HERE, where the value is read**,
            # which is `schema.sql`'s invariant and the reason `query_entries` hands back
            # pairs rather than rows — `?access_token=sk-live-…` is an ordinary way to write
            # an outbound call, the redactor keys on the parameter's own name, and this table
            # is exported whole.
            for name, value in query:
                per_run.metadata.append(
                    {
                        "protocol": catalog.protocol,
                        "direction": row_direction,
                        "method": row_verb,
                        "path": path,
                        "caller": matched.caller,
                        "kind": QUERY_KIND,
                        "name": name,
                        "value": None if value is None else _REDACTOR.redact_value(name, value),
                        # An unread value is `unresolved` and not a missing entry: *this call
                        # sends a `petId` parameter whose value we could not read* is a
                        # different statement from *it sends none*, which is the distinction
                        # the trust columns exist for (`fluent.side_rows.metadata_row`).
                        "resolution": str(
                            Resolution.UNRESOLVED if value is None else Resolution.RESOLVED
                        ),
                        "evidence": "compiler",
                        # An entry a call SENDS enforces nothing (spec 2026-09-19 §5a), and
                        # the key is present because a row missing a declared struct key takes
                        # the per-value retry route the pipeline test forbids.
                        "requirement": None,
                    }
                )
            per_run.rows.append(row)
            if path is not None and (matched.verb is not None or matched.verbless):
                per_run.seen[key] = row

    workspace.derive("call_endpoints", rows=per_run.rows)
    # After the endpoints, never before, and empty writes nothing — `fluent`'s rule and
    # `record_open_questions`' discipline. The RESET is the pipeline's, once per resolve:
    # several passes write this table and a reset owned by any one of them would erase
    # whichever ran first.
    if per_run.metadata:
        workspace.derive("endpoint_metadata_insert", rows=per_run.metadata)


def _matched(per_run: SingleCallRun, position: int) -> Matched | None:
    """The call site at `position` matched to the catalog row it calls, with what its
    arguments write; None where the site is on no owner of the catalog or matches no row."""
    site = per_run.call_sites[position]
    if position in per_run.bound_owner:
        site = {**site, "owner": per_run.bound_owner[position]}
    if (
        site["owner"] not in per_run.owners
        and (site["owner"], site["name"]) not in per_run.inherited
    ):
        return None
    arguments = site["arguments"]
    method = _matching_method(per_run.methods, site["name"], site[_DESCRIPTOR], arguments)
    if method is None:
        return None
    # A row declaring neither `http_method` nor `method_arg` is verbless
    # by declaration (D02 §2) — a topic has no verb. Its `verb` reads
    # None too (`_verb_of` finds neither key), but that must not read as
    # I2's "the verb could not be captured": `verbless` tells the two
    # apart wherever `verb is not None` alone would otherwise stand in
    # for "a verb was declared and read".
    verbless = "http_method" not in method and "method_arg" not in method
    # NULL rather than dropped (I2): a call site matching the catalog's
    # own `owner` and `methods` IS an outbound call, and a verb the
    # scanner could not read — an `HttpMethod` arriving as a parameter
    # rather than as an enum constant — is one capture failing, exactly
    # like an unreadable url. Dropping the row would make "this method
    # calls something over HTTP" disappear on the strength of the one
    # column nobody could fill; `method` NULL on an `unresolved` row
    # says it instead (D02 §2's unresolved-is-an-answer).
    verb = _verb_of(method, arguments)
    caller = str(site["caller"])
    facts = CallFacts(
        supertypes=per_run.supertypes,
        caller_call_sites=per_run.by_caller.get(caller, []),
        referenced=per_run.referenced,
        caller_parameters=per_run.caller_parameters.get(caller, ()),
    )
    if "record_arg" in method:
        # `record_arg` names an argument whose *linked constructor*
        # carries both identity and payload (D02 §2, Task 7) —
        # `send(ProducerRecord)`'s one argument is the record, not the
        # topic or the value. `_validate_methods` already refused a row
        # declaring `record_arg` alongside `url_arg`/`channel_arg`/
        # `body_arg`/`response_arg`, so this is the row's only source
        # for both.
        record = _arg_at(arguments, method["record_arg"])
        url_argument, body_argument = _record_arguments(record, per_run.record_wrapper_args, facts)
        # `record_arg` is always a declared position (the row is only
        # reached here because it has one) — always True, the same
        # sentinel a `body_arg` row's own presence check collapses to.
        body_declared = True
    else:
        # `channel_arg` is `url_arg`'s alias for a destination-shaped
        # identity (D02 §2) — `_validate_methods` already refused a row
        # declaring both, so at most one of the two is ever present
        # here.
        url_argument = _first_written(arguments, method.get("url_arg", method.get("channel_arg")))
        body_argument, body_declared = _body_of(arguments, method.get("body_arg"))
        if _LAMBDA_ARG in method:
            # THE DESTINATION IS INSIDE THE ARGUMENT (`OI-74`, W57).
            # `sqsTemplate.send(to -> to.queue("shipments-lambda").payload(event))`
            # hands the whole send over as one builder lambda, so every
            # position this row could name at the call site is the lambda
            # itself. The queue name is a string literal in the synthetic
            # method that lambda compiled to, and the fact stream records it
            # there under the symbol the argument names.
            lambda_url, lambda_body, lambda_caller = _lambda_arguments(
                method, arguments, per_run.bare_callers, per_run.by_caller
            )
            if lambda_url is not None:
                url_argument = lambda_url
            if lambda_body is not None:
                body_argument = lambda_body
            body_declared = body_declared or any(
                "body_arg" in step for step in method[_LAMBDA_STEPS]
            )
            # AND THE FRAME MOVES WITH THEM (W57 review, Critical 1). Every
            # value these arguments refer to — a `parameter` INDEX, a `source`
            # VALUE ID — is scoped to the SYNTHETIC METHOD and not to the
            # method that wrote the lambda. Read against the enclosing
            # caller's frame, `parameter` 0 resolved to the ENCLOSING method's
            # first parameter, and the send published a payload contract it
            # never carries at `resolved`. The two frames line up only by
            # luck: javac makes captured locals the synthetic method's LEADING
            # parameters, so the fixture's own case agrees and a method with
            # one unrelated parameter in front does not.
            #
            # Swapping the frame WHOLESALE is sound because a `lambda_arg` row
            # reads nothing at the call site at all: `_validate_methods`
            # refuses it beside every outer position, so no argument left here
            # belongs to the enclosing frame.
            if lambda_caller is not None:
                facts = CallFacts(
                    supertypes=per_run.supertypes,
                    caller_call_sites=per_run.by_caller.get(lambda_caller, []),
                    referenced=per_run.referenced,
                    caller_parameters=per_run.caller_parameters.get(lambda_caller, ()),
                )
    # 2I design §4, form 2: a row that names no address position at all
    # takes the one this client type was CONFIGURED with — the address is
    # a property of the receiver, set once, and the call carrying none is
    # not a call without an address. Only where the catalog declares the
    # word AND the row names no position of its own: a declared position
    # is the call's own answer and always wins.
    configured = per_run.default_address is not None and not (
        {"url_arg", "channel_arg", "record_arg", _LAMBDA_ARG} & method.keys()
    )
    if configured:
        declaring = _declaring_type(caller)
        url_argument = None if declaring is None else per_run.configured_addresses.get(declaring)
    address_declared = configured or bool({"url_arg", "channel_arg", _LAMBDA_ARG} & method.keys())
    # `channel_arg` aliases `url_arg` in the grammar but not in the
    # READER (final review, IMPORTANT): a destination is an opaque
    # expression, never a URL to split. SQS's canonical destination is a
    # whole queue URL, and `url_of` would turn it into a fabricated peer
    # plus a truncated path. `_validate_methods` already refused a row
    # naming both, so this test is unambiguous.
    #
    # `channel_via` (Task 7) reads the destination off the call that
    # PRODUCED the argument instead of the argument's own position —
    # `session.createProducer(session.createQueue("raw-audit"))`'s topic
    # lives on `createQueue`'s own argument, never `createProducer`'s —
    # and it may read several channel identities off that one linked
    # call (`all_strings`). `linked_channels` always returns a list, so
    # this collapses to the same one-tuple list the non-`channel_via`
    # case builds by hand.
    #
    # The ladder is a LADDER, not an either/or (2E-prep Task 12 fix
    # round 1, unifying this with `interface_implementation`'s own
    # ladder, D02 §2's own new `channel_via` paragraph): a
    # `channel_via`-declared row still tries the
    # literal read FIRST, through the SAME reader (`channel_of`/`url_of`)
    # the non-`channel_via` branch below uses — some APIs genuinely
    # overload a destination-taking method with both a literal-string
    # and a linked-instance form — and only falls back to the linked
    # call when the literal itself did not resolve. Fixture-neutral for
    # every catalog shipped so far: `jakarta-jms.yml`/`kafka-consumer.yml`'s
    # own `channel_arg` positions are never themselves string literals
    # (a `Queue`/`Collection` instance, always linked), so the ladder's
    # first rung never fires there and every frozen row is unchanged.
    #
    # An address argument the scanner read as a FIELD (D00 §5, 2F) climbs
    # the field ladder first (`address_argument`, 2F design §4): where the
    # catalog's own `field_sources` block lets it name the configuration
    # expression behind that field, the argument is replaced by that
    # expression as a string literal, and every rung below — the literal
    # read, `channel_via`, CP-2's split — behaves exactly as it does for a
    # url written at the call site. Where it cannot, the argument is
    # untouched and this is the pre-2F path unchanged.
    url_argument = address_argument(url_argument, per_run.field_sources, facts, caller)
    return Matched(
        position=position,
        site=site,
        arguments=arguments,
        method=method,
        verbless=verbless,
        verb=verb,
        caller=caller,
        facts=facts,
        url_argument=url_argument,
        body_argument=body_argument,
        body_declared=body_declared,
        configured=configured,
        address_declared=address_declared,
    )
