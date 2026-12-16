"""Answers a relative address against the base its client holds (spec 2026-10-26 §3c, §3g
items 1-3).

A library whose client holds a base address — Ktor's `defaultRequest { url("…") }` — sends a
relative call to the base JOINED with the call's own address, and the join is the library's
rule, not ours (DR-6). The parts live in one place each, so the `fluent` client catalog and
Task 6's `single_call` WebSocket and SSE catalogs share one copy of each: the key in
`client_base_key.py`, the options reader in `client_options.py`, the join in `url_join.py`,
and the base and the answer here:

- **`client_base_of`** (`client_base_key.py`), the key read and its shape refused at load. It
  says where the client sits at the call that issues it (`client_arg`), the configuration calls
  a base is set through (`ladder`, each with the argument holding its block), the call inside
  the last block that sets the base (`setter`), which join applies (`join`), and which other
  calls may move the base (`may_set_base`). All of it is catalog data: nothing here names a
  framework.
- **`join_url`** (`url_join.py`), the join itself, one rule per behaviour measured. A rule is
  named for what it does, never for the framework that does it (the source rules keep framework
  names out of code); the catalog that declares the join is where the framework is named.
- **`client_base`**, the base itself: the client's construction found by the value walk's
  producer reader (`values.producers_of`), then read through the declared ladder to the
  setter's string. It names no engine's types, so `fluent` and `single_call` call the same
  copy.
- **`against_client_base`**, what a relative address the code states becomes: the joined
  URL, a configuration base carried at `partial`, or the address kept at `unresolved` where
  no base is read or the join declines — one decision, which both engines render in their
  own row shape.

The key itself is declared once per CLIENT, not per catalog: a catalog names a model in
`client-models/` (`client_model:`) and states only its own `client_arg`, and the loader
merges the two (`ingress/catalogs/model_attachment.with_client_model`).
"""

import json
from collections.abc import Mapping
from typing import Any
from weakref import WeakKeyDictionary

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.value_index import (
    EXPRESSION,
    LITERAL,
    STRING,
    UNPACKED_SLOT,
    UNRESOLVED,
    ValueIndex,
    argument_slot,
)
from sextant.application.resolve.shapes.arguments import carries_expression
from sextant.application.resolve.shapes.call_facts import call_site_index
from sextant.application.resolve.shapes.client_base_key import (
    BASE_ARG,
    DEFAULT_PORTS,
    FROM_RECEIVER,
    READ_AT,
    matches_call,
)
from sextant.application.resolve.shapes.member_values import static_field_value
from sextant.application.resolve.shapes.url_join import (
    has_host,
    join_url,
    marks_query_or_fragment,
)
from sextant.application.resolve.values import (
    CYCLE,
    NON_ENUMERABLE,
    NOT_READABLE,
    RECEIVER,
    producer_paths,
    producers_of,
    resolve_positions,
)
from sextant.domain.closed_sets import Resolution
from sextant.domain.symbols import type_descriptor, with_descriptor

# The base each construction answers, per workspace for one resolve: `N` calls on one client
# read its construction once. Keyed on the workspace weakly, as `index_build._INDEX_BY_WORKSPACE`
# is, and tied to the value index it was computed against — a new resolve builds a new index,
# so a stale entry is never read. Inside, keyed on the ladder declared (two catalogs may
# declare two) and the construction's `(caller, ordinal)`.
_Answers = dict[tuple[str, str, int], tuple[str | None, str | None]]
_BUILT: "WeakKeyDictionary[Workspace, tuple[ValueIndex, _Answers]]" = WeakKeyDictionary()


def client_base(
    workspace: Workspace,
    values: ValueIndex | None,
    client_value: Mapping[str, Any],
    declared: Mapping[str, Any],
) -> tuple[str | None, str | None]:
    """The base the client in `client_value` sends a relative address to, as `(base,
    None)`, or `(None, reason)` where it cannot be read.

    `client_value` is the client argument of the call that issues the request, and **the
    caller must stamp where it read it**: `captured_at`, `(caller, ordinal, slot)`, the
    position the walk starts from. `fluent` stamps it with `captured_at`; a `single_call`
    catalog whose client is argument 0 of the call site passes
    `{**argument, "captured_at": (site["caller"], site["ordinal"], 0)}`. An argument with no
    stamp answers `not_readable`. `declared` is the catalog's `client_base`. The client's
    construction is found by the value walk's producer reader, with every ladder rung
    declared as a stop, and read like this:

    - **a rung's block is read for the base** — the setter called in it, or in the block of
      a rung called in it, in order; the LAST absolute address wins (CP-54 row 85), and a
      relative one declines the block (row 86, not modelled);
    - **a derived client (`parent: receiver`) whose block sets none inherits** its
      receiver's base (row 80), the receiver walked the same way;
    - **a construction reached with no declared setter reached gives NO base**
      (`not_readable`), exactly as an unreached one does. Ktor sends such a client's relative
      call to its builder's origin, `http://localhost` (rows 50, 57), but that the client
      has no base cannot be proven from the bytecode: the set of forms that set one —
      `install(DefaultRequest)`, a caller-supplied `block()`, a helper the block calls — is
      open. (Reversed by ruling, Task 10 fix round 2.)
    - **a base that WAS read is not silently overridden**: a block declines where it holds
      a call matching a rung or the setter on owner and name under another descriptor, any
      other call on the setter's owner type, a call the catalog lists in `may_set_base`
      (`install(DefaultRequest) { … }`, row 92), or a call handing its receiver to a method
      of this module whose body is not followed (`configure(this)`).

    A base may be a configuration expression (`${pricing.url}`): the setter's value
    resolves to text carrying a `${…}` key. It is answered as it is, and the caller
    renders it as the configuration convention does, never joining it — Ktor's join
    depends on whether the base ends in `/`, which the key does not say.

    A setter handed anything but a string literal is resolved by the walk at the setter —
    a captured parameter of the method that built the client crosses to that method's
    callers. The producer records no path, so where those callers hand in DIFFERENT bases
    nothing says which one this client was built with: every path must agree, and where
    they do not the answer is `non_enumerable` rather than a pairing across paths (ruling
    M-1). Every other end is the walk's own reason, or `not_readable` where the code setting
    the base is reached and not read: a setter handed a value the code computes, a block the
    ladder does not declare, a relative setter (not modelled, CP-54 row 86). One of the value
    walk's reasons (ruling 2026-11-05); `metadata.KNOWN_GAPS` publishes the class as the gap
    `computed_base_addresses_not_traced`.
    """
    if values is None:
        return None, NOT_READABLE
    read_at = client_value.get(READ_AT)
    if read_at is None:
        return None, NOT_READABLE
    caller, ordinal, slot = read_at
    site = values.sites.get((str(caller), int(str(ordinal))))
    if site is None:
        return None, NOT_READABLE
    held = _BUILT.get(workspace)
    if held is None or held[0] is not values:
        held = (values, {})
        _BUILT[workspace] = held
    return _Ladder(workspace, values, declared, held[1]).base_of(site, slot, ())


class _Ladder:
    """One reading of a catalog's `client_base` ladder over one workspace's facts."""

    def __init__(
        self,
        workspace: Workspace,
        values: ValueIndex,
        declared: Mapping[str, Any],
        built: _Answers,
    ) -> None:
        self._workspace = workspace
        self._built = built
        self._ladder_key = json.dumps(dict(declared), sort_keys=True, default=str)
        self._values = values
        self._by_caller = workspace.once(call_site_index).by_caller
        self._rungs = [
            {**rung, "owner": type_descriptor(str(rung["owner"]))} for rung in declared["ladder"]
        ]
        # A call through a module type that inherits a rung's method runs that method
        # (`Dispatch.heirs`): `Api(base_url=...)` with `Api(httpx.Client)` (OI-525).
        dispatch = values.dispatch
        self._rungs += [
            {**rung, "owner": heir}
            for rung in self._rungs
            if dispatch is not None
            for heir in dispatch.heirs(rung["owner"], str(rung["method"]))
        ]
        setter = declared.get("setter")
        self._setter = (
            None if setter is None else {**setter, "owner": type_descriptor(str(setter["owner"]))}
        )
        self._may_set = [
            {
                **entry,
                "owner": type_descriptor(str(entry["owner"])),
                **(
                    {
                        "fields": {
                            (
                                type_descriptor(str(entry["field"]["owner"])),
                                str(entry["field"]["name"]),
                            ): "declared"
                        }
                    }
                    if "field" in entry
                    else {}
                ),
            }
            for entry in declared.get("may_set_base", ())
        ]
        self._stops = frozenset((rung["owner"], str(rung["method"])) for rung in self._rungs)
        # An argument rung's base is fixed when the client is built: the question is only
        # WHICH construction built it, so a call made on the client in between (`aclose()`,
        # another request) does not make it another client (`which_object`, the object
        # reader's switch). A block ladder keeps the window it always had.
        self._by_argument = any(BASE_ARG in rung for rung in self._rungs)

    def base_of(
        self, site: Mapping[str, Any], slot: int | str, seen: tuple[tuple[str, int], ...]
    ) -> tuple[str | None, str | None]:
        """The base of the client at `slot` of `site`: one per path the producer reader
        finds, and only where every path agrees."""
        bases: list[str] = []
        producers = (
            tuple(
                dict.fromkeys(
                    producer
                    for producer, _ in producer_paths(
                        self._values, site, slot, self._stops, which_object=True
                    )
                )
            )
            if self._by_argument
            else producers_of(self._values, site, slot, self._stops)
        )
        for producer in producers:
            if producer.caller is None or producer.ordinal is None:
                return None, producer.reason or NOT_READABLE
            built = (producer.caller, producer.ordinal)
            if built in seen:
                return None, CYCLE
            base, reason = self._built_by(built, (*seen, built))
            if base is None:
                return None, reason
            bases.append(base)
        distinct = list(dict.fromkeys(bases))
        if not distinct:
            return None, NOT_READABLE
        if len(distinct) > 1:
            return None, NON_ENUMERABLE
        return distinct[0], None

    def _built_by(
        self, built: tuple[str, int], seen: tuple[tuple[str, int], ...]
    ) -> tuple[str | None, str | None]:
        """The base of the client one declared call built, read once per construction per
        resolve (`_BUILT`). A `cycle` answer depends on the path that met it, so it is not
        kept."""
        key = (self._ladder_key, *built)
        held = self._built.get(key)
        if held is not None:
            return held
        answer = self._read_construction(built, seen)
        if answer[1] != CYCLE:
            self._built[key] = answer
        return answer

    def _read_construction(
        self, built: tuple[str, int], seen: tuple[tuple[str, int], ...]
    ) -> tuple[str | None, str | None]:
        site = self._values.sites[built]
        rung = self._rung_of(site)
        if rung is None:
            # The declared owner and method under an overload no rung declares: the call is
            # reached, and what its block means is not measured.
            return None, NOT_READABLE
        if BASE_ARG in rung:
            return self._argument_base(site, rung)
        base, reason = self._block_base(site, rung)
        if reason is not None:
            return None, reason
        if base is not None:
            return base, None
        if rung.get("parent") == FROM_RECEIVER:
            return self.base_of(site, RECEIVER, seen)
        # No declared setter was reached. Not "no base": absence cannot be proven from the
        # bytecode, so the base is unread, as for an unreached construction.
        return None, NOT_READABLE

    def _block_base(
        self, site: Mapping[str, Any], rung: Mapping[str, Any]
    ) -> tuple[str | None, str | None]:
        """What `rung`'s block at `site` sets the base to: `(base, None)`, `(None, None)`
        where it sets none, or `(None, reason)` where it cannot be read."""
        arguments = site["arguments"] or []
        position = int(rung["block_arg"])
        block = arguments[position] if position < len(arguments) else None
        if not isinstance(block, Mapping) or block.get("kind") != "lambda":
            return None, NOT_READABLE
        body = with_descriptor(str(site["caller"]), str(block.get("symbol")))
        # The block's own receiver: the body's parameter after the values it captured
        # (`CallArgument.captures`, D00 §5).
        receiver = int(str(block.get("captures") or 0))
        base: str | None = None
        for inner in self._by_caller.get(body, []):
            if self._setter is not None and matches_call(inner, self._setter):
                address, reason = self._setter_value(inner)
                if address is None or not (has_host(address) or carries_expression(address)):
                    return None, reason or NOT_READABLE
                base = address
                continue
            if self._may_move_base(inner) or self._hands_off(inner, receiver):
                return None, NOT_READABLE
            if _hands_to_supplied_code(inner, receiver):
                return None, NOT_READABLE
            nested = self._rung_of(inner)
            if nested is None or nested.get("parent") is not None:
                continue
            set_there, reason = self._block_base(inner, nested)
            if reason is not None:
                return None, reason
            if set_there is not None:
                base = set_there
        return base, None

    def _argument_base(
        self, site: Mapping[str, Any], rung: Mapping[str, Any]
    ) -> tuple[str | None, str | None]:
        """The base an argument rung's construction at `site` is handed (`base_arg`): an
        absolute address or a configuration expression, read as a setter's value is. A
        construction handed none has no base — httpx then refuses a relative address
        (`UnsupportedProtocol`, probe "base_url") — so no join is made, as where a base is
        handed and not read."""
        slot = argument_slot(site["arguments"] or [], rung[BASE_ARG])
        if slot is None or slot == UNPACKED_SLOT:
            return None, NOT_READABLE
        address, reason = self._setter_value(site, slot)
        if address is None or not (has_host(address) or carries_expression(address)):
            return None, reason or NOT_READABLE
        return address, None

    def _setter_value(
        self, site: Mapping[str, Any], slot: int | None = None
    ) -> tuple[str | None, str | None]:
        """The string the setter at `site` is handed (or the argument at `slot` of it): the
        literal, or the one value every path of the walk agrees on there."""
        if slot is None:
            assert self._setter is not None
            slot = int(self._setter["value_arg"])
        answers = [
            reached["value"]
            for reached in resolve_positions(self._workspace, {"value": (site, slot)}, self._values)
        ]
        texts: list[str] = []
        for answer in answers:
            if answer.kind == UNRESOLVED:
                return None, answer.reason or NOT_READABLE
            # A string the code states, or a configuration expression carrying a `${…}` key;
            # an assembled value with no key (`https://{}/`) is not read.
            stated = answer.kind == LITERAL and answer.literal_kind == STRING
            keyed = answer.kind == EXPRESSION and carries_expression(str(answer.value))
            if not (stated or keyed):
                return None, NOT_READABLE
            texts.append(str(answer.value))
        distinct = list(dict.fromkeys(texts))
        if not distinct:
            return None, NOT_READABLE
        if len(distinct) > 1:
            return None, NON_ENUMERABLE
        return distinct[0], None

    def _rung_of(self, site: Mapping[str, Any]) -> Mapping[str, Any] | None:
        return next((rung for rung in self._rungs if matches_call(site, rung)), None)

    def _hands_off(self, site: Mapping[str, Any], receiver: int) -> bool:
        """Whether `site` hands the block's receiver to a method of THIS module —
        `configure(this)` — whose body is scanned and not followed here, so it may set the
        base. "Of this module" is the walk's own test: a site whose callee `call_edges`
        resolved, `ValueIndex.reached`. A library call handed the receiver (the compiler's
        null check on it, `install$default(config, WebSockets)`) is not this question:
        library knowledge is catalog data, `may_set_base`. A rung is not asked."""
        if self._rung_of(site) is not None:
            return False
        if (str(site["caller"]), int(str(site["ordinal"]))) not in self._values.reached:
            return False
        return _hands_receiver(site, receiver)

    def _may_move_base(self, site: Mapping[str, Any]) -> bool:
        """A call in a reached block that may set the base although it is not the declared
        setter or a declared rung — so the block's silence is not "no base":
        - a rung or the setter's owner and name under another descriptor (Ktor's
          `url { … }`, `defaultRequest(replace = true) { … }`, rows 46, 48);
        - any other call on the setter's owner type (`host = …`, `url.takeFrom(…)`);
        - a call `may_set_base` lists (`install(DefaultRequest) { … }`, row 92)."""
        if self._rung_of(site) is not None:
            return False
        setter = () if self._setter is None else (self._setter,)
        if any(_same_name(site, call) for call in (*self._rungs, *setter)):
            return True
        if self._setter is not None and site.get("owner") == self._setter["owner"]:
            return True
        return any(_listed(site, entry) for entry in self._may_set)


# The invoke kinds made on no value: a static call, and an `invokedynamic` (a lambda or a
# concatenation being built, D00 §5) — neither runs another object's method.
_NOT_ON_A_VALUE = ("static", "dynamic")


def _hands_to_supplied_code(site: Mapping[str, Any], receiver: int) -> bool:
    """Whether `site` hands the block's receiver to code the walk cannot see: an INSTANCE
    call made on any value other than the receiver itself — a captured value, another
    parameter, a field read, a local. `block()` in `HttpClient(CIO) { defaultRequest { … };
    block() }` is `invoke(block, receiver)` on the caller's `block`, wherever it is held, and
    what that does is code the walk never sees; it may replace the base. A static call is
    made on no value at all (the compiler's null check on the receiver, `install$default(
    config, …)`), so it is not this question; nor is a call made ON the receiver, which is the
    library's own method on its own object; and a call not handed the receiver cannot
    configure it."""
    if site.get("invoke_kind") in _NOT_ON_A_VALUE:
        return False
    on = site.get("receiver_parameter")
    if on is not None and int(str(on)) == receiver:
        return False
    return _hands_receiver(site, receiver)


def _hands_receiver(site: Mapping[str, Any], receiver: int) -> bool:
    """Whether one of `site`'s arguments is the block's receiver parameter."""
    return any(
        isinstance(argument, Mapping)
        and argument.get("kind") == "parameter"
        and argument.get("value") == receiver
        for argument in site["arguments"] or []
    )


def _same_name(site: Mapping[str, Any], call: Mapping[str, Any]) -> bool:
    return bool(site.get("owner") == call["owner"] and site.get("name") == call["method"])


def _listed(site: Mapping[str, Any], entry: Mapping[str, Any]) -> bool:
    """`site` is the `may_set_base` entry's call: its owner, and its method, descriptor and
    field argument where the entry names them."""
    if site.get("owner") != entry["owner"]:
        return False
    if "method" in entry and site.get("name") != entry["method"]:
        return False
    if "descriptor" in entry and site.get("descriptor") != entry["descriptor"]:
        return False
    if "fields" not in entry:
        return True
    arguments = site["arguments"] or []
    position = int(entry["arg"])
    argument = arguments[position] if position < len(arguments) else None
    return static_field_value(argument, entry["fields"]) is not None


def against_client_base(
    workspace: Workspace | None,
    values: ValueIndex | None,
    client_value: Mapping[str, Any] | None,
    declared: Mapping[str, Any],
    address: str,
    request: Mapping[str, Any] | None = None,
    path_only: bool = False,
) -> tuple[str, str]:
    """What `address`, read in full as the code states it, is sent to by a client that may
    hold a base: `(address, resolution)`, for the caller to render in its own row shape.

    `path_only` says the text is a PATH handed to the request as it stands — the parts form,
    `ws(path = …)`, whose `path` Ktor gives `URLBuilder.setEncodedPath` and never parses
    (CP-54 rows 124-134). It is then never an absolute address, and a path carrying `?` or
    `#` is kept, `unresolved`: Ktor writes it as it stands, and what an engine makes of that
    text and how a base's own query follows it is not measured.

    - **an absolute address is the whole address** (CP-54 rows 55, 110-112, 119), `resolved`;
    - **a relative one joins the base** of `client_value` (`client_base`, stamped as it says)
      by the catalog's `join`, under the call's `request` where it sets one, `resolved`;
    - **a configuration base** (`${pricing.url}`) is carried, `base + address` as written, at
      `partial` and never joined — the join depends on whether the deployed value ends in
      `/`, which the key does not say;
    - **otherwise the address is a path, not the URL called**: no base is read (the client is
      not reached, or no setter is) or the join declines, so it is kept, `unresolved`.
    """
    if path_only and marks_query_or_fragment(address):
        return address, str(Resolution.UNRESOLVED)
    if not path_only and has_host(address):
        return address, str(Resolution.RESOLVED)
    base = None
    if client_value is not None and workspace is not None:
        base, _ = client_base(workspace, values, client_value, declared)
    if base is not None and carries_expression(base):
        return base + address, str(Resolution.PARTIAL)
    joined = (
        None
        if base is None
        else join_url(
            base,
            address,
            str(declared["join"]),
            request,
            declared.get(DEFAULT_PORTS),
            path_only,
        )
    )
    if joined is None:
        return address, str(Resolution.UNRESOLVED)
    return joined, str(Resolution.RESOLVED)
