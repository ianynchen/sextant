"""M04 pass 2 (D01 §"resolved_config", D02 §2i): a generic interpreter over
one catalog-declared `config_model` per framework family. Nothing here names
Spring — the source-pattern grammar, the profile mechanisms and the
placeholder delimiters all arrive as catalog data (D02 §2i), the same
generic-engine-over-catalog-data discipline every other style in
`resolve/engines/` keeps.

**Layering, generally.** Every config_model source is precedence-ordered,
lowest first (D02 §2i). A file matching a source pattern names a profile —
the empty match naming the base file, a `-profile` suffix naming a variant —
and, independently, a multi-document YAML file's own documents may each
carry a `from_document_key` activation (`spring.config.activate.on-profile`)
that scopes just that document to one profile. Both mechanisms answer the
same question — "which profile does this slice of config apply to?" — so
they are normalized here into one `effective_profile` per (document,
doc_index): `None` for a base slice that applies to every profile, or a
profile name for a slice locked to just that one. Resolving one profile
means picking every slice whose `effective_profile` is `None` or that
profile, ordering them, and merging their keys forward — later overwrites
earlier.

**Ordering, precisely (fix round 1, controller ruling I-1).** Source
precedence comes first. WITHIN one source, Spring's own real resource order
is three tiers, not two: an unlocked base document, THEN a document of that
SAME base file activated by `from_document_key`, THEN a separate variant
FILE named by the filename marker — a profile-variant FILE always outranks
an inline profile-activated document of the base file it varies, at the
same source, regardless of either one's own `doc_index`. Declaration order
(`doc_index`) only breaks a tie within one tier.

**Placeholders.** A winning raw value is substituted recursively against
that SAME layered map for its own profile, `:default` (D02 §2i's
`default_separator`) taken when the referenced key cannot be resolved — itself
resolved against the same map where it holds a placeholder, as Spring's parser
resolves it (CP-48 row 7) — and a key already on the substitution stack,
reached through a default or not, reported as `cycle` rather than
looped forever. A key entirely absent from a
profile's own layering — never a placeholder failure, just genuinely
undeclared for that profile — resolves `external` too (the deployment sets it): D01's own
"unresolved for prod, resolved for dev" example is exactly this case, not a
degraded placeholder.

**`key_matching` is scoped to LOOKUPS, never the merge (fix round 1,
controller ruling I-2).** The layering merge above always keys on a
`config_entry`'s own exact `key_path` — two different spellings in config
files are two different keys at merge time, full stop, because relaxed
binding is Spring's own BINDING-time concept, not a file-reading one.
`key_matching: relaxed` only widens how a `${...}` REFERENCE is looked up
against that already-merged, exact-keyed map (and, later, how a catalog's
own key template is compared against one — D02 §2i, Task 8's field ladder).
A model declaring `billing.url` and `billing.URL` as separate keys keeps
BOTH as separate rows, unconditionally.

**What this pass does not do.** An environment-variable import needs a model to
declare something pass 2 has nothing to interpret otherwise; Spring's own 2F model
declares none, so an absent reference is `external` with no finer reading.

**Every unresolved row has two parts** (spec 2026-11-05-one-reason-list §2): `reason`,
one word of the general list (`terms.REASONS`), and `detail`, text for a person that
names the key and the place. No code branches on the detail.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, NamedTuple

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dependencies import declared_coordinates
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.run import Pass
from sextant.application.resolve.base.settings_fields import CONFIG_MODEL_FORM, settings_keys
from sextant.application.resolve.values import CYCLE, EXTERNAL

# The relaxed-binding rule this pass has always used, now in `domain` because
# 2K's redactor needs the same one and cannot import this module — see
# `domain/config_keys.py`. Moved, not copied.
from sextant.domain.config_keys import normalize_key


def not_set(key: str) -> str:
    """The detail for a key that no configuration gives. The environment is a column of the
    row, so the text does not repeat it."""
    return f"{key} is not set"


class Unresolved(NamedTuple):
    """Why a placeholder could not be filled: a `reason` from the general list
    (`terms.REASONS`) and a `detail` for a person."""

    reason: str
    detail: str


# D02 §2i's source entry naming a file by an argument of the code's call (`stages/
# named_config_files.py` reads the name), and the one document language such a read produces.
FROM_ARGUMENT = "from_argument"
# D02 §2i's source entry naming the modules that hold a setting (ruling R3 of 2026-11-25):
# no file is matched for it; `resolve/passes/settings_modules.py` reads the modules.
FROM_MODULE = "from_module_holding"
# Which names of such a module are keys (ruled 2026-11-26): `upper_case` is Django's rule
# (`Settings.__init__`: `if setting.isupper()`). Absent: every name.
KEY_NAMES = "key_names"
UPPER_CASE = "upper_case"
NAMED_FILE_LANGUAGE = "dotenv"
# The document language of the test tool's settings file (`ingress/read/pytest_settings.py`):
# no source matches it; `resolve/passes/settings_modules.py` reads which settings module it names.
TEST_TOOL_LANGUAGE = "pytest"

DEFAULT_PLACEHOLDERS = {"open": "${", "close": "}", "default_separator": ":"}


def config_model_of(catalogs: Sequence[Catalog]) -> Mapping[str, Any]:
    """The config model a resolve reads placeholders by: the FIRST declared one (D02 §2i:
    one per framework family; only `spring-web.yml` declares one today), or `{}` — which
    `placeholder_rule` reads as the defaults — where none is. The one choice, so every pass
    that asks what a placeholder IS (the `scheduled_work` engines and
    `resolve/passes/resolved_schedules.py`) asks the same model and cannot disagree on the opener."""
    return next((c.config_model for c in catalogs if c.config_model), {})


def settings_named(catalogs: Sequence[Catalog]) -> frozenset[str]:
    """The settings whose holders are sources: what each catalog names with a word a
    `from_module_holding` source of the module's config model gives."""
    words = [
        str(source[FROM_MODULE])
        for source in config_model_of(catalogs).get("sources", [])
        if FROM_MODULE in source
    ]
    return frozenset(
        str(catalog.matches[word])
        for catalog in catalogs
        for word in words
        if isinstance(catalog.matches.get(word), str)
    )


def scope_config_models(workspace: Workspace, catalogs: list[Catalog]) -> list[Catalog]:
    """`catalogs`, each model its module cannot use left out of it (plan 3 Task 4): a model
    belongs to a module whose own dependencies select its catalog, or to one whose build speaks
    the same kind of coordinate (a `group:artifact` against a bare distribution name) and
    selects none, as a Quarkus module has always read the Spring model. `config_model_of` then
    takes the first model of what is left, and cannot pick one family's for a module of the other. Where the module recorded no dependencies nothing is left out."""
    declared = declared_coordinates(workspace)
    if not declared:
        return catalogs
    grouped = any(":" in one for one in declared)
    return [
        replace(catalog, config_model={})
        if catalog.config_model
        and declared.isdisjoint(catalog.detect_coordinates)
        and any((":" in one) != grouped for one in catalog.detect_coordinates)
        else catalog
        for catalog in catalogs
    ]


def with_config_model(catalogs: list[Catalog]) -> list[Catalog]:
    """`catalogs`, each carrying the module's config model (`config_model_of`) to the value walk
    as one more `returns_arguments` row (form `settings_fields.CONFIG_MODEL_FORM`): its
    placeholders, and its `settings_form` and named-file keyword where it declares them (plan 3
    Task 5, R24, R25). Called once the models are scoped (`scope_config_models`), so the walk
    renders an expression in the delimiters `resolved_peers` reads it with. Unchanged where the
    module has no model."""
    model = config_model_of(catalogs)
    if not model:
        return catalogs
    row = {
        "form": CONFIG_MODEL_FORM,
        "placeholders": placeholder_rule(model)[0],
        "settings_form": model.get("settings_form"),
        "sources": list(model.get("sources", [])),
    }
    return [
        replace(catalog, returns_arguments=(*catalog.returns_arguments, row))
        for catalog in catalogs
    ]


def placeholder_rule(model: Mapping[str, Any]) -> tuple[dict[str, str], str]:
    """A config model's `placeholders` and `key_matching` (D02 §2i), defaulted as this
    pass defaults them — what `substitute` and a lookup beside it need to read a
    reference the way this pass does. One accessor, so a second reader of the model
    (`resolve/passes/resolved_schedules.py`) cannot default either differently. Every
    delimiter is present in the answer, a declared one over its default, which is how
    `substitute` reads a partial block anyway — `nest` defaulting to the answer's own
    `open`, not to a fixed string, since the opener counted for depth belongs to the
    delimiters it nests (CP-48 row 2)."""
    placeholders = {**DEFAULT_PLACEHOLDERS, **model.get("placeholders", {})}
    placeholders.setdefault("nest", placeholders["open"])
    return placeholders, str(model.get("key_matching", "exact"))


def resolve_config(workspace: Workspace, catalogs: Sequence[Catalog]) -> None:
    """M04 pass 2 (2F design §2): one row per key per environment, for every
    catalog-declared `config_model` — collected from every catalog carrying
    one, since D02 §2i's model is "a new top-level, optional catalog block,
    one per framework family" (the family's base catalog carries it; most
    catalogs carry none, `Catalog.config_model` defaulting to `{}`).

    Runs unconditionally: emptying `resolved_config` happens once, here,
    regardless of whether any catalog declares a model or any config file
    was read, so a config-less run leaves an empty table rather than a
    stale previous run's rows — the same `endpoints`/`shapes` degrade-
    visibly discipline `reset_endpoints.sql`/`reset_shapes.sql` already
    keep."""
    workspace.derive("resolved_config_reset")
    declared = [catalog for catalog in catalogs if catalog.config_model]
    if not declared:
        return
    # Every declared model is checked BEFORE anything is resolved — the same
    # "broken file, not a half-empty table" discipline `declared_catalogs`
    # keeps for an unrecognised style (`_engine_for`).
    for catalog in declared:
        _validate_model(catalog)
    entries = workspace.query("config_entries")
    documents = {str(row["document_id"]): row for row in workspace.query("documents")}
    written: set[tuple[str, str]] = set()
    for catalog in declared:
        rows = _resolve_model(catalog.config_model, entries, documents)
        written.update((str(row["key"]), str(row["environment"])) for row in rows)
        if rows:
            workspace.derive("resolved_config_insert", rows=rows)
    rows = _keys_a_variable_file_may_set(workspace, config_model_of(catalogs), written)
    if rows:
        workspace.derive("resolved_config_insert", rows=rows)


def _keys_a_variable_file_may_set(
    workspace: Workspace, model: Mapping[str, Any], written: set[tuple[str, str]]
) -> list[dict[str, object]]:
    """R26: each key of a settings class whose file is named through no literal, `external` in
    the model's default environment with the detail naming that expression, where no file read
    already gives the key a row. Empty for a model with no `settings_form`."""
    if not model.get("settings_form"):
        return []
    environment = str(model.get("profiles", {}).get("default_profile", "default"))
    rows: dict[str, dict[str, object]] = {}
    for found in settings_keys(workspace, model, workspace.once(dispatch_of)).values():
        if found.key is None or found.file is None or (found.key, environment) in written:
            continue
        rows.setdefault(
            found.key,
            {
                "key": found.key,
                "value": None,
                "source": None,
                "environment": environment,
                "unresolved_reason": EXTERNAL,
                "unresolved_detail": found.file_detail(),
            },
        )
    return [rows[key] for key in sorted(rows)]


def _validate_model(catalog: Catalog) -> None:
    """Refuses a `config_model` naming a profile mechanism this pass does
    not implement (M-a, fix round 1) — `from_key_prefix` is reserved for a
    future Quarkus-style catalog (D02 §2i names it, unimplemented, "now").
    A catalog declaring it must be refused loudly, the same
    `CatalogError`-names-the-file discipline `yaml_source.py`'s own loader
    checks keep, rather than silently doing nothing with it."""
    profiles_cfg = catalog.config_model.get("profiles", {})
    if "from_key_prefix" in profiles_cfg:
        raise CatalogError(
            f"loading catalog {catalog.source}: config_model.profiles.from_key_prefix is "
            f"reserved for a future model (D02 §2i) — not yet implemented, and never "
            f"silently ignored"
        )
    for source in catalog.config_model.get("sources", []):
        if FROM_MODULE in source and not (
            isinstance(source[FROM_MODULE], str) and source[FROM_MODULE].isidentifier()
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: config_model.sources `{FROM_MODULE}` is "
                f"the word of `matches` a catalog names a setting with, got "
                f"{source[FROM_MODULE]!r}"
            )
        if source.get(KEY_NAMES, UPPER_CASE) != UPPER_CASE or (
            KEY_NAMES in source and FROM_MODULE not in source
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: config_model.sources `{KEY_NAMES}` is "
                f"`{UPPER_CASE}`, on a `{FROM_MODULE}` source alone, got {source!r}"
            )


def _resolve_model(
    model: dict[str, Any],
    entries: list[dict[str, object]],
    documents: dict[str, dict[str, object]],
) -> list[dict[str, object]]:
    sources = list(model.get("sources", []))
    profiles_cfg = model.get("profiles", {})
    from_document_key = profiles_cfg.get("from_document_key")
    # M-a (fix round 1): filename splitting is one of D02 §2i's THREE
    # declared mechanisms — a model that never declares `from_filename`
    # never gets it, even where a source pattern happens to spell
    # `{-profile}`/`{profile}`. `_match_source` falls back to a literal,
    # whole-string match when this is False.
    allow_filename_profile = bool(profiles_cfg.get("from_filename"))
    default_profile = str(profiles_cfg.get("default_profile", "default"))
    placeholders, key_matching = placeholder_rule(model)
    remote_prefixes = tuple(model.get("remote_prefixes", []))

    by_doc: dict[tuple[str, int], list[dict[str, object]]] = {}
    for entry in entries:
        doc_index = int(str(entry["doc_index"]))
        by_doc.setdefault((str(entry["document_id"]), doc_index), []).append(entry)

    # (source_index, document_id, doc_index, effective_profile, variant_tier)
    # for every (source pattern, document) pair that matches at all —
    # `effective_profile` is `None` for a slice that applies to every profile
    # (a base filename, a document carrying no `from_document_key`
    # activation), or the one profile name it is locked to (D02 §2i's two
    # mechanisms, normalized to one question). `variant_tier` keeps the TWO
    # ways a slice can be locked apart for `_layer`'s own sort (fix round 1,
    # I-1): 0 = unlocked base, 1 = locked via `from_document_key` (still the
    # base FILE), 2 = locked via the filename marker (a variant FILE).
    matches: list[tuple[int, str, int, str | None, int]] = []
    for source_index, source in enumerate(sources):
        for document_id, document in documents.items():
            relative_path = str(document["relative_path"])
            if FROM_MODULE in source:
                # The modules that hold a setting: `settings_modules` writes their rows.
                continue
            if FROM_ARGUMENT in source:
                # A file the code names: the only documents of this language are ones a read by
                # name produced (the walk never claims one), and a file has no profile.
                filename_profile = "" if document["language"] == NAMED_FILE_LANGUAGE else None
            else:
                filename_profile = _match_source(
                    str(source["pattern"]), relative_path, allow_filename_profile
                )
            if filename_profile is None:
                continue
            doc_indices = sorted({index for (doc, index) in by_doc if doc == document_id})
            # A matched file with zero config_entry facts (an empty document)
            # still counts as present, contributing nothing to any profile.
            for doc_index in doc_indices or [0]:
                if filename_profile != "":
                    effective_profile: str | None = filename_profile
                    variant_tier = 2
                else:
                    effective_profile = _document_key_profile(
                        by_doc.get((document_id, doc_index), []), from_document_key
                    )
                    variant_tier = 0 if effective_profile is None else 1
                matches.append(
                    (source_index, document_id, doc_index, effective_profile, variant_tier)
                )

    if not matches:
        return []

    # `default_profile` "always present" (2F design §2) even when nothing
    # ever names it explicitly — resolving it then means "the base slices
    # alone", which the merge below already produces for free.
    profiles = {default_profile}
    for _, _, _, effective_profile, _ in matches:
        if effective_profile is not None:
            profiles.add(effective_profile)

    # The full key universe this model's sources ever declare, across every
    # profile — what lets a key present in `default` but absent from `prod`
    # still resolve an `external` row FOR `prod`, rather than silently
    # having no row there at all (D01's "unresolved for prod, resolved for
    # dev" example). The activation key itself (`from_document_key`) is
    # excluded (M-c, fix round 1): it is a DIRECTIVE that says which profile
    # a document belongs to, never configuration a module reads, so it never
    # earns its own emitted row — it stays usable for `${...}` references
    # regardless, since it is left in `merged` below, only kept out of the
    # set that decides which rows get written.
    all_keys: set[str] = set()
    for _, document_id, doc_index, _, _ in matches:
        for entry in by_doc.get((document_id, doc_index), []):
            key_path = str(entry["key_path"])
            if key_path != from_document_key:
                all_keys.add(key_path)

    rows: list[dict[str, object]] = []
    for profile in sorted(profiles):
        merged = _layer(model, matches, by_doc, documents, profile)
        normalized_index = _normalized_index(merged, key_matching)
        for key in sorted(all_keys):
            rows.append(
                _resolve_row(
                    key,
                    profile,
                    merged,
                    normalized_index,
                    placeholders,
                    key_matching,
                    remote_prefixes,
                )
            )
    return rows


def _document_key_profile(
    doc_entries: list[dict[str, object]], from_document_key: str | None
) -> str | None:
    """The profile a document's own `from_document_key` activation names
    (`spring.config.activate.on-profile`), or `None` where it carries none —
    a base slice, applying to every profile. First matching entry wins;
    a real config file declares the activation key at most once per
    document (D02 §2i names no multi-value form)."""
    if from_document_key is None:
        return None
    for entry in doc_entries:
        if entry["key_path"] == from_document_key:
            return str(entry["value"])
    return None


def _layer(
    model: dict[str, Any],
    matches: list[tuple[int, str, int, str | None, int]],
    by_doc: dict[tuple[str, int], list[dict[str, object]]],
    documents: dict[str, dict[str, object]],
    profile: str,
) -> dict[str, tuple[str, str]]:
    """One profile's layered key -> (value, source file) map: every slice
    applying to `profile` (its own `effective_profile` `None` or exactly
    `profile`), ordered lowest-precedence first and merged forward so a
    later slice's key overwrites an earlier one's (D02 §2i: "a later source
    in the list, and a profile variant of any source, both win over what
    came before").

    Sort key: source precedence first (`source_index`); WITHIN one source,
    three precedence tiers, lowest first (fix round 1, I-1 — the controller
    ruling on Spring's own real resource order): 0 = an unlocked base
    document, 1 = a document of the BASE FILE activated by
    `from_document_key`, 2 = a whole variant FILE named by the filename
    marker — a profile-activated document never outranks a same-profile
    variant FILE, even when that document's own `doc_index` is numerically
    higher than the variant file's (which is always `0`, being its own,
    separate, single/multi-document file). `doc_index` only breaks a tie
    WITHIN one tier, so a later document in one multi-doc file still
    overrides an earlier one at the same tier. `document_id` breaks any
    remaining tie for total determinism (NFR-1)."""
    applicable = [
        (source_index, document_id, doc_index, variant_tier)
        for (source_index, document_id, doc_index, effective_profile, variant_tier) in matches
        if effective_profile is None or effective_profile == profile
    ]
    applicable.sort(key=lambda row: (row[0], row[3], row[2], row[1]))

    merged: dict[str, tuple[str, str]] = {}
    for _, document_id, doc_index, _ in applicable:
        relative_path = str(documents[document_id]["relative_path"])
        doc_entries = sorted(
            by_doc.get((document_id, doc_index), []), key=lambda entry: int(str(entry["seq"]))
        )
        for entry in doc_entries:
            merged[str(entry["key_path"])] = (str(entry["value"]), relative_path)
    return merged


def _normalized_index(merged: dict[str, tuple[str, str]], key_matching: str) -> dict[str, str]:
    """Maps a normalized key spelling back to the merged map's own key, for
    `${...}` reference lookups. `key_matching: exact` (D02 §2i) is the
    identity normalization — a catalog declaring it never gets the relaxed
    behaviour by accident. First-inserted wins a collision, which is
    `merged`'s own deterministic (layering) order, never dict-iteration
    happenstance."""
    index: dict[str, str] = {}
    for key in merged:
        normalized = normalize_key(key) if key_matching == "relaxed" else key
        index.setdefault(normalized, key)
    return index


def _resolve_row(
    key: str,
    profile: str,
    merged: dict[str, tuple[str, str]],
    normalized_index: dict[str, str],
    placeholders: dict[str, str],
    key_matching: str,
    remote_prefixes: tuple[str, ...],
) -> dict[str, object]:
    if key not in merged:
        # Genuinely undeclared for this profile — no file won precedence,
        # so there is no source to name (D01: an unresolved row carries
        # "the same key and environment"; `value` is NULL exactly when a
        # reason is set, `source` right along with it here since none ever
        # existed).
        return {
            "key": key,
            "value": None,
            "source": None,
            "environment": profile,
            "unresolved_reason": EXTERNAL,
            "unresolved_detail": not_set(key),
        }
    raw_value, source_file = merged[key]
    if remote_prefixes and raw_value.startswith(remote_prefixes):
        # A `spring.config.import`-shaped URL (D02 §2i's `remote_prefixes`)
        # is checked on the WINNING raw value, before any placeholder
        # substitution — the config-server case is a literal import
        # string, never itself a placeholder reference.
        # The detail names the prefix that matched, not the whole value: a config-server
        # URL can carry credentials, and a detail is printed at every exit.
        prefix = next(p for p in remote_prefixes if raw_value.startswith(p))
        return {
            "key": key,
            "value": None,
            "source": source_file,
            "environment": profile,
            "unresolved_reason": EXTERNAL,
            "unresolved_detail": f"{key} is imported from a remote source (prefix {prefix})",
        }
    resolved, reason = substitute(
        raw_value,
        placeholders,
        _layered_lookup(merged, normalized_index, placeholders, key_matching, profile, [key]),
    )
    if reason is not None:
        return {
            "key": key,
            "value": None,
            "source": source_file,
            "environment": profile,
            "unresolved_reason": reason.reason,
            "unresolved_detail": reason.detail,
        }
    return {
        "key": key,
        "value": resolved,
        "source": source_file,
        "environment": profile,
        "unresolved_reason": None,
        "unresolved_detail": None,
    }


def substitute(
    raw: str,
    placeholders: Mapping[str, str],
    lookup: Callable[[str], tuple[str | None, Unresolved | None]],
) -> tuple[str | None, Unresolved | None]:
    """The project's one placeholder rule: `${key:default}` substitution with
    D02 §2i's `placeholders` delimiters and `default_separator`, read the way
    Spring's own `PlaceholderParser` reads them (CP-48, `spring-core` 7.0.9).
    `lookup(ref_key)` returns `(value, None)` or `(None, Unresolved)` — what a key
    MEANS (the layered map, one environment's resolved rows) is the caller's.

    A placeholder ends at the closer that BALANCES it, the `nest` opener counted
    on the way (CP-48 rows 2-3; `${` itself where a model declares none); an
    opener with no end is text and the scan goes on after it (row 4). Its inside
    is read again: the key is everything before the first separator in its text,
    any placeholder there resolved first, and the default everything after it
    (rows 5-6). Where `lookup` cannot answer the key, the default is resolved
    through the SAME lookup (row 7) — `${a:${b}}` is `b`'s value — so a cycle
    through a default is the lookup's to report, as any other cycle is (row 8).

    Returns `(resolved_string, None)` on success or `(None, Unresolved)` on
    failure — a single embedded failure fails the WHOLE value; this pass
    never emits a partially-substituted string, the same "unresolved is an
    answer" discipline every other engine keeps for a declared capture that
    could not be read."""
    open_ = placeholders.get("open", "${")
    close_ = placeholders.get("close", "}")
    nest = placeholders.get("nest", open_)
    separator = placeholders.get("default_separator", ":")
    parts = _placeholder_parts(raw, open_, close_, nest)
    return _resolved_parts(parts, separator, lookup)


# A parsed string: its text, and each placeholder as the parts of its own inside.
type _Parts = list[str | _Parts]


def _placeholder_parts(text: str, open_: str, close_: str, nest: str) -> _Parts:
    """`text` as text and placeholders, each placeholder its inside parsed in turn
    (CP-48 row 5). Adjacent text is one piece, as `PlaceholderParser.addText` keeps it,
    so a separator is found in the text it sits in."""
    parts: _Parts = []

    def text_piece(piece: str) -> None:
        if not piece:
            return
        if parts and isinstance(parts[-1], str):
            parts[-1] += piece
        else:
            parts.append(piece)

    position = 0
    start = text.find(open_)
    while start != -1:
        end = _placeholder_end(text, start + len(open_), close_, nest)
        if end == -1:
            # No closer balances this opener: it is text, and the scan resumes just
            # after it (CP-48 row 4).
            text_piece(text[position : start + len(open_)])
            position = start + len(open_)
        else:
            text_piece(text[position:start])
            parts.append(_placeholder_parts(text[start + len(open_) : end], open_, close_, nest))
            position = end + len(close_)
        start = text.find(open_, position)
    text_piece(text[position:])
    return parts


def _placeholder_end(text: str, index: int, close_: str, nest: str) -> int:
    """Where the placeholder whose inside starts at `index` ends: the first closer at
    depth zero, each `nest` passed raising the depth and each closer above zero lowering
    it (CP-48 row 3, `nextValidEndPrefix`). -1 where none does."""
    depth = 0
    while index < len(text):
        if text.startswith(close_, index):
            if depth == 0:
                return index
            depth -= 1
            index += len(close_)
        elif text.startswith(nest, index):
            depth += 1
            index += len(nest)
        else:
            index += 1
    return -1


def _resolved_parts(
    parts: _Parts, separator: str, lookup: Callable[[str], tuple[str | None, Unresolved | None]]
) -> tuple[str | None, Unresolved | None]:
    """Every piece of `parts` resolved and joined, or the first failure's reason."""
    resolved: list[str] = []
    for part in parts:
        if isinstance(part, str):
            resolved.append(part)
            continue
        value, reason = _resolved_placeholder(part, separator, lookup)
        if value is None:
            return None, reason
        resolved.append(value)
    return "".join(resolved), None


def _resolved_placeholder(
    inside: _Parts, separator: str, lookup: Callable[[str], tuple[str | None, Unresolved | None]]
) -> tuple[str | None, Unresolved | None]:
    """One placeholder: its key's parts resolved and looked up, and where `lookup` cannot
    answer, its default's parts resolved through the same lookup (CP-48 row 7). The
    separator splits the first piece of TEXT holding it, never a nested placeholder's own
    (row 6) — so `${k:a:b}` defaults to `a:b`."""
    key_parts: _Parts = []
    default_parts: _Parts | None = None
    for index, part in enumerate(inside):
        if isinstance(part, str) and separator and separator in part:
            key_text, default_text = part.split(separator, 1)
            key_parts.append(key_text)
            default_parts = [default_text, *inside[index + 1 :]]
            break
        key_parts.append(part)
    key, reason = _resolved_parts(key_parts, separator, lookup)
    if key is None:
        return None, reason
    value, reason = lookup(key)
    if value is not None:
        return value, None
    if default_parts is None:
        return None, reason
    return _resolved_parts(default_parts, separator, lookup)


def _layered_lookup(
    merged: dict[str, tuple[str, str]],
    normalized_index: dict[str, str],
    placeholders: dict[str, str],
    key_matching: str,
    profile: str,
    stack: list[str],
) -> Callable[[str], tuple[str | None, Unresolved | None]]:
    """`resolve_config`'s own lookup for `substitute`: a `${ref_key}` resolved
    against the layered map `_layer` built for one profile, recursively.
    `stack` carries the chain of merged-map keys currently being resolved,
    INCLUDING the top-level key being answered for — a self-reference is
    caught the same way a longer cycle is, on the very first lookup."""

    def lookup(ref_key: str) -> tuple[str | None, Unresolved | None]:
        return _resolve_reference(
            ref_key, merged, normalized_index, placeholders, key_matching, profile, stack
        )

    return lookup


def _resolve_reference(
    ref_key: str,
    merged: dict[str, tuple[str, str]],
    normalized_index: dict[str, str],
    placeholders: dict[str, str],
    key_matching: str,
    profile: str,
    stack: list[str],
) -> tuple[str | None, Unresolved | None]:
    """One `${ref_key}` lookup: relaxed or exact per the model's own
    `key_matching` — `ref_key` itself is normalized here the same way
    `_normalized_index` normalized every merged key, so a relaxed model
    matches `${MY_KEY}` against a declared `my-key` from either direction.
    Looked up against the SAME layered map the top-level key came from — a
    placeholder always resolves within its own profile's own layering,
    never across profiles."""
    lookup = normalize_key(ref_key) if key_matching == "relaxed" else ref_key
    target = normalized_index.get(lookup)
    if target is None:
        # RULING (2F design §2): any unresolvable placeholder whose key is
        # simply absent is `external`: the deployment sets it. The model's OWN
        # sources declare no environment import (Spring's 2F model declares none),
        # so a `${}` default chain ending in what looks like an env-var name
        # (`${SOME_VAR}`) is still plain `external` here, not a finer split.
        return None, Unresolved(EXTERNAL, not_set(ref_key))
    if target in stack:
        return None, Unresolved(CYCLE, _cycle_detail(stack[stack.index(target) :], target))
    raw_value, _source = merged[target]
    return substitute(
        raw_value,
        placeholders,
        _layered_lookup(
            merged, normalized_index, placeholders, key_matching, profile, stack + [target]
        ),
    )


def _cycle_detail(chain: list[str], target: str) -> str:
    """A cycle as a person reads it: each key refers to the next, and the last refers back
    to `target`, the key the chain began at (`a refers to b, which refers back to a`)."""
    if len(chain) == 1:
        return f"{target} refers back to itself"
    followed = ", which refers to ".join(chain[1:])
    return f"{chain[0]} refers to {followed}, which refers back to {target}"


def _match_source(pattern: str, filename: str, allow_placeholder: bool) -> str | None:
    """Matches one `config_model.sources` pattern against a file's relative
    path (D02 §2i: "a `{profile}` (or `{-profile}`) placeholder may sit
    ANYWHERE in a source pattern... with the empty match naming the base
    file"). Returns the profile the file names — `""` for the base file, a
    profile name for a variant — or `None` when the file does not match
    this source at all.

    `allow_placeholder` is `profiles.from_filename` having been declared at
    all (M-a, fix round 1): filename splitting is one of D02 §2i's three
    named profile mechanisms, not an ambient behaviour of the pattern
    grammar, so a pattern spelling `{-profile}`/`{profile}` without a
    declared `from_filename` never splits on it — it falls straight to the
    literal, whole-string branch below, where such a pattern (containing a
    brace no real filename ever will) simply matches nothing.

    `{-profile}` is Spring's own dashed convention: nothing at all for the
    base file, `-{profile}` for a variant (`application-prod.yml`).
    `{profile}` (reserved for a layout like node-config's whole-filename
    `{profile}.json`) takes the bare match either way, base or not. A
    pattern with neither placeholder — or `allow_placeholder` False —
    matches only the literal filename, its own profile always the base
    (`""`) — a source with no variant mechanism of its own."""
    if allow_placeholder:
        for placeholder, dashed in (("{-profile}", True), ("{profile}", False)):
            if placeholder not in pattern:
                continue
            prefix, suffix = pattern.split(placeholder, 1)
            if not filename.startswith(prefix) or not filename.endswith(suffix):
                return None
            end = len(filename) - len(suffix) if suffix else len(filename)
            middle = filename[len(prefix) : end]
            if not dashed:
                return middle
            if middle == "":
                return ""
            if middle.startswith("-"):
                return middle[1:]
            return None
    return "" if pattern == filename else None


def environment_lookup(
    config: list[dict[str, object]], key_matching: str
) -> Callable[[str], tuple[str | None, Unresolved | None]]:
    """`substitute`'s lookup over ONE environment's resolved rows, the one lookup both
    per-environment readers use (`resolve/passes/resolved_schedules.py`,
    `resolve/passes/resolved_peers.py`). Where relaxed matching folds two configured spellings
    onto one key, the first row in the `resolved_config` named query's order (`ORDER BY environment, key`) wins — the alphabetically first
    spelling. That DIVERGES from `_normalized_index`, which takes the
    first in merged-layering order; a known divergence, logged rather than matched here,
    because `resolved_config` keeps no layering order to match it with. A row resolved to
    no value answers its own reason and detail; a key no row names is `external`, as
    `resolve_config` answers a reference to a key its layering never declared."""

    def keyed(key: str) -> str:
        return normalize_key(key) if key_matching == "relaxed" else key

    index: dict[str, tuple[str | None, Unresolved | None]] = {}
    for row in config:
        value = row["value"]
        answer = (
            (str(value), None)
            if value is not None
            else (
                None,
                Unresolved(
                    str(row["unresolved_reason"] or EXTERNAL),
                    str(row["unresolved_detail"] or not_set(str(row["key"]))),
                ),
            )
        )
        index.setdefault(keyed(str(row["key"])), answer)

    def lookup(ref_key: str) -> tuple[str | None, Unresolved | None]:
        return index.get(keyed(ref_key), (None, Unresolved(EXTERNAL, not_set(ref_key))))

    return lookup


PASS = Pass(
    "resolve_config",
    lambda run: resolve_config(run.workspace, run.catalogs),
)
