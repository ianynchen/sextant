"""Reads Sextant's own catalog files from a directory (D02 §1, §6).

Structural validation lives in this package, at the edge, because the values reach
the derivation as bound parameters. What this cannot check is whether an engine
implements the declared `style`: that is knowledge of `application/resolve`,
which this layer must not import, so the style is checked where the engines
are — carrying `Catalog.source` so the error still names the file."""

import functools
import pickle
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.domain.closed_sets import Direction, Protocol
from sextant.domain.symbols import type_descriptor
from sextant.ingress.catalogs.argument_checks import check_argument_references
from sextant.ingress.catalogs.bean_model_check import check_bean_model
from sextant.ingress.catalogs.catalog_fields import (
    closed_or_absent,
    is_declaration_only,
    required_of,
    root_kind,
)
from sextant.ingress.catalogs.detect_fields import (
    coordinates_of,
    detect_required,
    detect_satisfied_by,
    detect_superseded_by,
    slice_outside,
)
from sextant.ingress.catalogs.dispatch_blocks import (
    check_mechanisms,
    dispatch,
    dispatch_implementations,
    dispatch_receives,
    dispatch_registrations,
    dispatch_sends,
    dispatch_views,
    handler_sends,
)
from sextant.ingress.catalogs.effect_entries import (
    environment_read,
    hand_off_effect,
    returns_argument,
    terminals,
)
from sextant.ingress.catalogs.entry_identities import (
    check_made_by,
    declared_method,
    hoisted,
    identities_of,
    matching_keys,
)
from sextant.ingress.catalogs.model_attachment import (
    bean_model_of,
    shape_model_of,
    with_client_model,
    with_step_model,
)
from sextant.ingress.catalogs.server_entries import (
    dispatcher,
    server_key,
    server_word,
    server_words,
)
from sextant.ingress.catalogs.shape_model_check import check_shape_model

# The safe loader, compiled where the interpreter has the C library and pure
# Python where it does not — the same YAML subset, the same Python objects
# for every shipped catalog and shape model (`test_the_two_safe_loaders_read_
# every_shipped_catalog_identically` pins that, because the two are known to
# disagree on a few YAML 1.1 corners none of ours use). Pure Python read the
# 79 catalogs in 0.18s on EVERY analyze, whichever module was being analysed
# (docs/performance.md C).
_SAFE_LOADER: type[yaml.SafeLoader] = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@functools.cache
def _parsed(text: str) -> bytes:
    return pickle.dumps(yaml.load(text, Loader=_SAFE_LOADER))


def _load(text: str) -> Any:
    # One `load` reads every file several times (once per table it builds), and a process
    # that resolves more than once reads them all again. Parsed once per TEXT; each caller
    # gets its own objects, so one that alters what it was given alters no other's.
    return pickle.loads(_parsed(text))


class YamlCatalogSource:
    """The CatalogSource port over a directory of `*.yml` files."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def _models(self, subdirectory: str) -> dict[str, dict[str, Any]]:
        """The models one subdirectory holds, by id — `shape-models` (D02 §1b),
        `bean-models` (D02 §1c), `step-models` (spec 2026-09-21 §5) and
        `client-models` (spec 2026-10-26 §3g), one read
        for each.

        A SUBDIRECTORY rather than more files beside the catalogs, because a
        model is not a catalog: it declares no `style`, no `matches` and
        no boundary, and thirteen places in this repository glob
        `catalogs/*.yml` expecting every hit to be one. Keeping it out of that
        glob means none of them has to learn an exception, and the two that DO
        need it — `api.module_identity.catalog_hash`, so an edit here changes the analysis
        identity, and the projection ratchet, so the wire-type table is still
        checked against the extractor — say so where they read it.

        Absent directory is an empty mapping, not an error: a repository's own
        catalog set (D02 §6) may hold no model, and a catalog naming one it
        cannot see fails in `_named_model` with the file's name attached.
        """
        directory = self._directory / subdirectory
        models: dict[str, dict[str, Any]] = {}
        for path in sorted(directory.glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise CatalogError(f"loading model {path}: not a YAML mapping")
            models[str(required_of(raw, "id", path))] = raw
            if subdirectory == "bean-models":
                check_bean_model(raw, path)
            if subdirectory == "shape-models":
                check_shape_model(raw, path)
        return models

    def bean_models(self) -> dict[str, dict[str, Any]]:
        """Every bean model this source holds, by id (D02 §1c). The value walk reads all of
        them, whatever model a catalog names: which value a container-filled parameter
        receives is a fact about the module's container, not about the catalog that asks
        (spec 2026-11-05 di-recipe-hop §2). Each model is checked as `_models` checks it."""
        return self._models("bean-models")

    def server_model(self) -> list[dict[str, Any]]:
        """The SERVER's own path prefix, as configuration keys per framework and version
        (`server-models/*.yml`, spec 2026-10-18 §3).

        **Not on a catalog, because it is not a catalog's fact.** A context path belongs to
        the embedded container: a module that sets one serves every endpoint under it,
        including rows `spring-data-rest` and `spring-actuator` derive. Catalogs are flat —
        no `family:` key — so per-catalog declaration would be the same block in ten files,
        each holding a fact none of them owns, and the next catalog written would forget it
        and publish unprefixed paths with nothing failing.

        **Each row carries a framework and a VERSION RANGE because both narrower gates
        rot.** A build coordinate rots: Boot 4 renamed `spring-boot-starter-web` to
        `spring-boot-starter-webmvc`, so a gate on the old spelling is inert on
        `spring-petclinic-rest`, the one corpus that sets a prefix. A bare key rots too:
        `server.context-path` became `server.servlet.context-path` in Boot 2. Picking by the
        framework version the module actually uses is the only shape that stays correct
        rather than going quiet — ruled by the user 2026-10-18.

        Read whole and interpreted by `resolve/passes/path_prefix.py`, as `value_model` and
        `type_model` below are read by their own consumers. Validated HERE, loudly, because
        a `.yml` under `catalogs/` is an instruction written for Sextant and a typo that
        read as "prefix nothing" would be indistinguishable from a module that configures
        none.
        """
        model: list[dict[str, Any]] = []
        for path in sorted((self._directory / "server-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise CatalogError(f"loading server model {path}: not a YAML mapping")
            entries = raw.get("prefixes")
            if not isinstance(entries, list):
                raise CatalogError(f"loading server model {path}: `prefixes` must be a list")
            # Ruling 3's two vocabularies, declared in the file because both are framework
            # words: what serves a catalog's rows (`dispatchers`), and the stacks a module
            # can run on, each with the coordinates that select it.
            dispatchers = server_words(raw, "dispatchers", path)
            stacks = raw.get("stacks")
            if not isinstance(stacks, list) or not stacks:
                raise CatalogError(
                    f"loading server model {path}: `stacks` is a non-empty list, got {stacks!r}"
                )
            for stack in stacks:
                coordinates = stack.get("coordinates") if isinstance(stack, dict) else None
                if (
                    not isinstance(stack, dict)
                    or "stack" not in stack
                    or not isinstance(coordinates, list)
                    or not coordinates
                ):
                    raise CatalogError(
                        f"loading server model {path}: each `stacks` item is "
                        f"`{{stack, coordinates: [group:artifact…]}}`, got {stack!r}"
                    )
                # IN ORDER: the first stack whose coordinates the module carries is its
                # stack, which is how the framework's own deduction reads.
                model.append(
                    {
                        "deduces": str(stack["stack"]),
                        "coordinates": [str(one) for one in coordinates],
                    }
                )
            stack_names = {str(stack["stack"]) for stack in stacks}
            for entry in entries:
                required = {"framework", "versions", "measured", "stack", "keys", "protocols"}
                if not isinstance(entry, dict) or not required <= set(entry):
                    raise CatalogError(
                        f"loading server model {path}: each entry is a mapping with "
                        f"`framework`, `versions`, `measured` — the versions whose own "
                        f"metadata was read (§5.4) — `stack`, `keys` and `protocols`, "
                        f"got {entry!r}"
                    )
                keys = entry["keys"]
                protocols = entry["protocols"]
                measured = entry["measured"]
                for name, value in (
                    ("keys", keys),
                    ("protocols", protocols),
                    ("measured", measured),
                ):
                    if not isinstance(value, list) or not value:
                        raise CatalogError(
                            f"loading server model {path}: `{name}` must be a non-empty list, "
                            f"got {value!r}"
                        )
                model.append(
                    {
                        "framework": str(entry["framework"]),
                        "versions": str(entry["versions"]),
                        "measured": [str(one) for one in measured],
                        "stack": server_word(entry["stack"], stack_names, "stack", path),
                        # ORDERED: the keys compose left to right, each for the
                        # dispatchers it applies to (ruling 3).
                        "keys": [server_key(key, dispatchers, path) for key in keys],
                        "protocols": [str(one) for one in protocols],
                    }
                )
            # **The per-package prefix declaration** (spec 2026-10-18 §4), a sibling block
            # rather than another `prefixes` entry: it names framework SYMBOLS instead of
            # configuration keys, so one shape would have to carry two unrelated sets of
            # required fields. Validated with the same loudness for the same reason.
            installed = raw.get("class_path_prefixes")
            if installed is not None:
                required = {
                    "framework",
                    "measured",
                    "protocols",
                    "installer",
                    "entry",
                    "matcher",
                    "package_of",
                    "package_name",
                    "annotation_test",
                }
                if not isinstance(installed, dict) or not required <= set(installed):
                    raise CatalogError(
                        f"loading server model {path}: `class_path_prefixes` is a mapping with "
                        f"{sorted(required)} — `package_of`/`package_name` being the pair that "
                        f"tells a package predicate from any other match — got {installed!r}"
                    )
                # The two LISTS are validated as lists, not merely as present: a string
                # where a list belongs iterates into its characters, and `protocols: http`
                # would then match no protocol and silence the whole reader rather than
                # failing. Loudly here is the only place it can be caught (§13.6).
                for named in ("measured", "protocols"):
                    if not isinstance(installed[named], list) or not installed[named]:
                        raise CatalogError(
                            f"loading server model {path}: `class_path_prefixes.{named}` is a "
                            f"non-empty list, got {installed[named]!r}"
                        )
                model.append(
                    {
                        "installed": True,
                        "framework": str(installed["framework"]),
                        "measured": [str(one) for one in installed["measured"]],
                        "protocols": [str(one) for one in installed["protocols"]],
                    }
                    | {
                        named: declared_method(installed[named], f"{path}: `{named}`")
                        for named in (
                            "installer",
                            "entry",
                            "matcher",
                            "package_of",
                            "package_name",
                            "annotation_test",
                        )
                    }
                )
        return model

    def type_model(self) -> list[dict[str, Any]]:
        """Which types may stand where another is declared (`type-models/*.yml`).

        A `single_call` row's own `descriptor` says what type it accepts at its
        destination position, and a producing call says what it returns. The LANGUAGE
        separates two overloads by exactly that — name and parameter types in order — so a
        producer
        whose return type cannot be the declared type did not produce that value, and a
        destination read through it is a wrong row at `resolved`.

        **It is declared rather than scanned, and that is measured rather than
        preferred.** `type_hierarchy` records what a class in the module under analysis
        extends; the types here are in the JDK and in dependency jars, so it carries no
        row for any of them — zero across every corpus, with two fixtures holding an
        empty table. A dependency becomes readable only under `extract_libraries` and the
        JDK never does, so reading conformance from the scan would make a destination
        resolve or not depending on a scan option: one source tree, two answers. §8.2
        refuses that shape, and a declared table answers the same either way.

        Entries are `{subtype, supertype, by}` and the relation is CONFORMANCE, not
        `extends`: one shipped collection interface reaches its supertype through an
        intermediate interface on the platform version this repo builds with, and directly
        on an older one, so an edge is version-scoped where the relation is not. `by` carries the `javap` that measured it (§8.1, §7b).
        """
        model: list[dict[str, Any]] = []
        for path in sorted((self._directory / "type-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise CatalogError(f"loading type model {path}: not a YAML mapping")
            entries = raw.get("conformance")
            if not isinstance(entries, list):
                raise CatalogError(f"loading type model {path}: `conformance` must be a list")
            for entry in entries:
                if not isinstance(entry, dict) or not {"subtype", "supertype", "by"} <= set(entry):
                    raise CatalogError(
                        f"loading type model {path}: each entry is a mapping with "
                        f"`subtype`, `supertype` and `by` — the measurement behind it, "
                        f"never a recollection (§8.1) — got {entry!r}"
                    )
                model.append(
                    {
                        "subtype": str(entry["subtype"]),
                        "supertype": str(entry["supertype"]),
                        "by": str(entry["by"]),
                    }
                )
        return model

    def not_hand_offs(self) -> tuple[str, ...]:
        """Every call `value-models/*.yml` declares under `not_hand_offs` (spec 2026-11-02, the
        user's rulings on compiler null checks, 2026-11-02, and on the JDK's, 2026-11-03): a call
        to one takes a value without being a hand-off of it, so the value walk's `escapes` window
        reads it as nothing. Each entry is `{owner, methods?, by}`, `by` required as
        `identified_by`'s is. Without `methods` the entry is the whole owner, spelled as a type
        symbol (`a/b/Owner#`); with it, each named method of that owner, spelled as the type
        symbol followed by the name (`a/b/Owner#method`), every overload of the name included.
        `methods` is a non-empty list of identifiers, refused otherwise. Sorted, so two runs
        build one tuple (NFR-1)."""
        declared_calls: set[str] = set()
        for path in sorted((self._directory / "value-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            declared = raw.get("not_hand_offs") if isinstance(raw, dict) else None
            if declared is None:
                continue
            if not isinstance(declared, list):
                raise CatalogError(f"loading value model {path}: `not_hand_offs` must be a list")
            for entry in declared:
                if not isinstance(entry, dict) or not entry.get("owner") or not entry.get("by"):
                    raise CatalogError(
                        f"loading value model {path}: a `not_hand_offs` entry needs an `owner` "
                        f"and the `by` that justifies it, got {entry!r}"
                    )
                unknown = sorted(set(entry) - {"owner", "methods", "by"})
                if unknown:
                    raise CatalogError(
                        f"loading value model {path}: a `not_hand_offs` entry declares "
                        f"`owner`, `methods` and `by`; unknown {unknown}"
                    )
                # Dotted, as every catalog spells a type (2E-prep §1c); the facts' symbol
                # form is what a call site's `owner` carries.
                owner = type_descriptor(str(entry["owner"]))
                if "methods" not in entry:
                    declared_calls.add(owner)
                    continue
                methods = entry["methods"]
                if (
                    not isinstance(methods, list)
                    or not methods
                    or not all(isinstance(name, str) and name.isidentifier() for name in methods)
                ):
                    raise CatalogError(
                        f"loading value model {path}: a `not_hand_offs` entry's `methods` is a "
                        f"non-empty list of method names of `{entry['owner']}`, got {methods!r}"
                    )
                declared_calls.update(owner + str(name) for name in methods)
        return tuple(sorted(declared_calls))

    def hand_off_effects(self) -> tuple[dict[str, Any], ...]:
        """Every entry `value-models/*.yml` declares under `hand_off_effects` (spec
        2026-11-02 rule 7, ruled by the user that day; D02 §1f): what a DECLARED call does to
        a value handed to it at one argument, as measured. Each entry is `{owner, method,
        descriptor, arg, binds?, refuses?, by}`:

        - `arg` — the argument the value is handed at, `argN`;
        - `binds` — `{part, to}`: where the value's `part` is not yet bound, the call binds
          it to the value at argument `to` (`argN`); no other part of the value changes;
        - `refuses` — when the call throws instead: `bound_elsewhere`, the `binds` part
          already bound to another value. The one condition shipped, a closed set;
        - `hands_to` — `[{owner, method, descriptor, arg}]`, interface methods the call hands
          the value on to, whose module bodies the walk reads as a lambda's capture;
        - `by` — the probe row that measured it, required as `identified_by`'s is.

        A call the value is handed to that no entry states is unknown (rule 2), so every key
        is checked here and a malformed entry is refused, naming the file. Sorted, so two
        runs build one tuple (NFR-1)."""
        effects: list[dict[str, Any]] = []
        for path in sorted((self._directory / "value-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            declared = raw.get("hand_off_effects") if isinstance(raw, dict) else None
            if declared is None:
                continue
            if not isinstance(declared, list):
                raise CatalogError(f"loading value model {path}: `hand_off_effects` must be a list")
            for entry in declared:
                effects.append(hand_off_effect(entry, path))
        return tuple(
            sorted(effects, key=lambda e: (e["owner"], e["method"], e["descriptor"], e["arg"]))
        )

    def returns_arguments(self) -> tuple[dict[str, Any], ...]:
        """Every entry `value-models/*.yml` declares under `returns_argument` (design
        2026-11-06-reading-decorators §3d and §3e, approved; D02 §1f): a library call that
        hands back one of its arguments. Each entry is `{owner, method, <form>: argN, by}`
        with exactly one form:

        - `returns` — the call returns its argument N;
        - `result_returns` — calling the call's result returns THAT call's argument N (a
          decorator factory whose decorator hands the function back: click's `option`);
        - `result_calls` — calling the call's result runs the call's own argument N with the
          same arguments (a wrapper: `functools.cache`);
        - `returns_receiver: true` — the call returns the object it is called on (ruling 4 of
          spec 2026-10-30, the same word; plan 3 R13: `httpx.Client.__enter__`);
        - `by` — the probe that measured it, required as `identified_by`'s is.

        A call stated twice is refused naming the file, as `identified_by`'s is: two entries
        citing two probes would leave whichever file sorts first. Sorted, so two runs build
        one tuple (NFR-1)."""
        stated: dict[tuple[str, str], tuple[dict[str, Any], Path]] = {}
        for path in sorted((self._directory / "value-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            declared = raw.get("returns_argument") if isinstance(raw, dict) else None
            if declared is None:
                continue
            if not isinstance(declared, list) or not declared:
                raise CatalogError(
                    f"loading value model {path}: `returns_argument` must be a non-empty list"
                )
            for entry in declared:
                read = returns_argument(entry, path)
                key = (read["owner"], read["method"])
                if key in stated:
                    raise CatalogError(
                        f"loading value model {path}: `returns_argument` states "
                        f"`{entry['owner']}.{entry['method']}`, which "
                        f"{stated[key][1].name} already states — one call is stated once"
                    )
                stated[key] = (read, path)
        return tuple(read for _, (read, _) in sorted(stated.items()))

    def environment_reads(self) -> tuple[dict[str, Any], ...]:
        """Every entry `value-models/*.yml` declares under `environment_reads` (plan 3 Task 3,
        approved N1): a call that reads a deployment-set key by name, so its value is the
        expression `${KEY}`, or `${KEY:-default}` with a literal default. Each entry is `{owner,
        method, key_arg, default_arg?, by}`: `key_arg` the argument naming the key, `default_arg`
        the argument carrying a default (rendered after the key); both an integer or
        `{keyword: name}` / `{arg: N, keyword: name}` as every `*_arg` is. Returned in the
        `returns_arguments` row shape with form `environment_read`, so it rides the same
        plumbing to the value walk. A call stated twice is refused naming the file."""
        stated: dict[tuple[str, str], dict[str, Any]] = {}
        for path in sorted((self._directory / "value-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            declared = raw.get("environment_reads") if isinstance(raw, dict) else None
            if declared is None:
                continue
            if not isinstance(declared, list) or not declared:
                raise CatalogError(
                    f"loading value model {path}: `environment_reads` must be a non-empty list"
                )
            for entry in declared:
                read = environment_read(entry, path)
                key = (read["owner"], read["method"])
                if key in stated:
                    raise CatalogError(
                        f"loading value model {path}: `environment_reads` states "
                        f"`{entry['owner']}.{entry['method']}` twice — one call is stated once"
                    )
                stated[key] = read
        return tuple(read for _, read in sorted(stated.items()))

    def key_reads(self) -> tuple[dict[str, Any], ...]:
        """Every entry `value-models/*.yml` declares under `key_reads` (ruling R3 of
        2026-11-25, design note approved 2026-11-25): an object whose attribute read is the
        configuration key of that name, so the read's value is the expression `${NAME}`.
        Each entry is `{owner, by}`, `owner` the object as the facts name it (the module that
        binds it, then its name). Returned in the `returns_arguments` row shape with form
        `key_read`, so it rides the same plumbing to the value walk. An owner stated twice is
        refused naming the file."""
        stated: dict[str, dict[str, Any]] = {}
        for path in sorted((self._directory / "value-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            declared = raw.get("key_reads") if isinstance(raw, dict) else None
            if declared is None:
                continue
            if not isinstance(declared, list) or not declared:
                raise CatalogError(
                    f"loading value model {path}: `key_reads` must be a non-empty list"
                )
            for entry in declared:
                if (
                    not isinstance(entry, dict)
                    or set(entry) - {"owner", "by"}
                    or not isinstance(entry.get("owner"), str)
                    or not entry.get("by")
                ):
                    raise CatalogError(
                        f"loading value model {path}: a `key_reads` entry is `{{owner, by}}`, "
                        f"got {entry!r}"
                    )
                owner = type_descriptor(str(entry["owner"]))
                if owner in stated:
                    raise CatalogError(
                        f"loading value model {path}: `key_reads` states `{entry['owner']}` "
                        f"twice — one object is stated once"
                    )
                stated[owner] = {"owner": owner, "form": KEY_READ, "by": str(entry["by"])}
        return tuple(read for _, read in sorted(stated.items()))

    def value_model(self) -> list[dict[str, Any]]:
        """The identity of every PRODUCING call this source knows (spec 2026-09-22 §2,
        D02 §1f): which argument of a call carries the value its result stands for.

        Two declaration sites, one table. The entries `value-models/*.yml` declares come
        first, then every hop declaration already written on a catalog (`_HOP_KEYS`, four
        of them), HOISTED — the same three fields saying the same thing, so no catalog
        edit is forced and nothing changes behaviour (§2a step 1).

        **Declared first, and that ordering is a reading convenience rather than a safety
        property.** It decides which entry a reader meets first and which `by` travels
        beside it. It excludes nothing: `matching_keys` includes `arity` and `descriptor`,
        so a discriminated entry and a bare one COEXIST, and a site the discriminated one
        turns away still matches the bare one. The estate HAD one such disagreement — an
        overload discriminator two consuming catalogs declared and three did not, where the
        bare entry also matched overloads whose argument 0 is something else entirely — and
        what closed it was editing those three catalogs so the bare spelling no longer
        exists, not the order of this list. `value-models/jdk.yml` records the measurement
        that settled it.

        Deduplicated by what an entry MATCHES on (`matching_keys`, so a declared entry and
        the hoisted catalog spelling of the same producer are one entry, the declared one),
        and otherwise in declaration order — `value-models/` by
        filename, then the catalogs by filename and document order — so two runs over one
        directory build one table (NFR-1). Twelve rows of one shipped catalog carry the
        same pair of entries between them, and twelve copies of one identity is the
        once-per-consumer shape this table exists to end.

        **`load` calls this and hands the result to every catalog it builds** (Task 7,
        spec §3c's first migration): the walk resolves through it, so it has to reach the
        engines, and `Catalog.value_model` is where they read it. It still re-reads the
        directory rather than sharing `load`'s parse, so that the hoist stays one
        self-contained read Task 10 can narrow without touching the catalog loop; `load`'s
        own call is where what that costs is measured.
        """
        model: list[dict[str, Any]] = []
        # Which file declared each entry, kept so two files claiming one producer are
        # refused by name below rather than resolved by `sorted(glob)`: the loser would
        # vanish silently, and with it the `by` that was its whole justification (§7b).
        declared_in: dict[tuple[tuple[str, Any], ...], tuple[str, Path]] = {}
        for path in sorted((self._directory / "value-models").glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise CatalogError(f"loading value model {path}: not a YAML mapping")
            model_id = str(required_of(raw, "id", path))
            for entry in identities_of(raw, path):
                seen_in = declared_in.get(matching_keys(entry))
                if seen_in is not None:
                    raise CatalogError(
                        f"loading value model {path}: `{model_id}` declares the identity "
                        f"{matching_keys(entry)} that `{seen_in[0]}` ({seen_in[1].name}) "
                        f"already declares — one producer is declared once, and two entries "
                        f"citing two probes would leave whichever file sorts first (D02 §1f)"
                    )
                declared_in[matching_keys(entry)] = (model_id, path)
                model.append(entry)
        for path in sorted(self._directory.glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                hoisted(raw, path, model)
        deduplicated: list[dict[str, Any]] = []
        seen: set[tuple[tuple[str, Any], ...]] = set()
        for entry in model:
            if (identity := matching_keys(entry)) not in seen:
                seen.add(identity)
                deduplicated.append(entry)
        return deduplicated

    def load(self) -> list[Catalog]:
        """Reads every catalog in the directory, sorted by filename.

        Raises `CatalogError` naming the file and the offending value when a
        catalog omits a required field or declares a `protocol` or `direction`
        outside D00's closed sets.
        """
        shape_models = self._models("shape-models")
        bean_models = self._models("bean-models")
        step_models = self._models("step-models")
        client_models = self._models("client-models")
        # Once, here, and handed to every catalog: an identity is declared once per
        # PRODUCER (spec §2), so it belongs to the source rather than to any one file.
        # It re-reads the directory this loop is about to read — measured at 26 ms for the
        # 101 shipped catalogs against 29 ms for `load` itself, on a resolve that takes
        # 0.8 s — and that buys the two readings staying independent, which is what lets
        # Task 10 delete the hop keys from the catalogs without touching this loop.
        identities = self.value_model()
        # The owners whose calls take a value without handing it off (`value-models/`'s
        # `not_hand_offs`, the user's ruling of 2026-11-02), read once like the table above.
        not_hand_offs = self.not_hand_offs()
        # What a declared call does to a value handed to it (`value-models/`'s
        # `hand_off_effects`, spec 2026-11-02 rule 7), read once like the table above.
        hand_off_effects = self.hand_off_effects()
        # What a stated library call does with one of its arguments (`value-models/`'s
        # `returns_argument`, design 2026-11-06-reading-decorators §3d), read once likewise.
        returns_arguments = self.returns_arguments() + self.environment_reads() + self.key_reads()
        # The conformance table, read once per source for the same reason: it is
        # knowledge about TYPES rather than about any one catalog, and the engines need
        # it to refuse a producer whose return type cannot be the declared parameter
        # type (GUIDELINES §8.1 — the language tells two overloads apart by their parameter
        # types, and mirroring a language's own rule is not optional).
        conformance = self.type_model()
        servers = self.server_model()
        # The words a catalog's `dispatcher` may take: every one a server-model key applies
        # to, each already checked against its file's own `dispatchers`.
        dispatchers = {
            one for entry in servers for key in entry.get("keys", ()) for one in key["applies_to"]
        }
        catalogs = []
        for path in sorted(self._directory.glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise CatalogError(f"loading catalog {path}: not a YAML mapping")
            declaration_only = is_declaration_only(raw, path)
            matches = raw.get("matches", {})
            shape = shape_model_of(raw, shape_models, path)
            check_made_by(raw, path)
            check_argument_references(raw, raw.get("style"), path)
            _check_request_body(raw, path)
            catalogs.append(
                Catalog(
                    id=required_of(raw, "id", path),
                    style="" if declaration_only else required_of(raw, "style", path),
                    protocol=closed_or_absent(raw, "protocol", Protocol, path),
                    direction=closed_or_absent(raw, "direction", Direction, path),
                    # Ruling 3 — optional, and a closed word where it is written.
                    dispatcher=dispatcher(raw, dispatchers, path),
                    requires=tuple(raw.get("requires", [])),
                    # Spec 2026-09-21 §5: the step model's `steps` and
                    # `undeclared_steps` merged in beside the catalog's own, so
                    # the engine reads one table; `matches` as written for a
                    # catalog naming no `step_model`.
                    # Spec 2026-10-26 §3g item 2: the client model's `client_base`
                    # merged into the catalog's own the same way — the base a client's
                    # relative calls join is the client's, shared by every catalog
                    # whose calls it issues.
                    matches={}
                    if declaration_only
                    else with_client_model(
                        with_step_model(required_of(raw, "matches", path), raw, step_models, path),
                        raw,
                        client_models,
                        path,
                    ),
                    source=path,
                    detect_coordinates=coordinates_of(raw, path),
                    detect_satisfied_by=detect_satisfied_by(raw, path),
                    detect_superseded_by=detect_superseded_by(raw, path),
                    slice_outside=slice_outside(raw, path),
                    detect_required=detect_required(raw, path),
                    # D02 §2a — optional, and framework-specific: an envelope
                    # type a payload sits inside belongs to the framework that
                    # defines it, so `wrappers` stays on the catalog while the
                    # three payload-TYPE blocks below come from the shared
                    # model (D02 §1b).
                    # A shape model's own envelopes (a serialiser's type that writes the payload it
                    # holds, `SkipJsonSchema[X]`) follow the catalog's: every catalog naming the
                    # model unwraps them (task 9 re-review R2-9).
                    wrappers=[
                        *raw.get("wrappers", []),
                        *(shape.get("wrappers", []) if shape is not raw else []),
                    ],
                    # D02 §2e, §2f, §2g — the shape model's, resolved above. A
                    # catalog naming no `shape_model` and declaring none of the
                    # three still loads and contributes none, which is the
                    # state of every catalog that expands no shape.
                    nullability=shape.get("nullability", {}),
                    serialization=shape.get("serialization", {}),
                    known_types=shape.get("known_types", []),
                    # D02 §2j (W30): a top-level, optional block. Not part of the
                    # shape model — it describes what a CALLEE is, never how a payload
                    # serialises, so a catalog naming a `shape_model` still declares its
                    # own terminals.
                    terminals=terminals(raw, path),
                    # D02 §2i — optional, one per framework family.
                    config_model=raw.get("config_model", {}),
                    # 2G design §7 — optional format vocabulary, carried
                    # through unread here for the same reason `matches` is:
                    # the values are checked against D00's format set where
                    # the ladder reads them (`resolve/passes/format.py`), which is
                    # also where the reserved value is refused.
                    # D02's framework-contract media default, read here for
                    # the first time (2O design §2b). Checked where it is
                    # used — `derived_resource` refuses a catalog of its own
                    # style that declares none — like every other block above.
                    default_produces=tuple(raw.get("default_produces", [])),
                    format_fixed=raw.get("format_fixed", {}),
                    media_formats=raw.get("media_formats", {}),
                    format_any=bool(raw.get("format_any", False)),
                    # The reactor-linking spec, 2026-10-19 — optional, and checked
                    # where the system tier reads it rather than here, like every
                    # other block above. A plain string: it is one key name, and a
                    # catalog declaring several would be claiming a module registers
                    # under more than one name, which no framework here does.
                    participant_name_key=raw.get("participant_name_key"),
                    json_default_markers=raw.get("json_default_markers", []),
                    parse_calls=raw.get("parse_calls", {}),
                    # 2H design §6 — optional, checked where the pass reads it
                    # (`resolve/passes/protocol_hint.py`), which is also where the
                    # target protocol is checked against D00's closed set.
                    protocol_hint=raw.get("protocol_hint", {}),
                    # D02 §2c — optional, checked where the engine reads it
                    # (`resolve/engines/annotation_driven/direction.py`), which is also
                    # where the resolved direction is checked against D00's
                    # closed set and the condition against the engine's own
                    # closed vocabulary.
                    resolves=raw.get("resolves", {}),
                    # D02 §1c — the bean model's mapping, resolved above the
                    # way `shape_model` is; `{}` for a catalog naming none.
                    bean_model=bean_model_of(raw, bean_models, path),
                    # D02 §1c — every bean model, the same mapping on every catalog.
                    bean_models=bean_models,
                    # D02 §1f — the source's own identity table, built above.
                    value_model=identities,
                    not_hand_offs=not_hand_offs,
                    hand_off_effects=hand_off_effects,
                    returns_arguments=returns_arguments,
                    root_kind=root_kind(raw, path),
                    # The source's own type-conformance table, built above.
                    type_model=conformance,
                    # The server's own prefix keys, built above.
                    server_model=servers,
                    # Spec 2026-11-05 §1-§2: how this catalog's dispatch works, what each
                    # declared registration call means, which calls hand a value over and
                    # where it is, and which calls take one from an object.
                    dispatch=dispatch(raw, path),
                    dispatch_registrations=dispatch_registrations(matches, path),
                    dispatch_sends=dispatch_sends(matches, path),
                    dispatch_receives=dispatch_receives(matches, path),
                    dispatch_views=dispatch_views(matches, path),
                    handler_sends=handler_sends(matches, path),
                    dispatch_implementations=dispatch_implementations(matches, path),
                )
            )
            # The merged `matches` too: a client model's `client_base` rungs reach the engine
            # through it, read as positions.
            check_argument_references(
                catalogs[-1].matches, raw.get("style"), path, "dispatch" in raw
            )
        check_mechanisms(catalogs)
        # The annotations that make the container fill a slot from configuration (Spring's
        # `@Value`), as every catalog already names them in `field_sources`: one sorted tuple
        # on every catalog, read by the value walk's recipe table (spec 2026-11-05
        # di-recipe-hop, review m1), which no catalog owns.
        configured_by = tuple(
            sorted(
                {
                    str(sources["value_annotation"])
                    for catalog in catalogs
                    if isinstance(sources := catalog.matches.get("field_sources"), dict)
                    and isinstance(sources.get("value_annotation"), str)
                }
            )
        )
        return [replace(catalog, value_annotations=configured_by) for catalog in catalogs]


# The `returns_arguments` form a `key_reads` entry is read as (`terms.KEY_READ`).
KEY_READ = "key_read"


# `request_body`'s keys that name the CALLS a framework marks a parameter with, and how it
# embeds a body (plan 2026-11-08 N4, Task 7): read only by the `fluent` engine, which matches
# a handler's parameters against its markers; an `annotation_driven` catalog reads annotations.
_BODY_CALL_KEYS = ("marker_calls", "bound_by_calls", "embed_arg", "name_arg", "embed_markers")


def _check_request_body(raw: dict[str, Any], path: Path) -> None:
    """`request_body`'s call keys only on a `fluent` catalog, and `bound_by_calls` never beside
    `fallback: sole_unannotated` (which reads no binding): either would be read as nothing."""
    body = (raw.get("matches") or {}).get("request_body")
    if not isinstance(body, dict):
        return
    misplaced = [key for key in _BODY_CALL_KEYS if key in body]
    if misplaced and raw.get("style") != "fluent":
        raise CatalogError(
            f"loading catalog {path}: `request_body` keys {misplaced} name the calls a `fluent` "
            f"catalog's handlers carry; a `{raw.get('style')}` catalog reads annotations"
        )
    if "bound_by_calls" in body and body.get("fallback") == "sole_unannotated":
        raise CatalogError(
            f"loading catalog {path}: `request_body.bound_by_calls` belongs to `fallback: "
            f"sole_unbound`, not `sole_unannotated`"
        )
