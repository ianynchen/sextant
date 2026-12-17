"""Shapes one binding row, and names the questions the style files."""

from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.engines.config_join.word_checks import BINDING
from sextant.application.resolve.engines.config_join.words import AddressFromConfig
from sextant.application.resolve.rules.agreed_config import agreed_value_of
from sextant.domain.closed_sets import Direction
from sextant.domain.paths import canonical_http_path, serves_urls

# The 2K hand-off this style files (2G design §6's closed set, extended by 2O
# design §0 — `resolve/base/open_questions.py` is where the set lives and where a
# value outside it is refused).
CHANNEL_DESTINATION = "channel_destination"
BINDER_PROTOCOL = "binder_protocol"

NO_AGREED_VALUE = "resolved_config carries no value every environment agrees on for `{key}`"


def protocol_of(
    config: dict[str, dict[str, str | None]],
    address: AddressFromConfig,
    name: str,
    catalog: Catalog,
) -> str | None:
    """The protocol a binding speaks: read from configuration where the
    catalog declares where to look AND maps the configured name to a
    protocol, else the catalog's own declared default (D02 §2c — a match may
    resolve `protocol` differently from the file's default).

    Two declared keys, most specific first: the binding's own, then the
    module-wide default.

    **A configured name absent from `binder_protocols` returns None**, and the
    caller drops the row and files a `binder_protocol` question (F2 §3.4). It
    used to fall back to the catalog's declared `protocol:`, described in place
    as "a gap to grow the catalog from, never a guessed protocol" — the
    parenthetical was false. Measured (`scripts/probes/w13_stream_binding.md`): a
    module whose binder is `rocketmq` derived a row on `kafka`, complete and
    confident, with no question anywhere saying the protocol had not been read.

    That is the one defect in this analysis that leaves the bundle. Protocol is
    IDENTITY and DR-5 gates linking on protocol equality, so the row links to
    Kafka endpoints in a service this module never speaks to, and fails to link
    to the ones it does — in a graph assembled from bundles this analysis never
    sees.

    NO configured name at all is a different answer and keeps the catalog's
    default: nothing was configured, so the catalog's own declaration is the
    only statement there is, which is D02 §2c's rule and not a fallback.
    """
    configured = None
    if address.binder_key is not None:
        configured = agreed_value_of(config, address.binder_key.replace(BINDING, name))
    if configured is None and address.default_binder_key is not None:
        configured = agreed_value_of(config, address.default_binder_key)
    if configured is None:
        return catalog.protocol
    return address.binder_protocols.get(configured)


def addressed(raw: str, protocol: str, direction: str) -> str:
    """A resolved destination as the identity the row publishes — the §8 path
    seam, asked of THIS ROW's own protocol and direction.

    The Task 2 carry (2O plan, Task 9 step 4). `single_call` had the same
    shape and the same bug: its rows carry a per-row `direction` override
    while its seam asked `catalog.direction`, so the gate answered about a
    different row from the one being minted. Both halves of this style's
    identity are per-row too — `direction` comes from the suffix rule or the
    channel rule (`SuffixBinding`, `channels`), `protocol` from the
    binder configuration (`protocol_of`) — so `catalog.protocol` and
    `catalog.direction` are each merely the DEFAULT one of them may fall back
    to, and neither is what this gate is about.

    No shipped catalog reaches the canonicalizing branch today: `serves_urls`
    is inbound HTTP alone, and this style's shipped protocols are broker
    protocols. It is written against the ROW rather than left unwritten
    because the seam is a property of the address, and a style with two
    binding sources is now reachable from a catalog neither of the shipped
    two resembles.
    """
    return canonical_http_path(raw) if serves_urls(protocol, direction) else raw


def binding_row(
    catalog: Catalog,
    protocol: str,
    direction: str,
    path: str | None,
    symbol: str | None,
    request_shape: str | None,
) -> dict[str, Any]:
    """One binding row's fixed shape.

    `path` NULL is `unresolved` and nothing else: the binding was declared —
    the bean exists, the key was built — and the configuration simply never
    answered it. D02 §2d is explicit that this row is still recorded, so a
    partially-configured module does not read as a module with fewer
    boundaries.

    A resolved destination is written VERBATIM. This engine never interprets
    what it reads: a value still carrying a placeholder expression keeps that
    expression as its `path` (the phase-wide rule — rows keep expressions,
    `resolved_config` carries values, and the per-environment answer is the
    `resolved_peers` join's, never a rewritten row).
    """
    inbound = direction == Direction.INBOUND
    return {
        "protocol": protocol,
        "direction": direction,
        "method": None,
        "path": path,
        "handler": symbol if inbound else None,
        "caller": None if inbound else symbol,
        "peer": None,
        "handler_signature": None,
        "resolution": "resolved" if path is not None else "unresolved",
        "evidence": "compiler",
        "catalog_id": catalog.id,
        "request_shape": request_shape,
        "response_shape": None,
        "consumes": None,
        "produces": None,
        "path_kind": None,
        "method_kind": None,
    }
