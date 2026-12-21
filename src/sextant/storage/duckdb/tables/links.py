"""The `links` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import OMITTED
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

TABLE = Table(
    name="links",
    columns=(
        # The OUTBOUND end, by the columns that identify an endpoint (D01 §3) plus the
        # participant it belongs to. Carried rather than joined, for `endpoint_metadata`'s
        # stated reason: a key into a table rebuilt every resolve names nothing outside
        # the run that built it, and here the two ends are in two different workspaces.
        Column("from_participant", "TEXT", OMITTED),
        Column("from_protocol", "TEXT", OMITTED),
        Column("from_method", "TEXT", OMITTED),
        Column("from_path", "TEXT", OMITTED),
        Column("from_caller", "TEXT", OMITTED),
        # The INBOUND end. NULL on a participant-level link: a gateway forwarding to
        # `lb://customers-service` names the destination service and no route, so the
        # link is to the participant and the endpoint columns say so by being NULL.
        Column("to_participant", "TEXT", OMITTED),
        Column("to_protocol", "TEXT", OMITTED),
        Column("to_method", "TEXT", OMITTED),
        Column("to_path", "TEXT", OMITTED),
        # D00 §4's sets, as M06 step 4 assigns them. `resolved` for one survivor,
        # `narrowed` for several with every candidate listed below, and no row at all
        # where nothing matched — an unmatched outbound endpoint is a finding the
        # document states, not a link with an empty other end.
        Column("resolution", "TEXT", OMITTED),
        # `declared` for a shared contract or a resolved deployment chain, `name_match`
        # for uniqueness, `human` for a curation. No heuristic sits above `name_match`.
        Column("evidence", "TEXT", OMITTED),
        # Every candidate a `narrowed` link could not choose between, as a JSON array.
        # M06's honesty obligation: "every `narrowed` link with all candidates and the
        # evidence that produced them".
        Column("candidates", "TEXT", OMITTED),
    ),
    order=(
        "from_participant",
        "from_protocol",
        "from_method",
        "from_path",
        "from_caller",
        "to_participant",
        "to_method",
        "to_path",
    ),
    form=STORED,
    derivations={
        # Replaced WHOLE per `system analyze`, for `participants_reset`'s reason: a link is a
        # statement about two endpoints as ONE run read them, and a survivor would assert a
        # dependency between rows that may have changed on either side.
        "links_reset": Reset("links"),
        # D01's system scope, second of the two native tables. One row per link M06's filter
        # chain produced — never a row for an unmatched outbound endpoint, which is a finding the
        # document states rather than a link with an empty other end.
        #
        # A participant-level link leaves the `to_` endpoint columns NULL: a gateway forwarding to
        # `lb://customers-service` names the destination SERVICE and no route, and NULL is how
        # this table says "the participant, not one of its endpoints".
        "links_insert": Rows(),
    },
)
