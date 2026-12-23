"""How a column leaves the workspace in a bundle: its mask.

The masking is here and only here: the workspace itself keeps verbatim values, because
analysis needs them — peer resolution substitutes real addresses — and the user's own disk is
not the trust boundary. The bundle is.

ONE MAP PER RULE, because the rule is the thing that must not be duplicated — not the column. A
column joins the map its VALUE belongs to, never one chosen per table: `roots.path` is carried
column-for-column from the endpoint that named the handler, so a root masked by a different map
would name a different thing; and the grammar columns are built from the same string constants
read out of bytecode, so a hardcoded `https://user:pass@host` reaches a bundle through any of
them.

The mechanism is a LEFT JOIN against a staged substitution table, not a scalar function:
DuckDB's Python UDFs require numpy, which is not a dependency here, and restating the
redactor's rules as SQL would be a second copy of `domain/redaction.py` drifting beside the
first. The masked strings are computed in Python, through the one redactor, over the DISTINCT
values the masked columns hold (a value repeated across environments, or a JSON argument list
repeated across call sites, is redacted once, not once per row), and only the ones that
actually CHANGE are staged; `coalesce` leaves every other value exactly as the table holds it,
byte for byte. An ordinary module stages nothing at all, which is what makes the join free
where there is nothing to mask.

Every mask's `redact` returns its input unchanged when it masks nothing, so a value it leaves
alone is never staged, and never written again in another spelling.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass

from sextant.application.resolve.passes.resolved_schedules import redact_schedule_value
from sextant.application.resolve.rules.condition_evidence import redact_condition_evidence
from sextant.domain.redaction import Redactor


@dataclass(frozen=True)
class Plain:
    """The column leaves as the table holds it: nothing in it is a value redaction exists
    for (a symbol, an integer, a closed-set word)."""


@dataclass(frozen=True)
class Omitted:
    """The column does not leave at all. A table whose every column is omitted is not in the
    bundle; its module says why."""


@dataclass(frozen=True, eq=False)
class Mask:
    """One value, masked by `redact`, through the staged table `staged_as`
    (`original, masked`). `redact` is None for `PAYLOAD`, which the exporter stages itself."""

    staged_as: str
    redact: Callable[[Redactor, str], str] | None


@dataclass(frozen=True, eq=False)
class KeyedMask:
    """A value masked by the key it was read through, `redact(redactor, key, value)`, through
    the staged table `staged_as` (`key, value, masked`)."""

    staged_as: str
    redact: Callable[[Redactor, str, str], str]


@dataclass(frozen=True)
class Keyed:
    """A column masked by `mask`, keyed on the column `key` of the same table."""

    mask: KeyedMask
    key: str


@dataclass(frozen=True)
class Carried:
    """A view's column that passes on `table.column` unchanged: it takes that column's mask,
    and is not staged a second time, so the view is not evaluated again for it."""

    table: str
    column: str


ColumnMask = Plain | Omitted | Mask | Keyed | Carried

PLAIN = Plain()
OMITTED = Omitted()


def _text(redactor: Redactor, value: str) -> str:
    return redactor.redact_text(value)


def _grammar(redactor: Redactor, value: str) -> str:
    return redactor.redact_json(value)


def _evidence(redactor: Redactor, value: str) -> str:
    return redact_condition_evidence(redactor, value)


def _candidates(redactor: Redactor, value: str) -> str:
    candidates = json.loads(value)
    masked = redactor.redact_candidates(candidates)
    return value if masked == candidates else json.dumps(masked)


def _config_value(redactor: Redactor, key: str, value: str) -> str:
    return redactor.redact_value(key, value)


def _field_value(redactor: Redactor, field: str, value: str) -> str:
    return redactor.redact_field_value(field, value)


def _schedule_value(redactor: Redactor, keys: str, value: str) -> str:
    return redact_schedule_value(redactor, json.loads(keys), value)


# A whole address (D01 §3, 2I's unsplit-expression ruling), so URL userinfo too: through
# `redact_text`. Every column that carries an endpoint's address takes this one map, so a
# question, a root, a hop and the row they name are spelled alike in one bundle.
ADDRESS = Mask("redacted_addresses", _text)
# An entry of D00 §5's argument shape, or a code test quoting one: JSON the analysis read out
# of code. Through `redact_json` — userinfo stripping over every string leaf — and NOT the
# key-based rule: a call argument is not a configuration key, and the path and URL literals in
# one ARE the wire identities the linking tier matches services on (2K Task 1 review, ruled).
#
# **`field_writes.value` joined the grammar on 2026-10-18 and the staging list did not, which
# shipped a credential in the clear beside the same literal masked in `raw_facts`** — found by
# review, with the bundle dumped, before the change was committed. A column now states its
# mask where it is declared, so no list can be left behind.
GRAMMAR = Mask("redacted_json", _grammar)
# The value a field is written with: the same grammar, masked beside the field's own name, which
# can name the secrets a written dict holds.
FIELD_VALUE = KeyedMask("redacted_field_values", _field_value)
# Free text that QUOTES the grammar — a condition's `evidence`, which repeats its expression
# (`bean_presence`'s "the configured value is unknown here: …"), a placeholder's raw spelling or
# a configured value — masked by `redact_condition_evidence`, the one owner of the evidence's
# format: each quoted value by its key, the rest by `redact_text`, since it is not a JSON
# document `redact_json` can walk.
EVIDENCE = Mask("redacted_evidence", _evidence)
# `open_questions.candidates` — a `self_exchange` candidate carries a peer, and an
# `environment_divergence` one per-environment config values — through `redact_candidates`,
# the call the document and the brief make on them.
CANDIDATES = Mask("redacted_candidates", _candidates)
# Every fact payload: a `config_entry`'s value by its own key, then every payload's string
# leaves through the userinfo strip. Staged by `BundleExporter`, once per rule set, for both the
# `facts/*.parquet` stream and `graph/raw_facts`, so the two cannot disagree.
PAYLOAD = Mask("redacted_payloads", None)
# A configuration value, masked by the key it was read through, by `Redactor.redact_value` —
# the SAME call `domain/factfile.redact_config_entry_line` makes on the same field of the same
# fact. Joined on (key, value) rather than key alone because one key resolves to different
# values in different environments, and the mask a key pattern produces is the same either way
# only by coincidence — a value pattern's is not. `resolved_config.value` (by `key`) and its
# raw half `config_entries.value` (by `key_path`) share the map: the call is the same, and the
# join is on the pair, so a raw key spelled unlike a resolved one still finds its own row.
CONFIG_VALUE = KeyedMask("redacted_config_values", _config_value)
# `resolved_schedules.value`, keyed on (keys, value) — a schedule is the value of the keys that
# configure it, so it masks by them (`redact_schedule_value`: WHOLE where a key it was read
# through names a secret, `redact_text` otherwise), as `resolved_config`'s map keys on
# (key, value).
SCHEDULE_VALUE = KeyedMask("redacted_schedule_values", _schedule_value)

# The masks the export stages from the columns, in this order. `PAYLOAD` is not here: the
# exporter stages it from `raw_facts` itself.
MASKS: tuple[Mask | KeyedMask, ...] = (
    ADDRESS,
    GRAMMAR,
    FIELD_VALUE,
    EVIDENCE,
    CANDIDATES,
    CONFIG_VALUE,
    SCHEDULE_VALUE,
)


def keyed(mask: KeyedMask, key: str) -> Keyed:
    return Keyed(mask, key)


def carried(table: str, column: str) -> Carried:
    return Carried(table, column)
