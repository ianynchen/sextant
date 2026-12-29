"""Splits a captured URL into the row's peer, path and query."""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.value_index import (
    EXPRESSION,
    LITERAL,
    STRING,
    Answer,
    ValueIndex,
)
from sextant.application.resolve.values import resolve_site
from sextant.domain.closed_sets import Resolution
from sextant.domain.config_keys import carries_expression
from sextant.domain.redaction import authority_without_userinfo

# The scheme is OPTIONAL, which admits RFC 3986 §4.2's scheme-relative reference
# (`//authority/path`) beside an absolute URL. The walk writes that form when it joined
# an AUTHORITY to a path and knows where the boundary is but not the scheme — a service
# name from a discovery lookup (`OI-142`). Without it the join reads as a relative path
# and the peer column is lost; with it, one splitter still answers both.
_ABSOLUTE_URL = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.\-]*:)?//(?P<authority>[^/]*)(?P<path>/.*)?$")

# RFC 3986 §3.2: `authority = [ userinfo "@" ] host [ ":" port ]`, and the peer is the
# service a call reaches — host and port. A credential written into the URL is never part of
# WHICH service that is, so it is dropped HERE, where a URL becomes a peer and the shape is
# known (`authority_without_userinfo`): kept, it sat in `endpoints.peer` as
# `svc:s3cret@billing.internal`, a shape with no scheme in front of it, which the exits'
# userinfo rule (anchored on `scheme://`) never matched — so the workspace, the document and
# the bundle all carried the password (found 2026-10-23).


def split_url(url: str) -> tuple[str | None, str]:
    """Checkpoint ruling CP-2: an absolute URL (a `scheme://` capture)
    splits generically into its authority — the peer — and its path
    component; a relative url string stays path-only, peer NULL, because the
    base address then lives in builder code no call-site literal ever names.
    """
    match = _ABSOLUTE_URL.match(url)
    if match is None:
        return None, url
    return authority_without_userinfo(match.group("authority")), match.group("path") or ""


def url_of(argument: dict[str, Any] | None) -> tuple[str | None, str | None, str]:
    """One row's `peer`, `path` and `resolution` from its url argument: a
    `string` argument's value is the template verbatim — placeholders and
    all, because the template is the wire identity — split into peer/path by
    CP-2's rule; anything else (never captured at all, or captured but the
    wrong kind — a `uri` step whose argument is a `lambda`, the uriBuilder
    form — or a positional slot the call site never filled) still derives
    the row, path NULL, resolution `unresolved`: D02 §2's "this method calls
    something over HTTP" is true and useful on its own.

    **An `expression` carrying a HOLE is the third answer** (spec 2026-10-18 §5,
    `OI-143`): the walk assembled this address from several pieces, read some of them and
    printed the rest as `{}`. `apolloconfig/apollo` is why — its own HTTP wrapper calls
    `restTemplate.exchange(parseHost(service) + path, …)`, so 64 call sites hand in a real
    path behind a host nobody can read, and `unresolved` published all 64 as
    "somewhere unknown" with the paths discarded.

    * **`partial`, not `resolved`**, because part of this address was never read, and not
      `unresolved`, because part of it WAS. D00 §4's set already holds the word.
    * **the peer only where the authority carries no hole and no placeholder.**
      `http://host/{}/x` yields peer `host`; `{}apps/{appId}` yields peer NULL, since an
      authority half-read is not an authority. That is `carries_expression`'s own refusal
      (below) in one more notation.
    * **a hole is required.** An `expression` with none is a `${…}` address, which reads
      exactly as it did before.
    * **and TEXT is required beside the hole.** `{}{}` carries no address at all — two
      runtime values and nothing the code states — so publishing it at `partial` would
      claim a read that did not happen, which is precisely the false positive spec §7
      names as this work's own risk. Measured, not predicted: Apollo's
      `parseHost(service) + path` publishes exactly that template, and the first run of
      this change put it in the document as a partly-known address. Such a row stays
      `unresolved` with `path` NULL, which is what it has always been.

    A `path` holding `{}` is a statement that part of the address was read, NOT an exact
    address — stated here because the linking tier is unwritten, and a stitcher that
    matched it as literal text would join two rows on a `{}` they share.
    """
    if argument is None or not isinstance(argument.get("value"), str):
        return None, None, str(Resolution.UNRESOLVED)
    text = str(argument["value"])
    if argument.get("kind") == "string":
        peer, path = split_url(text)
        # A whole text the walk read on routes not told apart (`_one_assembled`).
        return (
            peer,
            path,
            str(Resolution.PARTIAL if argument.get("inexact") else Resolution.RESOLVED),
        )
    if argument.get("kind") == EXPRESSION and holes(text) and _without_holes(text):
        peer, path = split_url(text)
        # **Whether the AUTHORITY went unread**, which is the first of `partial`'s two
        # causes and cannot be read back off the path afterwards. Both arms below set it,
        # and the second one is why it has to be a variable rather than a test on the
        # finished text: `"http://" + host + "/orders"` with `host` a parameter the facts
        # name assembles `http://{serviceHost}/orders`, whose peer is nulled here for
        # carrying a hole and whose PATH is then the perfectly clean `/orders`. Judging by
        # the path alone would publish that as a resolved RELATIVE call on a configured
        # base url — an address the code never wrote.
        authority_unread = False
        if peer is not None and (holes(peer) or carries_expression(peer)):
            peer = None
            authority_unread = True
        leading = holes(path)[:1] if path is not None else ()
        if path is not None and leading and path.startswith(leading[0]):
            # **A LEADING hole is the HOST, and it is named `<host>`** (ruled by the user
            # 2026-10-18). `parseHost(service) + "/health"` leaves nothing before the first
            # `/`, so the unread half is the authority — and a bare `{}` there can mean
            # anything, which is why the ruling was to say WHICH half is missing.
            #
            # An INTERIOR hole is named too, but after the VALUE that fills it
            # (`/owners/{ownerId}/pets` — `OI-153`, `elements._named_hole`), because there the
            # name is the route's own variable and makes the caller's row comparable with the
            # server's. In the authority position a local name says nothing about WHO is
            # called, which is why the walk leaves a leading hole anonymous and this renames
            # it. Matched through `holes` rather than against `{}` so the two stay one rule
            # if that ever changes.
            path = UNREADABLE_HOST + path[len(leading[0]) :]
            authority_unread = True
        # **`resolved` means NOTHING about the destination went unread** (ruled by the user
        # 2026-10-19), and a hole-bearing template can satisfy that. `partial` keeps exactly
        # the two causes it was born for — the authority went unread, or a PIECE of the path
        # did — and a NAMED hole is neither: `/owners/{ownerId}/pets` is the route's own
        # variable, read off the signature the compiler recorded, and it is the same text
        # `customers-service` publishes for the same route from its own `@PostMapping`.
        #
        # The word already behaved this way for a LITERAL template — `.uri("http://
        # customers-service/owners/{ownerId}", ownerId)` has always read `resolved` — so
        # before this the same address resolved or not according to whether the programmer
        # wrote the variable inside the string or concatenated it, which is not a fact about
        # the destination. Measured: 3 rows on real code and 4 on the fixtures move to
        # `resolved`; nothing moves the other way, and every `<host>` row stays `partial`.
        unread_piece = HOLE in (path or "")
        # And a template the walk read INEXACTLY (rule 9, OI-498) is no surer than `partial`,
        # as a whole text read so is above.
        unsure = authority_unread or unread_piece or bool(argument.get("inexact"))
        return peer, path, str(Resolution.PARTIAL if unsure else Resolution.RESOLVED)
    return None, None, str(Resolution.UNRESOLVED)


# The walk's own spelling for a hole nothing filled (`terms.HOLE`), which is what the
# recipe's `\u0001` prints as. Compared here rather than imported so that the two layers
# stay separable; `test_a_hole_is_spelled_the_way_the_walk_spells_it` is the gate
# that keeps the two spellings one. Exported, so no other module keeps a spelling of its own:
# `inbound_routes.is_unrooted` asks whether a path starts with one, and `fluent.addresses`
# puts one in place of `<host>` once the call's own `host`/`port` captures read the host.
HOLE = "{}"
# D00 §5's kind for an address the code ASSEMBLES, read here by `authority_of` for the same
# reason the engines read it: the operands are the concat site's own arguments.
_CONCAT = "concat"
# The walk's own word for an answer that names WHO is called rather than WHERE (`values`'
# `_AUTHORITY`). Spelled here for the reason `HOLE` is: the two layers stay separable, and
# `test_a_hole_is_spelled_the_way_the_walk_spells_it`'s sibling pins the pair.
_AUTHORITY = "authority"
# **What an unread HOST is published as.** Ruled by the user on 2026-10-18, against a bare
# `{}`: a hole has to say which half of the address was not read, or a reader can neither act
# on it nor tell it from a defect in this reader.
#
# **Angle brackets, not braces, and that is not cosmetic.** `{name}` is URI-template syntax
# in every framework modelled here — `{petId}`, `{ownerId}`, `{appId}` are variables the
# FRAMEWORK substitutes per request — and `derive_endpoints` reads variable names out of
# `{…}`. A `{host}` would be indistinguishable from a path variable called `host`, to a
# reader and to this repository's own passes. No framework here spells a path variable with
# `<>`. Exported rather than re-spelled, so the engines' copy cannot drift: once the peer is
# known by its own evidence the path no longer has an unread half, so the marker comes off
# (`with_authority`).
UNREADABLE_HOST = "<host>"

# **The kind a query parameter a CALL SENDS is recorded under** (`OI-151`).
#
# `query`, not `param`, and the difference is read rather than chosen. `request_requirements`
# states the rule for the vaguer word: "`param` only for the two APIs that cannot tell the
# query string from a form body" — Spring's `@RequestParam`, `params=`, and the Servlet's
# `getParameter`. An outbound URI template is not one of those APIs: `?petId={petId}` is the
# query string and nothing else, so recording it as `param` would say LESS than the class
# file does.
#
# The consequence, stated because it is a real one and lands on `M06`: a server's
# `@RequestParam("petId")` writes `kind=param` and an outbound row writes `kind=query`, so the
# two sides do not compare equal on `kind` alone. A client's `query` SATISFIES a server's
# `param` — `param` is the union of query and form — and that is a matching rule for the
# stitcher, not a reason to write the looser word here. `GAP-2` carries the pair.
#
# Exported so the two engines spell it once between them.
QUERY_KIND = "query"


def query_entries(path: str | None) -> tuple[str | None, tuple[tuple[str, str | None], ...]]:
    """`path` with its QUERY STRING lifted off, plus one `(name, value)` pair per parameter
    it carried — `value` None where the parameter's value was not read (`OI-151`).

    **The two sides of one call recorded the same contract two different ways.** A server
    declaring `@RequestParam("petId")` on `@GetMapping("pets/visits")` publishes `path`
    `/pets/visits` and an `endpoint_metadata` row naming `petId`; a client writing
    `.uri(host + "pets/visits?petId={petId}", …)` published `/pets/visits?petId={petId}` and
    no entry at all. Nothing is wrong at runtime — it is the same contract from both ends —
    but the two rows could not be compared on the address, so the linking tier would miss a
    link that is exact in the code, and a reader diffing the columns saw a mismatch that is
    not one. The outbound side now does what the inbound side already did.

        /pets/visits?petId={petId}  ->  /pets/visits  + ("petId", None)
        <host>?env={env}            ->  <host>        + ("env",   None)
        /x?a=1&b={y}                ->  /x            + ("a", "1"), ("b", None)

    **A value is read or it is not**, which each engine turns into the word its own
    `endpoint_metadata` rows already use: a hole-free value is the literal at `resolved`, a
    value carrying a hole or a `${…}` is NULL at `unresolved`. *This call sends a `petId`
    parameter whose value we could not read* is a different statement from *it sends none*.

    **This answers about the ADDRESS and nothing else — it builds no row and holds no
    redactor**, which is deliberate after a first version did both. A row's `value` must be
    masked by whoever READ it (`tables/endpoint_metadata.py`'s own invariant, and
    `test_every_origin_writing_endpoint_metadata_holds_a_redactor` enforces it per origin);
    a shared builder here would have let `single_call` write values it never masked and made
    that rule vacuous for the next origin. So the ADDRESS rule is shared — one answer about
    one piece of evidence, `OI-144`'s lesson — and each engine builds and masks its own row,
    which is what both already do for every other row they write.

    **Three refusals, each leaving the query ON the path rather than guessing.** Stripping a
    query this cannot describe would DELETE evidence the row had, which is worse than an
    address that is awkward to compare:

    * a parameter whose NAME carries a hole or a `${…}` — `?{}=1` names nothing, and an
      entry with no name is not a parameter;
    * a parameter written with no `=` at all — `?debug` states a parameter with no value,
      and neither `resolved` with a NULL value nor `unresolved` says that. No corpus or
      fixture carries one, so the word for it is not invented here (§8.1);
    * an empty name — `?=1`.

    Measured across the six pinned corpora and every built fixture: exactly TWO rows carry a
    query string, `api-gateway`'s `?petId={petId}` and `apollo-portal`'s `?env={env}`, and
    both are the first shape above. **A bounded under-report comes with it**: two calls from
    one caller differing ONLY in their query now share one address and dedup to one row with
    both sets of entries beside it, and nothing says which call sent which. Zero occurrences
    today — the two live rows are in different modules — and `OI-158` carries it.

    Costs nothing per `GUIDELINES` §8.7: string work on a path the engine already holds, no
    read and no query added.
    """
    if path is None or "?" not in path:
        return path, ()
    address, _, query = path.partition("?")
    if not query:
        return address, ()
    pairs: list[tuple[str, str | None]] = []
    for pair in query.split("&"):
        name, sign, value = pair.partition("=")
        if not sign or not name or holes(name) or carries_expression(name):
            return path, ()
        pairs.append((name, None if holes(value) or carries_expression(value) else value))
    return address, tuple(pairs)


def authority_of(
    argument: dict[str, Any] | None,
    caller: str | None,
    index: "ValueIndex",
    identities: "Sequence[Mapping[str, Any]]",
) -> str | None:
    """WHO an assembled address calls, asked as its own question — the peer for an address
    whose host this analysis could not render (`OI-138` cause 3, `OI-142` ruling 2).

    **Separate evidence, which is the user's ruling and not an implementation detail.** The
    PATH comes from the join, and the join is handed NO identity entries on purpose: an
    `identified_by` entry says what a value STANDS FOR, while a join publishes text as an
    ADDRESS, and for a destination identified as `"orders"` the rendered text is a vendor
    debug string — joining it would publish an address that never existed (`OI-142`, and
    the reason it recorded this as unclosable through the join). This function asks the
    other question instead, of the address's FIRST operand alone, and accepts only an answer
    that yields an AUTHORITY. Nothing an identity says ever reaches the text; the peer lands
    in the column built for it.

    Measured: `discoveryClient.getInstances("customers-service").get(0).getUri() + "/owners"`
    answers `customers-service`, so the row reads peer `customers-service`, path `/owners` —
    which is what `petclinic-genai`'s own document was missing.

    Returns None for everything else: an operand that resolves to a plain literal (the code
    stated it, and the join has it), to several answers (several peers for one call is not a
    peer), or to an identity that yields an `address`.
    """
    if argument is None or argument.get("kind") != _CONCAT:
        return None
    source = argument.get("source")
    # The method the concat happened IN, which each engine knows and this cannot infer: the
    # fluent engine captured the argument at some step of a chain (`captured_at`), while
    # `single_call` reads it off the matched site itself. `source` is a value id, and a value
    # id means nothing without the method it belongs to.
    if caller is None or source is None:
        return None
    produced = index.edges.producers.get((caller, int(str(source))), ())
    if not produced:
        return None
    site = index.calls.sites.get((caller, min(produced)))
    if site is None or not (site["arguments"] or []):
        return None
    # The FIRST operand, which is the only position an authority can occupy: an address
    # states who it calls before it states what it asks for, and `url_of` has already
    # established that the leading hole is the one it could not read.
    # **EVERY path must answer an authority, and they must all agree** — a comprehension
    # that FILTERED to the authority answers could not refuse anything, because the paths it
    # was meant to refuse were the ones it removed. MEASURED: a private `fetch(URI host)`
    # called once with a discovery lookup and once with a `URI` its own caller supplied
    # answers on two paths, and filtering published peer `customers-service` for both.
    #
    # One unread path is one call to somewhere this analysis cannot name, and a peer column
    # states who is called — not who is called sometimes. So an answer that is not an
    # authority literal refuses the whole question, which is `_through_receiver`'s rule
    # ("EXACTLY ONE, and that single condition is what makes an entry on `List.get` safe")
    # asked of a concat operand.
    bindings = resolve_site(index, site, identities)
    if not bindings:
        return None
    answers = set()
    for binding in bindings:
        answer = binding.slots.get(0)
        if (
            answer is None
            or answer.kind != LITERAL
            or answer.literal_kind != STRING
            or answer.yields != _AUTHORITY
        ):
            return None
        answers.add(str(answer.value))
    return answers.pop() if len(answers) == 1 else None


def with_authority(
    address: tuple[str | None, str | None, str],
    argument: dict[str, Any] | None,
    caller: str | None,
    index: "ValueIndex",
    identities: "Sequence[Mapping[str, Any]]",
    inexact: bool = False,
) -> tuple[str | None, str | None, str]:
    """`address` with its PEER filled where the host this analysis could not render names a
    service (`OI-138` cause 3).

    Only for a row that has a path and no peer — the host went unread, which `url_of` has
    already written `<host>`. The peer is then `authority_of`'s own answer and the path keeps
    coming from the join, which is handed no identities at all. One copy for both engines,
    because two engines giving two answers about one address is `OI-144`'s defect and this
    is the same evidence.
    """
    peer, path, resolution = address
    if peer is not None or path is None or not path.startswith(UNREADABLE_HOST):
        return address
    named = authority_of(argument, caller, index, identities)
    if named is None:
        return address
    # The host is no longer the unread half — the peer column carries WHO — so the marker
    # comes off and the path reads as the path it is.
    read = path.removeprefix(UNREADABLE_HOST) or "/"
    # **And the row says `resolved`**, because the reason it said `partial` has gone: the
    # authority was the unread half, and it has just been read from its own evidence. The
    # same rule `url_of` applies to a template it reads whole (2026-10-19) — `partial` only
    # for an authority nobody read or a PIECE of the path nobody read — asked once more here,
    # because this is the one place an authority becomes known after `url_of` has spoken.
    # A remaining anonymous hole still answers `partial`: `{}/services/{}` names its peer
    # and still does not state what it asks for. So does a template the walk read INEXACTLY
    # (rule 9): the peer is read, the text it came with was not read in full.
    return named, read, (resolution if HOLE in read or inexact else str(Resolution.RESOLVED))


# A hole the walk left in a template: anonymous (`{}`) or NAMED after the parameter that
# fills it (`{ownerId}` — ruled by the user 2026-10-18, `elements._named_hole`). Both are
# holes, and the distinction that matters here is against a CONFIGURATION placeholder:
# `${billing.host}` also ends in `}` and is NOT a hole but a deployment value the config
# join resolves per environment. So the `$` is excluded rather than matched, which is
# `carries_expression`'s own rule in the one notation a regex can state.
_HOLES = re.compile(r"(?<!\$)\{[^{}]*\}")


def holes(text: str) -> tuple[str, ...]:
    """Every hole in `text`, in order, as written."""
    return tuple(_HOLES.findall(text))


def _without_holes(text: str) -> str:
    """`text` with every hole removed — what must survive for a template to be saying
    anything at all (spec 2026-10-18 §3). `{}{}` states no address, and neither does
    `{a}{b}`: two runtime values and nothing the code wrote."""
    return _HOLES.sub("", text)


def url_of_answer(answer: "Answer | None") -> tuple[str | None, str | None, str]:
    """`url_of`, for a url position the backward value walk answered (spec 2026-10-18 §2).

    `channel_of_answer`'s sibling, and born for the same reason one commit later: an
    ASSEMBLED address is the catalog's OWN position rather than a hop, so an engine may
    resolve it through the walk with no `url_via` declaration — and then needs the url
    reader, not the channel one. `fluent` said there was "deliberately no `url_of_answer`
    to reach for" on 2026-10-17, correctly for that day: every answer it could take was a
    whole literal, so a `string` argument carried it. §3's partly-filled template is not a
    `string` and must not be written as one, which is what needs the second kind here.

    The two kinds, and nothing else is a url:

    * a `string` LITERAL — the whole address, read exactly as a literal at the call site;
    * an EXPRESSION — `{}`-bearing, which `url_of` publishes at `partial`.

    A `symbol`, an `int`, a `bool`, an `absent` and "no answer at all" are all
    `unresolved`, for the reasons `channel_of_answer` states one by one.
    """
    if answer is None:
        return None, None, str(Resolution.UNRESOLVED)
    if answer.kind == LITERAL and answer.literal_kind == STRING:
        peer, path, resolution = url_of({"kind": "string", "value": str(answer.value)})
        # **An INEXACT literal is a partly-known address** (spec 2026-10-21 merged values,
        # §3b): the text is the value the code states, reached through a merge whose root
        # it is, and what the call on that root did to it was never read. `partial` is the
        # word D00 §4's set already has for exactly that — "part of this address was read"
        # — and `resolved` would claim a rendering nobody checked.
        if answer.inexact and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.PARTIAL)
        # **A NARROWED literal is one of several addresses, the set complete** (ruling 7): a
        # branch between literals, and which one is sent is not known. `narrowed` is D00
        # §4's word for exactly that; `resolved` would claim this one is THE address.
        if answer.narrowed and resolution == str(Resolution.RESOLVED):
            resolution = str(Resolution.NARROWED)
        return peer, path, resolution
    if answer.kind == EXPRESSION:
        text = str(answer.value)
        if carries_expression(text) and not holes(text):
            # **A deployment-set value the code read by name** (`os.getenv("HOST")`, plan 3
            # Task 3): the walk stated the whole address, so it stays WHOLE in `path`, peer NULL,
            # as a `${…}` literal does (`test_an_absolute_base_with_an_embedded_placeholder_is_
            # never_split`), for the per-environment join to fill. Only a walked answer is
            # read so: `url_of`'s own `${…}` expression stays unresolved. A host the code
            # writes before the key is still the peer.
            peer, path = split_url(text)
            if peer is None or carries_expression(peer):
                peer, path = None, text
            return peer, path, str(Resolution.PARTIAL if answer.inexact else Resolution.RESOLVED)
        peer, path, resolution = url_of({"kind": EXPRESSION, "value": text})
        # An INEXACT template is no surer than `partial`, as the literal arm above says.
        if resolution == str(Resolution.RESOLVED) and answer.inexact:
            resolution = str(Resolution.PARTIAL)
        return peer, path, resolution
    return None, None, str(Resolution.UNRESOLVED)
