"""Reads Sextant's own catalog files from a directory (D02 §1, §6).

Structural validation lives here, at the edge, because the values reach the
derivation as bound parameters. What this cannot check is whether an engine
implements the declared `style`: that is knowledge of `application/resolve`,
which this layer must not import, so the style is checked where the engines
are — carrying `Catalog.source` so the error still names the file."""

import functools
import pickle
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.domain.closed_sets import Direction, Protocol
from sextant.domain.symbols import descriptor_slots, type_descriptor
from sextant.ingress.catalogs.argument_checks import _check_argument_references, _check_request_body
from sextant.ingress.catalogs.bean_model_check import _check_bean_model
from sextant.ingress.catalogs.catalog_fields import (
    _closed_or_absent,
    _declaration_only,
    _required,
    _root_kind,
)
from sextant.ingress.catalogs.effect_entries import (
    _environment_read,
    _hand_off_effect,
    _returns_argument,
    _terminals,
)
from sextant.ingress.catalogs.entry_identities import (
    _check_made_by,
    _declared_method,
    _hoisted,
    _identities,
    _matching_keys,
)
from sextant.ingress.catalogs.model_attachment import (
    _bean_model_of,
    _shape_model_of,
    _with_client_model,
    _with_step_model,
)
from sextant.ingress.catalogs.shape_model_check import _check_shape_model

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
        need it — `api._catalog_hash`, so an edit here changes the analysis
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
            models[str(_required(raw, "id", path))] = raw
            if subdirectory == "bean-models":
                _check_bean_model(raw, path)
            if subdirectory == "shape-models":
                _check_shape_model(raw, path)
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

        Read whole and interpreted by `resolve/path_prefix.py`, as `value_model` and
        `type_model` above are read by their own consumers. Validated HERE, loudly, because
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
            dispatchers = _server_words(raw, "dispatchers", path)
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
                        "stack": _server_word(entry["stack"], stack_names, "stack", path),
                        # ORDERED: the keys compose left to right, each for the
                        # dispatchers it applies to (ruling 3).
                        "keys": [_server_key(key, dispatchers, path) for key in keys],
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
                        named: _declared_method(installed[named], f"{path}: `{named}`")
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
                effects.append(_hand_off_effect(entry, path))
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
                read = _returns_argument(entry, path)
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
                read = _environment_read(entry, path)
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
        beside it. It excludes nothing: `_matching_keys` includes `arity` and `descriptor`,
        so a discriminated entry and a bare one COEXIST, and a site the discriminated one
        turns away still matches the bare one. The estate HAD one such disagreement — an
        overload discriminator two consuming catalogs declared and three did not, where the
        bare entry also matched overloads whose argument 0 is something else entirely — and
        what closed it was editing those three catalogs so the bare spelling no longer
        exists, not the order of this list. `value-models/jdk.yml` records the measurement
        that settled it.

        Deduplicated by what an entry MATCHES on (`_matching_keys`, so a declared entry and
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
            model_id = str(_required(raw, "id", path))
            for entry in _identities(raw, path):
                seen_in = declared_in.get(_matching_keys(entry))
                if seen_in is not None:
                    raise CatalogError(
                        f"loading value model {path}: `{model_id}` declares the identity "
                        f"{_matching_keys(entry)} that `{seen_in[0]}` ({seen_in[1].name}) "
                        f"already declares — one producer is declared once, and two entries "
                        f"citing two probes would leave whichever file sorts first (D02 §1f)"
                    )
                declared_in[_matching_keys(entry)] = (model_id, path)
                model.append(entry)
        for path in sorted(self._directory.glob("*.yml")):
            raw = _load(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                _hoisted(raw, path, model)
        deduplicated: list[dict[str, Any]] = []
        seen: set[tuple[tuple[str, Any], ...]] = set()
        for entry in model:
            if (identity := _matching_keys(entry)) not in seen:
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
            declaration_only = _declaration_only(raw, path)
            matches = raw.get("matches", {})
            shape = _shape_model_of(raw, shape_models, path)
            _check_made_by(raw, path)
            _check_argument_references(raw, raw.get("style"), path)
            _check_request_body(raw, path)
            catalogs.append(
                Catalog(
                    id=_required(raw, "id", path),
                    style="" if declaration_only else _required(raw, "style", path),
                    protocol=_closed_or_absent(raw, "protocol", Protocol, path),
                    direction=_closed_or_absent(raw, "direction", Direction, path),
                    # Ruling 3 — optional, and a closed word where it is written.
                    dispatcher=_dispatcher(raw, dispatchers, path),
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
                    else _with_client_model(
                        _with_step_model(_required(raw, "matches", path), raw, step_models, path),
                        raw,
                        client_models,
                        path,
                    ),
                    source=path,
                    detect_coordinates=_coordinates(raw, path),
                    detect_satisfied_by=_detect_satisfied_by(raw, path),
                    detect_superseded_by=_detect_superseded_by(raw, path),
                    slice_outside=_slice_outside(raw, path),
                    detect_required=_detect_required(raw, path),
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
                    terminals=_terminals(raw, path),
                    # D02 §2i — optional, one per framework family.
                    config_model=raw.get("config_model", {}),
                    # 2G design §7 — optional format vocabulary, carried
                    # through unread here for the same reason `matches` is:
                    # the values are checked against D00's format set where
                    # the ladder reads them (`resolve/format.py`), which is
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
                    # (`resolve/protocol_hint.py`), which is also where the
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
                    bean_model=_bean_model_of(raw, bean_models, path),
                    # D02 §1c — every bean model, the same mapping on every catalog.
                    bean_models=bean_models,
                    # D02 §1f — the source's own identity table, built above.
                    value_model=identities,
                    not_hand_offs=not_hand_offs,
                    hand_off_effects=hand_off_effects,
                    returns_arguments=returns_arguments,
                    root_kind=_root_kind(raw, path),
                    # The source's own type-conformance table, built above.
                    type_model=conformance,
                    # The server's own prefix keys, built above.
                    server_model=servers,
                    # Spec 2026-11-05 §1-§2: how this catalog's dispatch works, what each
                    # declared registration call means, which calls hand a value over and
                    # where it is, and which calls take one from an object.
                    dispatch=_dispatch(raw, path),
                    dispatch_registrations=_dispatch_registrations(matches, path),
                    dispatch_sends=_dispatch_sends(matches, path),
                    dispatch_receives=_dispatch_receives(matches, path),
                    dispatch_views=_dispatch_views(matches, path),
                    dispatch_implementations=_dispatch_implementations(matches, path),
                )
            )
            # The merged `matches` too: a client model's `client_base` rungs reach the engine
            # through it, read as positions.
            _check_argument_references(
                catalogs[-1].matches, raw.get("style"), path, "dispatch" in raw
            )
        _check_mechanisms(catalogs)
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


def _detect_required(raw: dict[str, object], path: Path) -> bool:
    """`detect.required` — whether the coordinates are a conjunct (F2 §3.6).

    Refused unless the catalog also declares coordinates: a catalog requiring a
    dependency it does not name would gate on nothing and derive nothing, which
    is the silent-disable shape rather than a strict one.
    """
    detect = raw.get("detect") or {}
    if not isinstance(detect, dict):
        return False
    required = detect.get("required", False)
    if not isinstance(required, bool):
        raise CatalogError(f"loading catalog {path}: `detect.required` must be true or false")
    if required and not detect.get("coordinates"):
        raise CatalogError(
            f"loading catalog {path}: `detect.required: true` with no `detect.coordinates` "
            f"gates on nothing and would derive nothing at all"
        )
    return required


def _detect_satisfied_by(raw: dict[str, object], path: Path) -> tuple[str, ...]:
    """`detect.satisfied_by` — the annotations that answer the dependency
    question on their own (F2 §3.6, `Catalog.detect_satisfied_by`).

    Refused unless the catalog also declares `required`: on an ungated catalog
    the key would describe a bypass of a gate that is not there, which reads to
    the next author as a rule and is not one.

    Shape-checked here for `_coordinates`' reason — a fully-qualified name
    written wrong matches nothing while looking exactly like an annotation
    nobody wrote.
    """
    detect = raw.get("detect") or {}
    if not isinstance(detect, dict):
        return ()
    declared = detect.get("satisfied_by")
    if declared is None:
        return ()
    if not isinstance(declared, list) or not all(isinstance(v, str) and v for v in declared):
        raise CatalogError(
            f"loading catalog {path}: `detect.satisfied_by` must be a list of "
            f"fully-qualified annotation names"
        )
    if not detect.get("required"):
        raise CatalogError(
            f"loading catalog {path}: `detect.satisfied_by` without `detect.required: true` "
            f"names a bypass of a gate this catalog does not have"
        )
    for name in declared:
        if "." not in name:
            raise CatalogError(
                f"loading catalog {path}: `detect.satisfied_by` entry {name!r} is not a "
                f"fully-qualified annotation name"
            )
    return tuple(declared)


_SLICE_KINDS = ("method_names", "annotation_names", "type_names")


def _slice_outside(raw: dict[str, object], path: Path) -> tuple[dict[str, object], ...]:
    """D02's `slice.outside` (F2 §3.8), shape-checked here like every other value.

    Every entry names an `owner`, a `why`, and exactly ONE of `method_names`,
    `annotation_names` or `type_names`.

    **`method_names`, not `methods`, and the name is load-bearing.**
    `tests/architecture/test_catalog_descriptor_coverage.py` walks every catalog for
    any `methods:` key ANYWHERE and requires each row under one to declare a
    `descriptor:` — deliberately unfiltered, because "the one thing this rule must
    not do is stop seeing a row". A slice's list is bare names and not match rows, so
    reusing the key made all 109 of them read as undeclared match rows and broke that
    audit. Renaming here rather than teaching that walker an exception keeps it
    unfiltered, which is the property it exists for. The
    `why` is refused when absent rather than defaulted, because an entry without
    one records that a method is unread and not why — and "we do not model this"
    and "this is not a boundary" are different claims that a reader has to be able
    to tell apart.
    """
    declared = raw.get("slice")
    if declared is None:
        return ()
    if not isinstance(declared, dict):
        raise CatalogError(f"loading catalog {path}: `slice` must be a mapping")
    outside = declared.get("outside")
    if not isinstance(outside, list) or not outside:
        raise CatalogError(
            f"loading catalog {path}: `slice.outside` must be a non-empty list — a slice "
            f"that names nothing outside it is not a slice"
        )
    for entry in outside:
        if not isinstance(entry, dict):
            raise CatalogError(f"loading catalog {path}: each `slice.outside` entry is a mapping")
        missing = [key for key in ("owner", "why") if not entry.get(key)]
        if missing:
            raise CatalogError(
                f"loading catalog {path}: `slice.outside` entry for "
                f"{entry.get('owner', '(no owner)')!r} declares no {', '.join(missing)}"
            )
        kinds = [key for key in _SLICE_KINDS if entry.get(key)]
        if len(kinds) != 1:
            raise CatalogError(
                f"loading catalog {path}: `slice.outside` entry for {entry['owner']!r} must "
                f"declare exactly one of {', '.join(_SLICE_KINDS)} — it declares "
                f"{len(kinds)}. A method, an annotation and a type are checked against "
                f"different enumerations, so an entry naming none is unverifiable and one "
                f"naming two is ambiguous"
            )
        names = entry[kinds[0]]
        if not isinstance(names, list) or not all(isinstance(m, str) and m for m in names):
            raise CatalogError(
                f"loading catalog {path}: `slice.outside` `{kinds[0]}` must be a list of names"
            )
    return tuple(outside)


# A Python module's coordinate (D00 §5's `dependency_coordinates`): the distribution name as
# PEP 503 normalizes it, which is how the Python detector records it
# (`detect/python_build_files.py`'s `normalize_name`) — lower case, each run of `-`, `_` and
# `.` one `-`. Any other spelling matches nothing the detector writes.
_DISTRIBUTION_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def _coordinates(raw: dict[str, Any], path: Path) -> tuple[str, ...]:
    """D02 §1's `detect.coordinates`, checked here for the reason every other
    value in this file is: it reaches a comparison against the coordinates a
    module's build declared, and a coordinate written in the wrong shape
    matches nothing while looking exactly like a framework that is absent.

    Optional, and an absent block is an empty tuple — every catalog that
    declares `detect: {coordinates: []}` says the same thing explicitly: the
    evidence for this framework is not a dependency. The value is read by the
    two styles in `resolve/dependencies.py`'s `DEPENDENCY_GATED` and by any
    catalog setting `detect.required`, so a catalog declaring coordinates that
    neither applies to is not an error; it was the state of every one of the 41
    catalogs shipping when this was written, and it is the state of 48 of
    today's 57. **This function is a SHAPE check, not the gate**: it refuses a
    coordinate written in the wrong form for all 57 and compares none of them,
    so citing it as the consumer of `detect.coordinates` would satisfy
    GUIDELINES §5.3 falsely. The consumer is `dependencies.py`'s
    `unmet_dependency`.
    """
    detect = raw.get("detect", {})
    if not isinstance(detect, dict):
        raise CatalogError(
            f"loading catalog {path}: `detect` must be a mapping with `coordinates` "
            f"— got {detect!r} (D02 §1)"
        )
    declared = detect.get("coordinates", [])
    # A distribution name is a Python build's coordinate only where the catalog's rule was read
    # out of that distribution (`measured[].artifact`): a JVM catalog's group-less
    # `spring-boot-starter-web` is shaped like one and is still the missing-group typo.
    measured = raw.get("measured")
    distributions = {
        str(row.get("artifact"))
        for row in (measured if isinstance(measured, list) else [])
        if isinstance(row, dict)
    }
    valid = isinstance(declared, list) and all(
        isinstance(entry, str)
        and (
            entry.count(":") == 1
            or (_DISTRIBUTION_NAME.fullmatch(entry) is not None and entry in distributions)
        )
        for entry in declared
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {path}: `detect.coordinates` must be a list of "
            f"`groupId:artifactId` coordinates, or PEP 503 distribution names the catalog's "
            f"`measured` rows read its rule from — got {declared!r} (D02 §1)"
        )
    return tuple(declared)


def _detect_superseded_by(raw: dict[str, Any], path: Path) -> tuple[str, ...]:
    """`detect.superseded_by` — `detect.coordinates`' negative twin
    (`Catalog.detect_superseded_by`, B/C Task 10 fix round 1): the coordinates
    whose presence in the module's build means another catalog is the real
    implementation of this catalog's rule.

    Refused unless the catalog also declares `detect.coordinates` — a catalog
    that YIELDS to something must say what it is FOR, the same reason
    `detect.satisfied_by` is refused without `detect.required`. Shape-checked
    the same way `_coordinates` is: a `groupId:artifactId` written wrong
    matches nothing while looking exactly like a real coordinate.
    """
    detect = raw.get("detect") or {}
    if not isinstance(detect, dict):
        return ()
    declared = detect.get("superseded_by")
    if declared is None:
        return ()
    valid = isinstance(declared, list) and all(
        isinstance(entry, str) and entry.count(":") == 1 for entry in declared
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {path}: `detect.superseded_by` must be a list of "
            f"`groupId:artifactId` coordinates — got {declared!r}"
        )
    if not detect.get("coordinates"):
        raise CatalogError(
            f"loading catalog {path}: `detect.superseded_by` without `detect.coordinates` "
            f"names what this catalog yields to without saying what it is FOR"
        )
    return tuple(declared)


def _server_key(key: Any, dispatchers: set[str], path: Path) -> dict[str, Any]:
    """One `keys` item of a server-model entry: `{key, applies_to: [dispatcher…]}` (ruling 3).

    `applies_to` is what a key means at all. CP-57 measured `spring.mvc.servlet.path`
    reaching the DispatcherServlet's rows and not a `@WebServlet`'s, so a key carrying no
    list, or a word its file does not declare under `dispatchers`, would be read as reaching
    nothing — the silent shape a server model must never have, refused here as every other
    entry field is."""
    applies_to = key.get("applies_to") if isinstance(key, dict) else None
    if not isinstance(key, dict) or "key" not in key or not isinstance(applies_to, list):
        raise CatalogError(
            f"loading server model {path}: each `keys` item is `{{key, applies_to: "
            f"[dispatcher…]}}`, got {key!r}"
        )
    if not applies_to:
        raise CatalogError(
            f"loading server model {path}: `{key['key']}` applies to no dispatcher, got {key!r}"
        )
    return {
        "key": str(key["key"]),
        "applies_to": [_server_word(one, dispatchers, "applies_to", path) for one in applies_to],
    }


def _server_words(raw: dict[str, Any], name: str, path: Path) -> set[str]:
    """A server model's own closed vocabulary: a non-empty list of words."""
    words = raw.get(name)
    if not isinstance(words, list) or not words:
        raise CatalogError(
            f"loading server model {path}: `{name}` is a non-empty list, got {words!r}"
        )
    return {str(word) for word in words}


def _server_word(value: Any, allowed: set[str], name: str, path: Path) -> str:
    """One word of a server model's closed vocabulary, or a `CatalogError` naming it."""
    if value not in allowed:
        raise CatalogError(
            f"loading server model {path}: `{name}: {value}` is not one of "
            f"{', '.join(sorted(allowed))}"
        )
    return str(value)


def _dispatcher(raw: dict[str, Any], dispatchers: set[str], path: Path) -> str | None:
    """A catalog's `dispatcher` (ruling 3): absent is None, and a written word must be one
    the source's server model applies a key to.

    Closed in the server model rather than in `domain/closed_sets.py` because every word in
    it names a framework, and framework words are catalog data. A word outside it is a typo,
    not an absence: read as absent, `dispatcher: sping` would quietly take every configured
    prefix off the catalog's rows, which is exactly what naming no dispatcher means."""
    if "dispatcher" not in raw:
        return None
    value = raw["dispatcher"]
    if value not in dispatchers:
        raise CatalogError(
            f"loading catalog {path}: `dispatcher: {value}` is not one of "
            f"{', '.join(sorted(dispatchers))} — the dispatchers the server model's keys "
            f"apply to"
        )
    return str(value)


# The `returns_arguments` form a `key_reads` entry is read as (`terms.KEY_READ`).
KEY_READ = "key_read"


_HANDLER_POSITIONS = ("class_arg", "value_arg", "predicate_arg", "handler_arg")


def _declared_calls(matches: Any, key: str, path: Path) -> tuple[str, list[dict[str, Any]]]:
    """A dispatch block's entries, each checked to name its call by `owner`, `method` and a
    method `descriptor` (D02 §2): the `where` its errors start with, and the entries. Empty
    for a catalog declaring none."""
    declared = matches.get(key) if isinstance(matches, dict) else None
    where = f"loading catalog {path}: `{key}`"
    if declared is None:
        return where, []
    if not isinstance(declared, list):
        raise CatalogError(f"{where} must be a list, got {declared!r}")
    for entry in declared:
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(name), str) and entry.get(name)
            for name in ("owner", "method", "descriptor")
        ):
            raise CatalogError(
                f"{where}: each entry names its call by `owner`, `method` and `descriptor`, "
                f"got {entry!r}"
            )
        descriptor = str(entry["descriptor"])
        if not descriptor.startswith("(") or ")" not in descriptor:
            raise CatalogError(
                f"{where}: `{entry['method']}` declares `descriptor: {descriptor!r}`, which "
                f"is not a method descriptor"
            )
    return where, declared


def _dispatch_registrations(matches: Any, path: Path) -> tuple[dict[str, Any], ...]:
    """`matches.dispatch_registrations` (spec 2026-11-05 §2), checked and converted: each
    entry `{owner, method, descriptor, class_arg | value_arg, handler_arg, predicate_arg?,
    returns_value?}`, the owner as a type symbol (the facts' spelling) and every position an
    argument index the descriptor has. A registration names its key by class or by an equal
    value, never both, and one with neither is a predicate-only registration, so it needs
    `predicate_arg`. Every key is checked, because a position that reads the wrong argument
    is a wrong row rather than a missing one. Empty for a catalog declaring none."""
    where, declared = _declared_calls(matches, "dispatch_registrations", path)
    entries: list[dict[str, Any]] = []
    for entry in declared:
        unknown = sorted(
            set(entry) - {"owner", "method", "descriptor", "returns_value", *_HANDLER_POSITIONS}
        )
        if unknown:
            raise CatalogError(f"{where}: `{entry['method']}` declares unknown keys {unknown}")
        descriptor = str(entry["descriptor"])
        arity = len(descriptor_slots(descriptor)[0])
        positions: dict[str, int | None] = {}
        for key in _HANDLER_POSITIONS:
            value = entry.get(key)
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < arity
            ):
                raise CatalogError(
                    f"{where}: `{entry['method']}` declares `{key}: {value!r}`, which is not "
                    f"an argument of `{descriptor}`"
                )
            positions[key] = value
        if positions["handler_arg"] is None:
            raise CatalogError(f"{where}: `{entry['method']}` names no `handler_arg`")
        if positions["class_arg"] is not None and positions["value_arg"] is not None:
            raise CatalogError(
                f"{where}: `{entry['method']}` declares both `class_arg` and `value_arg`; a "
                f"registration matches a value by its class or by equality, never both"
            )
        if (
            positions["class_arg"] is None
            and positions["value_arg"] is None
            and positions["predicate_arg"] is None
        ):
            raise CatalogError(
                f"{where}: `{entry['method']}` names no `class_arg`, `value_arg` or "
                f"`predicate_arg`; a registration with none of them is not one this word states"
            )
        used = [value for value in positions.values() if value is not None]
        if len(used) != len(set(used)):
            raise CatalogError(
                f"{where}: `{entry['method']}` reads one argument for two meanings: {positions}"
            )
        returns_value = entry.get("returns_value", False)
        if not isinstance(returns_value, bool):
            raise CatalogError(
                f"{where}: `{entry['method']}` declares `returns_value: {returns_value!r}`, "
                f"which is not true or false"
            )
        entries.append(
            {
                "owner": type_descriptor(str(entry["owner"])),
                "method": str(entry["method"]),
                "descriptor": descriptor,
                **positions,
                "returns_value": returns_value,
            }
        )
    return tuple(entries)


def _dispatch_sends(matches: Any, path: Path) -> tuple[dict[str, Any], ...]:
    """`matches.dispatch_sends` (spec 2026-11-05 §2), checked and converted: each entry
    `{owner, method, descriptor, value_arg}`, the owner as a type symbol (the facts'
    spelling) and `value_arg` the index of the argument holding the value handed over, one
    the descriptor has. Every key is checked, because a position that reads the wrong
    argument is a wrong hop rather than a missing one. Empty for a catalog declaring none."""
    where, declared = _declared_calls(matches, "dispatch_sends", path)
    entries: list[dict[str, Any]] = []
    for entry in declared:
        unknown = sorted(set(entry) - {"owner", "method", "descriptor", "value_arg"})
        if unknown:
            raise CatalogError(f"{where}: `{entry['method']}` declares unknown keys {unknown}")
        descriptor = str(entry["descriptor"])
        value_arg = entry.get("value_arg")
        if (
            not isinstance(value_arg, int)
            or isinstance(value_arg, bool)
            or not 0 <= value_arg < len(descriptor_slots(descriptor)[0])
        ):
            raise CatalogError(
                f"{where}: `{entry['method']}` declares `value_arg: {value_arg!r}`, which "
                f"is not an argument of `{descriptor}`"
            )
        entries.append(
            {
                "owner": type_descriptor(str(entry["owner"])),
                "method": str(entry["method"]),
                "descriptor": descriptor,
                "value_arg": value_arg,
            }
        )
    return tuple(entries)


# A receive site's two words (spec 2026-11-05 §2): the object it takes a value from — the
# one it is called on (`receiver`) or an argument (`argN`, a static helper handed the
# channel) — and where the code handling that value is.
_RECEIVER = "receiver"
_RECEIVE_HANDLERS = ("enclosing", "lambda_arg")
# The handler word naming a function argument, and the three words saying which argument it
# is and which of its methods the library calls with the value (`handler_method` by name and
# `handler_descriptor`, the interface's own, erased).
_LAMBDA_ARG = "lambda_arg"
_LAMBDA_ARG_WORDS = ("handler_arg", "handler_method", "handler_descriptor")


def _dispatch_receives(matches: Any, path: Path) -> tuple[dict[str, Any], ...]:
    """`matches.dispatch_receives` (spec 2026-11-05 §2), checked and converted: each entry
    `{owner, method, descriptor, object, handler}`, the owner as a type symbol. `object` says
    which object the call takes its value from (`receiver`, the one it is called on, or
    `argN`, an argument the descriptor has: a static helper handed the channel); `handler`
    where the code handling it is (`enclosing`, the method making the call, or `lambda_arg`,
    the function it is given). A `lambda_arg` receive names that function's argument
    (`handler_arg`, a reference-typed argument of the descriptor) and the method the library
    calls on it (`handler_method`, `handler_descriptor`); an `enclosing` one names none of
    them. Every key is checked, because a position that reads the wrong argument keys the
    receive by the wrong object, or names the wrong handler. Empty for a catalog declaring
    none."""
    where, declared = _declared_calls(matches, "dispatch_receives", path)
    entries: list[dict[str, Any]] = []
    for entry in declared:
        unknown = sorted(
            set(entry) - {"owner", "method", "descriptor", "object", "handler", *_LAMBDA_ARG_WORDS}
        )
        if unknown:
            raise CatalogError(f"{where}: `{entry['method']}` declares unknown keys {unknown}")
        _check_object(entry, where)
        if entry.get("handler") not in _RECEIVE_HANDLERS:
            raise CatalogError(
                f"{where}: `{entry['method']}` declares `handler: {entry.get('handler')}`; "
                f"`handler` is one of {list(_RECEIVE_HANDLERS)}"
            )
        _check_lambda_arg(entry, where)
        entries.append(
            {
                "owner": type_descriptor(str(entry["owner"])),
                "method": str(entry["method"]),
                "descriptor": str(entry["descriptor"]),
                "object": str(entry["object"]),
                "handler": str(entry["handler"]),
                **{word: entry[word] for word in _LAMBDA_ARG_WORDS if word in entry},
            }
        )
    return tuple(entries)


def _dispatch_views(matches: Any, path: Path) -> tuple[dict[str, Any], ...]:
    """`matches.dispatch_views` (spec 2026-11-05 §3), checked and converted: each entry
    `{owner, method, descriptor, object}`, a call that hands back a VIEW of the object at
    `object` (`receiver`, or `argN`, an argument of the descriptor): another reference to the
    same object, so the object walk passes through it to that object rather than ending at it.
    The owner as a type symbol. Empty for a catalog declaring none."""
    where, declared = _declared_calls(matches, "dispatch_views", path)
    entries: list[dict[str, Any]] = []
    for entry in declared:
        unknown = sorted(set(entry) - {"owner", "method", "descriptor", "object"})
        if unknown:
            raise CatalogError(f"{where}: `{entry['method']}` declares unknown keys {unknown}")
        _check_object(entry, where)
        entries.append(
            {
                "owner": type_descriptor(str(entry["owner"])),
                "method": str(entry["method"]),
                "descriptor": str(entry["descriptor"]),
                "object": str(entry["object"]),
            }
        )
    return tuple(entries)


def _check_object(entry: dict[str, Any], where: str) -> None:
    """Refuses an `object` that is neither `receiver` nor an argument of the descriptor."""
    taken_from = entry.get("object")
    arity = len(descriptor_slots(str(entry["descriptor"]))[0])
    if taken_from != _RECEIVER and not (
        isinstance(taken_from, str)
        and re.fullmatch(r"arg\d+", taken_from)
        and int(taken_from[3:]) < arity
    ):
        raise CatalogError(
            f"{where}: `{entry['method']}` declares `object: {taken_from}`; `object` is "
            f"`{_RECEIVER}` or `argN`, an argument of `{entry['descriptor']}`"
        )


def _check_lambda_arg(entry: dict[str, Any], where: str) -> None:
    """Refuses a receive whose function-argument words disagree with its `handler`: a
    `lambda_arg` receive names all three (`handler_arg` an argument of the descriptor holding
    a reference, the method called on it by name and descriptor), an `enclosing` one none.
    Without all three the handler would be a guess at which method of which argument runs."""
    named = [word for word in _LAMBDA_ARG_WORDS if entry.get(word) is not None]
    if entry["handler"] != _LAMBDA_ARG:
        if named:
            raise CatalogError(
                f"{where}: `{entry['method']}` declares {named} beside `handler: "
                f"{entry['handler']}`; only a `{_LAMBDA_ARG}` receive names its function"
            )
        return
    if len(named) != len(_LAMBDA_ARG_WORDS):
        raise CatalogError(
            f"{where}: `{entry['method']}` declares `handler: {_LAMBDA_ARG}` and names "
            f"{named}; it names all of {list(_LAMBDA_ARG_WORDS)}"
        )
    slots = descriptor_slots(str(entry["descriptor"]))[0]
    position = entry["handler_arg"]
    if (
        not isinstance(position, int)
        or isinstance(position, bool)
        or not 0 <= position < len(slots)
        or not slots[position].startswith("L")
    ):
        raise CatalogError(
            f"{where}: `{entry['method']}` declares `handler_arg: {position}`; it is the "
            f"index of an object argument of `{entry['descriptor']}`"
        )
    called = str(entry["handler_descriptor"])
    if not isinstance(entry["handler_method"], str) or not (
        called.startswith("(") and ")" in called
    ):
        raise CatalogError(
            f"{where}: `{entry['method']}` names its handler as `{entry['handler_method']}` "
            f"`{called}`; a method name and a method descriptor"
        )


def _dispatch_implementations(matches: Any, path: Path) -> tuple[dict[str, Any], ...]:
    """`matches.dispatch_implementations` (spec 2026-11-05 §4 item 5), checked and converted:
    each entry `{owner, method, descriptor, value_arg}`, the owner (the interface) as a type
    symbol and `value_arg` the index of the parameter whose type keys the registration, one
    the descriptor has. Every key is checked, because a position that reads the wrong
    parameter keys a listener by the wrong class. Empty for a catalog declaring none."""
    where, declared = _declared_calls(matches, "dispatch_implementations", path)
    entries: list[dict[str, Any]] = []
    for entry in declared:
        unknown = sorted(set(entry) - {"owner", "method", "descriptor", "value_arg"})
        if unknown:
            raise CatalogError(f"{where}: `{entry['method']}` declares unknown keys {unknown}")
        descriptor = str(entry["descriptor"])
        value_arg = entry.get("value_arg")
        if (
            not isinstance(value_arg, int)
            or isinstance(value_arg, bool)
            or not 0 <= value_arg < len(descriptor_slots(descriptor)[0])
        ):
            raise CatalogError(
                f"{where}: `{entry['method']}` declares `value_arg: {value_arg!r}`, which "
                f"is not a parameter of `{descriptor}`"
            )
        entries.append(
            {
                "owner": type_descriptor(str(entry["owner"])),
                "method": str(entry["method"]),
                "descriptor": descriptor,
                "value_arg": value_arg,
            }
        )
    return tuple(entries)


# The `dispatch` setting's two closed words (spec 2026-11-05 §1): what picks the receiver,
# and how many receive.
_DISPATCH_KEYS = ("type", "object")
_DISPATCH_MATCHES = ("first", "all", "one")
_DISPATCH_BLOCKS = (
    "dispatch_registrations",
    "dispatch_sends",
    "dispatch_receives",
    "dispatch_views",
    "dispatch_implementations",
)
# The blocks registering a handler by the value's class (or an equal value), never by an
# object; and the `dispatch.key` naming a channel object.
_CLASS_KEYED_BLOCKS = ("dispatch_registrations", "dispatch_implementations")
_OBJECT_KEY = "object"


def _dispatch(raw: dict[str, Any], path: Path) -> dict[str, str] | None:
    """The catalog's `dispatch: {key, match, mechanism}` setting (spec 2026-11-05 §1-§2),
    checked: `key` and `match` from their closed sets, `mechanism` a name. Required, all
    three, where the catalog declares any dispatch block, since every one of them is read by
    it. A catalog whose inbound rows are KEYS carrying a class (a `channel_via` entry naming
    `class_arg`, the actor keys) declares `dispatch: {mechanism}` alone: its rows are endpoint
    rows, and the mechanism says whose registrations serve them. None for a catalog declaring
    neither.

    `mechanism` names which registrations a send, a delivering handler or an inbound key is
    asked of: those of catalogs naming the same mechanism, never another's — so an actor
    `tell` never lands on an application-event listener, nor a published event on an actor
    case. Explicit rather than derived from anything else, because nothing else draws the
    line: two frameworks share `in_process`, and a key's catalog is not the one registering
    its handlers."""
    declared = raw.get("dispatch")
    matches = raw.get("matches")
    blocks = [block for block in _DISPATCH_BLOCKS if isinstance(matches, dict) and block in matches]
    keyed = _names_a_key_class(matches)
    where = f"loading catalog {path}"
    if declared is None:
        if blocks:
            raise CatalogError(
                f"{where}: it declares a dispatch block and no `dispatch` ({blocks}); "
                f"`dispatch: {{key, match, mechanism}}` says how they are read (spec "
                f"2026-11-05 §2)"
            )
        if keyed:
            raise CatalogError(
                f"{where}: a `channel_via` entry names `class_arg`, so its inbound rows are "
                f"keys whose handlers are registrations, and it declares no `dispatch: "
                f"{{mechanism}}` saying whose (spec 2026-11-05 §2)"
            )
        return None
    if not isinstance(declared, dict):
        raise CatalogError(f"{where}: `dispatch` must be a mapping, got {declared!r}")
    mechanism = declared.get("mechanism")
    if not isinstance(mechanism, str) or not mechanism:
        raise CatalogError(
            f"{where}: `dispatch` names no `mechanism`; a send, a registration or a key is "
            f"matched only within its mechanism (spec 2026-11-05 §2), got {declared!r}"
        )
    # Every hop a send or a delivering handler gives is written under the catalog's protocol:
    # refused here, by file, rather than by the pass that writes the hops.
    registrations = matches.get("dispatch_registrations") if isinstance(matches, dict) else None
    delivering = isinstance(registrations, list) and any(
        isinstance(entry, dict) and entry.get("returns_value") is True for entry in registrations
    )
    if ("dispatch_sends" in blocks or delivering) and not raw.get("protocol"):
        raise CatalogError(
            f"{where}: it declares dispatch sends or delivering handlers and no `protocol`, "
            f"which every hop it gives is written under (spec 2026-11-04 §3c)"
        )
    if set(declared) == {"mechanism"} and keyed and not blocks:
        return {"mechanism": mechanism}
    if set(declared) != {"key", "match", "mechanism"}:
        raise CatalogError(
            f"{where}: `dispatch` must be `{{key, match, mechanism}}` (or `{{mechanism}}` "
            f"alone on a catalog of key rows), got {declared!r} (spec 2026-11-05 §2)"
        )
    if declared["key"] not in _DISPATCH_KEYS:
        raise CatalogError(
            f"{where}: `dispatch` declares `key: {declared['key']}`; `key` is one of "
            f"{list(_DISPATCH_KEYS)}"
        )
    if declared["match"] not in _DISPATCH_MATCHES:
        raise CatalogError(
            f"{where}: `dispatch` declares `match: {declared['match']}`; `match` is one of "
            f"{list(_DISPATCH_MATCHES)}"
        )
    # A receive site is keyed by its object and a registration by a class: read under the
    # other key, each would match nothing, every hop a silent stop.
    by_class = [block for block in blocks if block in _CLASS_KEYED_BLOCKS] + (
        ["an annotation mapping"] if raw.get("style") == "annotation_driven" else []
    )
    if declared["key"] == _OBJECT_KEY and by_class:
        raise CatalogError(
            f"{where}: `dispatch` declares `key: object` beside {by_class}, which register "
            f"handlers by the value's class; an object key's handlers are `dispatch_receives` "
            f"(spec 2026-11-05 §2)"
        )
    for block in ("dispatch_receives", "dispatch_views"):
        if declared["key"] != _OBJECT_KEY and block in blocks:
            raise CatalogError(
                f"{where}: `dispatch` declares `key: {declared['key']}` beside `{block}`, "
                f"which is read by the object a call acts on; it needs `key: object` "
                f"(spec 2026-11-05 §2)"
            )
    return {"key": str(declared["key"]), "match": str(declared["match"]), "mechanism": mechanism}


def _names_a_key_class(node: object) -> bool:
    """Whether any `channel_via` entry under `node` names `class_arg`: the catalog's inbound
    rows are keys carrying a class, served by registrations (`dispatch_hops.record_key_handlers`)."""
    if isinstance(node, dict):
        via = node.get("channel_via")
        if isinstance(via, list) and any(
            isinstance(entry, dict) and "class_arg" in entry for entry in via
        ):
            return True
        return any(_names_a_key_class(value) for value in node.values())
    if isinstance(node, list):
        return any(_names_a_key_class(value) for value in node)
    return False


def _registers(catalog: Catalog) -> bool:
    """Whether `catalog` writes registrations for its mechanism: a registration, an
    implementation or a receive block, or an annotation mapping read as registrations (an
    `annotation_driven` catalog whose `dispatch` names a `key`)."""
    return bool(
        catalog.dispatch_registrations
        or catalog.dispatch_implementations
        or catalog.dispatch_receives
        or (
            catalog.style == "annotation_driven"
            and catalog.dispatch is not None
            and "key" in catalog.dispatch
        )
    )


def _check_mechanisms(catalogs: list[Catalog]) -> None:
    """Refuses a send or key catalog whose `dispatch.mechanism` no registering catalog names:
    its values would be asked of no registration and every hop and key would be a silent stop,
    the shape a misspelt mechanism takes."""
    registering = {
        catalog.dispatch["mechanism"]
        for catalog in catalogs
        if catalog.dispatch is not None and _registers(catalog)
    }
    for catalog in catalogs:
        if catalog.dispatch is None or catalog.dispatch["mechanism"] in registering:
            continue
        raise CatalogError(
            f"loading catalog {catalog.source}: `dispatch.mechanism: "
            f"{catalog.dispatch['mechanism']}` is named by no catalog registering handlers "
            f"(registrations, implementations, receives or an annotation mapping); its sends "
            f"or keys would reach nothing. Registering mechanisms: {sorted(registering)}"
        )
