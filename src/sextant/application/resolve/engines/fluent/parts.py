"""Names the capture words a fluent chain may carry."""

from sextant.application.resolve.shapes.chain_words import CLASS_PATH, HANDLER_THROUGH
from sextant.application.resolve.shapes.route_expression import URL_IS_EXPRESSION
from sextant.domain.closed_sets import PATH_KIND_PATTERN

# The captures that are parts of one address (2F design §4's base
# composition; `host` and `port`, Vert.x spec §3d) — `channel`'s alternative, and what
# `validate_url_channel_exclusivity` weighs against it as a group.
ADDRESS_FIELDS = ("base", "url", "host", "port", "options")
# The capture naming an options object a request is made FROM (Vert.x's `request(m,
# RequestOptions)`, spec §3d): read by the catalog's `client_base` setters, as the client's
# own options are, into the request's own parts.
OPTIONS = "options"

# A root's literal word saying where its chain is sent is not read here (`destination: unread`):
# the framework sends the request to an address the code hands it apart from the URL, so the
# row has no peer (Vert.x's `SocketAddress` forms, CP-56 rows 325-326).
DESTINATION = "destination"
UNREAD_DESTINATION = "unread"
# What a captured address IS (`url_is`, Vert.x spec §3a), a literal capture beside `url`, last
# wins: a regular expression the framework matches (`pattern`, the row's `path_kind`), or an
# address (`address`, the default), which a later step declares to undo an earlier pattern.
# A route expression (`expression`, D02) is read by its structural reads (`paths_of`) per
# destination: its exact paths are addresses, anything else the text as a pattern.
URL_IS = {PATH_KIND_PATTERN: PATH_KIND_PATTERN, "address": None, URL_IS_EXPRESSION: None}
# A literal capture saying whether the chain serves at all (`serves`, Vert.x spec §3a): a
# step declaring `serves: false` (`disable()`) makes the chain derive nothing until a later
# step declares `serves: true`. A `poisons: [serves]` step ends it for good.
SERVES = "serves"
# Which of several routes on one verb and path is tried first (Vert.x spec §3b): `order: argN`
# reads the literal order a route was given, `order: last` says it goes after every other.
ORDER = "order"
LAST = "last"

# The capture names this engine's rows SHOW (the user's ruling of 2026-11-03, option A: a call on
# a branch that sets none of them is no split for the several-splits rule, `chain_ends`). Each is
# read into a column of `endpoints` or `endpoint_metadata` in `columns.py`, `row_parts.py` and
# `rows.py`: the verb (`method`), the address (`path`, `peer`, `path_kind`, from the url, its
# parts, the options object a client was built from and the channel a messaging chain names), the
# payloads (`request_shape`, `response_shape`), the handler and its media (`consumes`,
# `produces`), whether and in which order the chain derives a row at all (`serves`, `order`), what
# a `collects` step gathers (`collected`, the metadata), and the recipes a route runs before its
# handler (`dependencies`, their parameters the metadata, plan 2026-11-08 N6). A column added to
# the row adds its capture here.
PUBLISHED_PARTS = frozenset(
    {
        "http_method",
        "url",
        "url_is",
        "base",
        "host",
        "port",
        "destination",
        "options",
        "channel",
        "channel_link",
        "channel_source",
        "routing_key",
        "exchange",
        "body",
        "response",
        "response_is",
        "handler",
        "consumes",
        "produces",
        "serves",
        "order",
        "collected",
        "dependencies",
    }
)
# The capture key of the path parts a class row adds below the registered path.
PATH_TAIL = "\x00path_tail"
# The capture names a fluent step may carry that are no part of a row (review 3 re-review 2,
# m-3: every capture a step sets is in one set or the other, `tests/architecture/
# test_published_parts_are_complete.py`). Each says why:
UNPUBLISHED_PARTS = frozenset(
    {
        # The ladder a `url` capture is read through where its argument is a call
        # (`chain_capture_rules._VIA_KEYS`): an instruction for reading the `url` part, which
        # the same entry captures, never a value of its own.
        "url_via",
        # The same ladder for the `channel` part.
        "channel_via",
        # The catalog's `supertype` beside a step's `handler` capture: an instruction for
        # reading the `handler` part as a class, never a value of its own.
        HANDLER_THROUGH,
        # The template a class in the `url` position is read by (`class_paths`): an
        # instruction for reading the `url` part, never a value of its own.
        CLASS_PATH,
        # The path parts a class row adds below the registered path (`with_tail`): a part of
        # the row's `url`, never a value of its own.
        PATH_TAIL,
    }
)
