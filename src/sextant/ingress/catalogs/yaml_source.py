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
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.domain.closed_sets import Direction, Protocol, TargetKind, TerminalKind
from sextant.domain.symbols import descriptor_slots, parameter_types, type_descriptor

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


# Spec 2026-09-22 §2a step 1. The keys a catalog already spells a producer's identity
# with, each hoisted into the shared table. `channel_via` and `url_via` name the producing
# call outright; the two WRAPPER keys name a TYPE and an argument of its constructor, so
# the method is `<init>` — the same three fields, one spelling along. Named here rather
# than inline because Task 10 deletes these keys and refuses them, and the deletion has to
# be able to find every one of them from the list that read them.
#
# **`record_wrappers` is the fourth, and the spec's §2a enumeration omitted it** (ruled
# 2026-09-23; the spec's own §0 row is amended). It is `{type, <name>_ctor_arg}`, the same
# shape as `call_wrappers`, and its three shipped occurrences are byte-identical entries
# for one producer — which is the duplication "declared once per producer" exists to end,
# so leaving it out would have skipped the hoist's clearest case. The undercount was
# already visible elsewhere in the spec: the migration table's "13 catalogs" for
# `single_call` only reaches 13 because it counts the three that declare this key.
_HOP_KEYS = ("channel_via", "url_via", "call_wrappers", "record_wrappers")

# The two of them whose entry names a type rather than a call.
_WRAPPER_KEYS = ("call_wrappers", "record_wrappers")

# A wrapper entry's position: `payload_ctor_arg: 0`, `channel_ctor_arg: 0` — the suffix is
# what distinguishes a constructor slot from an index into a type reference's own type
# arguments, which is what a bare `payload_arg` beside a `type` is everywhere else in the
# catalogs (`resolve/shadow.py` measures both populations and says which is which).
_CTOR_ARG = "_ctor_arg"


def _declared_method(declared: object, where: str) -> dict[str, Any]:
    """A `{type, method}` pair as a projected call site's own two columns: `{"owners": (…),
    "name": …}`.

    `type` may name one type, several, or none at all, and the three mean different things:

    * ONE — the ordinary case, and an exact match on the site's owner.
    * SEVERAL — one API reachable under two names. The servlet and reactive
      `RequestMappingHandlerMapping` are two unrelated classes carrying the same
      `setPathPrefixes`, and a reader that named one would silently skip the other stack
      (`catalog_symbols` takes scalar-or-list for the same reason, in the catalogs proper).
    * NONE — the owner is deliberately unconstrained, because the author's choice of static
      type is not what identifies the call. `Map#put` against `LinkedHashMap#put` is the
      case: javac emits whichever the variable was declared as, and what identifies a prefix
      entry is the MAP it writes into, not how the variable was spelled.

    The catalog writes types DOTTED, as every catalog does, and the conversion happens here:
    `type_descriptor` is the seam, and a `#` written into a catalog by hand is that seam
    skipped rather than applied
    (`tests/architecture/test_source_rules.py::test_catalogs_use_one_fqn_notation`).
    """
    if not isinstance(declared, dict) or not isinstance(declared.get("method"), str):
        raise CatalogError(
            f"loading server model {where} names a method as `{{type, method}}` with the type "
            f"dotted, got {declared!r}"
        )

    types = declared.get("type")
    named = [types] if isinstance(types, str) else types if isinstance(types, list) else []
    if types is not None and not (named and all(isinstance(one, str) for one in named)):
        raise CatalogError(
            f"loading server model {where} names `type` as one dotted type or a list of "
            f"them, got {types!r}"
        )
    return {
        "owners": tuple(type_descriptor(str(one)) for one in named),
        "name": str(declared["method"]),
    }


def _identities(raw: dict[str, Any], path: Path) -> list[dict[str, Any]]:
    """One `value-models/` file's `identified_by` entries, shape-checked here (D02 §1f).

    `owner` is OPTIONAL (spec §5a): Go's `nats.Connect(url)` and Python's
    `boto3.client("sqs")` are free functions, and `domain/symbols.owner_of` already
    documents that an ownerless symbol is an answer here, never an exception. Requiring one
    would bake OO into a model the fact grammar does not have.

    `by` is REQUIRED, and it is the rule §7b names: `value-models/` becomes a dumping
    ground otherwise — entries accumulate because adding one is easy, and nobody measures
    whether the framework really identifies that value that way. Refused at the edge, as a
    SHAPE, the way every other value in this file is; that the path names a committed probe
    which states what it measured against is checked where it can be — over the SHIPPED
    files, in `tests/architecture/test_value_model_probe_rows.py`, exactly as a `measured:`
    row's `by` is. A repository's own catalog set (D02 §6) cites its own probes, which are
    not in this tree, so this layer checks that one is cited and never where it lives.
    """
    declared = raw.get("identified_by")
    if declared is None:
        return []
    if not isinstance(declared, list) or not declared:
        raise CatalogError(
            f"loading value model {path}: `identified_by` must be a non-empty list — a "
            f"value model that identifies nothing is not a model (D02 §1f)"
        )
    entries: list[dict[str, Any]] = []
    for entry in declared:
        if not isinstance(entry, dict):
            raise CatalogError(
                f"loading value model {path}: each `identified_by` entry is a mapping"
            )
        # `arg` OR `from_receiver`, never neither and never both. The second form says the
        # result stands for whatever the RECEIVER stands for, which is what a chain like
        # `getInstances(name).get(0).getUri()` needs and what a model built only out of
        # positions cannot say (`OI-142`). Refusing BOTH is not pedantry: an entry carrying
        # each would be two different claims about one call, and nothing downstream could
        # say which the author meant.
        has_arg, from_receiver = "arg" in entry, entry.get("from_receiver")
        if has_arg and from_receiver is not None:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares BOTH "
                f"`arg` and `from_receiver` — one says which of this call's own positions "
                f"carries the value, the other says it carries whatever its receiver does, "
                f"and an entry claiming each is two claims about one call"
            )
        if from_receiver is not None and from_receiver is not True:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares "
                f"`from_receiver: {from_receiver!r}` — the only value is `true`, because the "
                f"key is a claim and not a setting"
            )
        required = ("method", "by") if from_receiver else ("method", "arg", "by")
        missing = [key for key in required if key not in entry]
        if missing:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares no "
                f"{', '.join(missing)} — `owner` is optional (spec §5a: a free function is an "
                f"answer, not an error), `method` with either `arg` or `from_receiver` says "
                f"where the value comes from, and `by` is the probe row behind the claim (§7b)"
            )
        # WHAT KIND of thing the identity yields — a closed pair, so a typo is a refusal
        # rather than a silent `address`. Almost every entry yields a whole address and
        # says nothing; a service-discovery lookup yields only the AUTHORITY (who is being
        # called, with no scheme and no path), and nothing about the resolved STRING could
        # tell the two apart: `customers-service` and `/api/v1` both lack a scheme, and
        # reading either as the other publishes a wrong column at `resolved` (`OI-142`).
        yields = entry.get("yields")
        if yields is not None and yields not in ("address", "authority"):
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares "
                f"`yields: {yields!r}` — the only values are `address` (the default, a whole "
                f"URL) and `authority` (who is being called, with no scheme and no path)"
            )
        if not isinstance(entry["by"], str) or not entry["by"]:
            raise CatalogError(
                f"loading value model {path}: `identified_by` entry {entry!r} declares a `by` "
                f"that is not a probe document's path"
            )
        entries.append(_identity(entry, entry.get("owner")))
    return entries


def _matching_keys(entry: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    """What makes one identity entry the same claim as another: everything it matches on.

    `by` is left out, and that is the whole point of the helper. It is PROVENANCE — where
    the claim was measured — not part of the claim, so a declared entry and the hoisted
    catalog spelling of the same producer are one entry and not two. Deduplicated the other
    way round, the shipped table would list that producer twice — once with its probe and
    once without — and a reader counting producers would count it twice.
    """
    return tuple(sorted((key, value) for key, value in entry.items() if key != "by"))


def _identity(entry: dict[str, Any], owner: Any) -> dict[str, Any]:
    """One entry with its `owner` converted to the SCIP symbol form the facts carry
    (`domain/symbols.type_descriptor`), and every other key verbatim.

    Converted HERE rather than where the walk reads it for the reason the engines already
    convert a catalog's owners once at run start: the catalogs stay readable in their own
    dotted notation, the facts stay one grammar, and the comparison happens against a
    string that was built once. An entry with no `owner` keeps none.
    """
    if owner is None:
        return dict(entry)
    return {**entry, "owner": type_descriptor(owner)}


def _hoisted(node: Any, path: Path, into: list[dict[str, Any]]) -> None:
    """Every hop declaration anywhere in one catalog document, as identity entries.

    Anywhere, because the three keys are not at one depth: `url_via` sits on a `fluent`
    root, a step and a terminal; `channel_via` on a `single_call` method row and on an
    `interface_implementation` entry; `call_wrappers` is a block of `matches`. A walk of the
    whole document reads all of them without this layer learning any style's shape — which
    is also what keeps it reading them after Task 10 has deleted the ones it can.
    """
    if isinstance(node, list):
        for entry in node:
            _hoisted(entry, path, into)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key not in _HOP_KEYS:
            _hoisted(value, path, into)
            continue
        if not isinstance(value, list):
            raise CatalogError(f"loading catalog {path}: `{key}` must be a list of entries")
        for entry in value:
            if not isinstance(entry, dict):
                raise CatalogError(f"loading catalog {path}: each `{key}` entry is a mapping")
            if key in _WRAPPER_KEYS:
                into.extend(_constructor_identities(entry, key, path))
            else:
                _check_class_arg(entry, key, path)
                into.append(_identity(entry, entry.get("owner")))


def _check_class_arg(entry: dict[str, Any], key: str, path: Path) -> None:
    """A `channel_via` entry's optional `class_arg` (spec 2026-11-05 §2): the argument of the
    same producing call holding the class literal of what the value (a key) addresses, read
    by the walk beside the value (`value_index.Answer.carried_class`). An argument index, and only
    on `channel_via`, the one hop key whose value a key is."""
    if "class_arg" not in entry:
        return
    class_arg = entry["class_arg"]
    if key != "channel_via" or not isinstance(class_arg, int) or isinstance(class_arg, bool):
        raise CatalogError(
            f"loading catalog {path}: a `{key}` entry declares `class_arg: {class_arg!r}`; "
            f"`class_arg` is an argument index, on a `channel_via` entry only"
        )
    if class_arg == entry.get("arg"):
        raise CatalogError(
            f"loading catalog {path}: a `{key}` entry reads argument {class_arg} as both the "
            f"value and its class"
        )


# `made_by`'s keys (D02 §2's `annotation_driven`, Android outbound spec M8). This load check is
# the one rule for the word and its keys; only the steps' own shape is checked where the word is
# read (`resolve/shapes/made_by.py`).
_MADE_BY_KEYS = frozenset({"owner", "method", "class_arg", "steps"})


def _check_made_by(raw: dict[str, Any], path: Path) -> None:
    """`matches.made_by` (Android outbound spec M8), refused at load anywhere but an outbound
    `annotation_driven` catalog: the word says where an annotation-declared CLIENT gets its
    server address, and on any other catalog it would load and be read by nothing. Its keys
    are the four the word has, `owner` and `method` names, `class_arg` an argument index as on
    `channel_via`."""
    matches = raw.get("matches")
    if not isinstance(matches, dict) or "made_by" not in matches:
        return
    if raw.get("style") != "annotation_driven" or raw.get("direction") != "outbound":
        raise CatalogError(
            f"loading catalog {path}: `made_by` is a word of an outbound `annotation_driven` "
            f"catalog only: it says where an annotation-declared client gets its server address"
        )
    declared = matches["made_by"]
    if not isinstance(declared, dict) or set(declared) != _MADE_BY_KEYS:
        raise CatalogError(
            f"loading catalog {path}: `made_by` declares {sorted(_MADE_BY_KEYS)} exactly, "
            f"got {declared!r}"
        )
    for key in ("owner", "method"):
        if not isinstance(declared[key], str) or not declared[key]:
            raise CatalogError(
                f"loading catalog {path}: `made_by`'s `{key}` must be a name, got {declared[key]!r}"
            )
    class_arg = declared["class_arg"]
    if not isinstance(class_arg, int) or isinstance(class_arg, bool) or class_arg < 0:
        raise CatalogError(
            f"loading catalog {path}: `made_by`'s `class_arg` is an argument index, "
            f"got {class_arg!r}"
        )


def _constructor_identities(entry: dict[str, Any], key: str, path: Path) -> list[dict[str, Any]]:
    """A wrapper entry as identity entries — one per `<name>_ctor_arg` it declares.

    The producer is the wrapper type's constructor, so the owner is that type and the
    method is `<init>`: `{type: HttpEntity, payload_ctor_arg: 0}` says `new HttpEntity(x)`
    stands for `x`, which is what `{owner, method, arg}` says in the other two keys.

    ONE ENTRY PER POSITION, not one per wrapper, and the shipped `record_wrappers` blocks
    are why: each declares `channel_ctor_arg` and `payload_ctor_arg` on one constructor,
    which is two claims about two arguments of the same producer. `last` is carried
    verbatim, as `all_strings` is — a rule resolved per site, never an index this layer
    could evaluate. Sorted by key name so an entry declaring two positions hoists in one
    order on every run.

    **EACH CARRIES ITS ROLE, and the role is read off the key's own prefix.** Two
    positions of one constructor are not interchangeable — one is the destination and one
    is the payload — and a pair of role-free entries cannot say which is which. The
    prefix before `_ctor_arg` already IS the role in every shipped spelling, so no
    vocabulary is invented here, no framework is named, and a wrapper that one day
    declares a third role works without touching this function. It matters because Task 10
    deletes these blocks: after that, the table is the only record of the pairing, and a
    table with no field for it would lose the distinction at exactly the moment the
    declaration that carried it goes.

    **The `_via` keys deliberately get NO role**, and the difference is not an omission.
    A `channel_via`/`url_via` entry names ONE position, and the consuming row already
    declares what that position means — the loader refuses a `channel_via` without a
    `channel_arg`/`url_arg` beside it, and Task 10 deletes the `_via` entry while leaving
    that meaning where it is. Stamping a role on those entries would also put the
    CONSUMER's meaning on the PRODUCER, which §1e forbids in as many words: one shipped
    producer's argument 0 is read as an address by two catalogs and as a destination by
    three, so a role there would split one producer into two entries and make the
    once-per-producer declaration impossible to write.

    `descriptor` is carried through where the entry declares one (CP-34): it is the only
    thing that tells two constructors of one type apart, so dropping it would merge
    measured overloads that disagree about where the payload is.
    """
    wrapper = entry.get("type")
    positions = sorted(name for name in entry if str(name).endswith(_CTOR_ARG))
    if not isinstance(wrapper, str) or not positions:
        raise CatalogError(
            f"loading catalog {path}: a `{key}` entry names a `type` and at least one "
            f"`<name>{_CTOR_ARG}` — got {entry!r}"
        )
    declared = (
        {"descriptor": entry["descriptor"]} if isinstance(entry.get("descriptor"), str) else {}
    )
    return [
        {
            "owner": type_descriptor(wrapper),
            "method": "<init>",
            **declared,
            "role": str(position)[: -len(_CTOR_ARG)],
            "arg": entry[position],
        }
        for position in positions
    ]


# D02 §1b. The payload-TYPE blocks, which a catalog takes from the shared shape
# model instead of declaring itself. Named here rather than inline because the
# same tuple answers two questions — which keys the model supplies, and which
# keys a catalog naming a model may not also declare — and the two must not
# drift apart.
_SHAPE_MODEL_BLOCKS = ("serialization", "nullability", "known_types")


def _shape_model_of(
    raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> dict[str, Any]:
    """The three payload-type blocks this catalog uses (D02 §1b).

    A catalog names a model and takes all three, or names none and declares
    what it declares. **It may not do both**, and that refusal is the whole
    mechanism: `A-C3` was one `known_types` entry present in thirty-three
    copies and absent from nine, and a catalog that cannot hold a copy cannot
    hold a copy that has drifted.

    A `shape_model` naming no file in `shape-models/` is refused in
    `_named_model`, which both model keys share, for the reason every other
    value in this file is: it reaches the derivation as a bound parameter, and
    a typo would silently strip a catalog of the serialisation, nullability and
    wire-type knowledge it believes it has — which is `A-C3` again, arriving
    through a misspelling instead of an omission.
    """
    model = _named_model(raw, "shape_model", models, path)
    if model is None:
        return raw
    declared = [block for block in _SHAPE_MODEL_BLOCKS if block in raw]
    if declared:
        raise CatalogError(
            f"loading catalog {path}: names `shape_model: {raw['shape_model']}` and also declares "
            f"{', '.join(declared)} — a catalog takes the shared model or declares its own, "
            f"never both. Forty-two copies of these blocks is how `A-C3` shipped (D02 §1b)"
        )
    return model


# The four keys a catalog names a model with, each to the subdirectory that holds
# the files and the section that defines it — the refusal below names both.
_MODEL_DIRECTORIES = {
    "shape_model": ("shape-models", "D02 §1b"),
    "bean_model": ("bean-models", "D02 §1c"),
    "step_model": ("step-models", "spec 2026-09-21 §5"),
    "client_model": ("client-models", "spec 2026-10-26 §3g"),
}


def _with_step_model(
    matches: Any, raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> Any:
    """`matches` with the named step model's `steps` and `undeclared_steps` merged in
    (spec 2026-09-21 §5, §6) — the table of a flow definition's members is the core
    library's, shared by every broker catalog that walks a flow, and declared once.

    The UNION, not a replacement: a broker catalog declares the steps on its own
    specs (`topic`, `exchangeName`) beside the shared table. A `(owner, method,
    descriptor)` both sides declare is refused here, by file — the engine's own
    same-name check would refuse it too, but after the union has hidden which side
    wrote it. `undeclared_steps` is one block, taken from the model or written by
    the catalog and never both, the `shape_model` rule for the same reason: two
    blocks would be two claims about the same unknown member.
    """
    model = _named_model(raw, "step_model", models, path)
    if model is None:
        return matches
    if not isinstance(matches, dict):
        raise CatalogError(f"loading catalog {path}: `matches` must be a mapping")
    own = list(matches.get("steps") or [])
    shared = list(model.get("steps") or [])
    seen = {_step_identity(step) for step in own}
    twice = sorted(str(step.get("method")) for step in shared if _step_identity(step) in seen)
    if twice:
        raise CatalogError(
            f"loading catalog {path}: names `step_model: {raw['step_model']}` and also "
            f"declares its steps `{'`, `'.join(twice)}` — one owner, method and descriptor "
            f"from both sides is two entries for one overload (spec 2026-09-21 §5)"
        )
    merged: dict[str, Any] = {**matches, "steps": [*own, *shared]}
    if "undeclared_steps" in model:
        if "undeclared_steps" in matches:
            raise CatalogError(
                f"loading catalog {path}: names `step_model: {raw['step_model']}` and also "
                f"declares `undeclared_steps` — a catalog takes the model's block or writes "
                f"its own, never both (spec 2026-09-21 §5)"
            )
        merged["undeclared_steps"] = model["undeclared_steps"]
    return merged


def _with_client_model(
    matches: Any, raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> Any:
    """`matches` with the named client model's `client_base` merged into the catalog's own
    (spec 2026-10-26 §3g item 2). Where a client's relative calls are sent — the ladder its
    base is set through, the setter, the join, the calls that may move it — is a property of
    the CLIENT, and one client issues the calls of several catalogs (Ktor's HTTP, WebSocket
    and SSE calls), so it is declared once in `client-models/` and each catalog states only
    what differs: where the client sits at its own call (`client_arg`).

    The UNION of the two halves, and a key both sides declare is refused by file, the
    `_with_step_model` rule for the same reason: a catalog that cannot hold a copy of the
    ladder cannot hold one that has drifted. Whether the merged key is COMPLETE is not asked
    here: `shapes/client_base_key.client_base_of`, which both engines declaring the key call,
    refuses a missing part with the catalog's name attached."""
    model = _named_model(raw, "client_model", models, path)
    if model is None:
        return matches
    if not isinstance(matches, dict):
        raise CatalogError(f"loading catalog {path}: `matches` must be a mapping")
    own = matches.get("client_base")
    if not isinstance(own, dict):
        raise CatalogError(
            f"loading catalog {path}: names `client_model: {raw['client_model']}` and declares "
            f"no `matches.client_base` mapping stating where its client sits (`client_arg`) — "
            f"the model says where a client's base is set, never which argument of this "
            f"catalog's call is the client (spec 2026-10-26 §3g)"
        )
    shared = model.get("client_base")
    if not isinstance(shared, dict):
        raise CatalogError(
            f"loading model `{raw['client_model']}` for catalog {path}: declares no "
            f"`client_base` mapping (spec 2026-10-26 §3g)"
        )
    twice = sorted(set(own) & set(shared))
    if twice:
        raise CatalogError(
            f"loading catalog {path}: names `client_model: {raw['client_model']}` and also "
            f"declares `client_base` keys `{'`, `'.join(twice)}` — the model's ladder is "
            f"declared once and a catalog states only where its client sits (spec 2026-10-26 "
            f"§3g)"
        )
    return {**matches, "client_base": {**shared, **own}}


def _step_identity(step: Any) -> tuple[frozenset[str], str, str | None]:
    """What makes one step entry the same overload as another, as the engine
    matches it: its owners as a SET (`[A, B]` and `[B, A]` are one owner set),
    its method, and its descriptor's PARAMETER portion (a return type is not
    method identity — `chain_match._same_overload`'s rule). A descriptor not spelled
    as one is compared as written; the engine refuses it by file."""
    if not isinstance(step, dict):
        return (frozenset({repr(step)}), "", None)
    owner = step.get("owner")
    owners = (
        frozenset(str(name) for name in owner)
        if isinstance(owner, list)
        else frozenset({str(owner)})
    )
    descriptor = step.get("descriptor")
    parameters = (
        parameter_types(descriptor)
        if isinstance(descriptor, str) and ")" in descriptor
        else (None if descriptor is None else str(descriptor))
    )
    return (owners, str(step.get("method")), parameters)


def _named_model(
    raw: dict[str, Any], key: str, models: dict[str, dict[str, Any]], path: Path
) -> dict[str, Any] | None:
    """The model `raw[key]` names, or None when the catalog names none.

    A name matching no file is refused here for the reason every other value
    in this file is: it reaches the derivation as a bound parameter, and a typo
    would silently strip a catalog of the knowledge it believes it has — the
    serialisation, nullability and wire-type blocks for a `shape_model` (`A-C3`
    arriving through a misspelling), the whole dependency-injection vocabulary
    for a `bean_model` (every `bean_via` capture unresolved, with nothing to say
    why).
    """
    named = raw.get(key)
    if named is None:
        return None
    subdirectory, section = _MODEL_DIRECTORIES[key]
    if not isinstance(named, str) or named not in models:
        raise CatalogError(
            f"loading catalog {path}: `{key}: {named!r}` names no file in "
            f"`{subdirectory}/` — known models: {sorted(models) or 'none'} ({section})"
        )
    return models[named]


def _bean_model_of(
    raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> dict[str, Any]:
    """The bean model the catalog names (`{}` for none), refused where the catalog selects
    observers by a parameter annotation (`mapping.selected_by_parameter`, spec 2026-11-05 §2)
    and the model declares no `qualifier_meta_annotations`: which annotations qualify an
    observed parameter is the container's knowledge (D02 §1c), and without it every qualified
    observer would be keyed, a false hop for each unqualified send of its class."""
    model = _named_model(raw, "bean_model", models, path) or {}
    matches = raw.get("matches")
    mapping = matches.get("mapping") if isinstance(matches, dict) else None
    if (
        isinstance(mapping, dict)
        and mapping.get("selected_by_parameter") is not None
        and not model.get("qualifier_meta_annotations")
    ):
        raise CatalogError(
            f"loading catalog {path}: it selects observers by a parameter annotation "
            f"(`mapping.selected_by_parameter`) and names no `bean_model` declaring "
            f"`qualifier_meta_annotations`; a qualified observer is kept with no key, and "
            f"which annotations qualify is the container's (D02 §1c)"
        )
    return model


_CONDITION_KINDS = ("profile", "property", "other")


# D02 §1b, §2f, §2g: the keys a shape model may hold, the keys its `serialization` block may
# hold, and N12's generator strategy words and `required` rule (`shapes.model_naming`,
# `shapes.model_fields`).
_SHAPE_MODEL_KEYS = frozenset(
    {"id", "displayName", "serialization", "nullability", "known_types", "wrappers"}
)
_SERIALIZATION_KEYS = frozenset(
    {
        "name_from",
        "ignore",
        "default_strategy",
        "accessors",
        "input_name_from",
        "alias_priority",
        "name_generator",
        "required",
        "defaults",
        "private_prefix",
        "excluded_when",
        "open_when",
        "output_fields",
        "output_open_when",
        "serializers",
        "serializer_names_when",
    }
)
_GENERATOR_STRATEGIES = frozenset({"camel", "pascal", "humps_camelize"})
_REQUIRED_RULES = frozenset({"no_default"})
_KNOWN_TYPE_KEYS = frozenset({"type", "wire", "format", "nullable", "by"})


def _check_shape_model(raw: dict[str, Any], path: Path) -> None:
    """Refuses a malformed shape model, naming the file (D02 §1b, §2f, §2g; plan
    2026-11-08-python-fastapi-inbound N12, N13): an unknown key, a `name_from` or
    `input_name_from` entry naming neither an `annotation` nor a `call` with its argument, a
    malformed `alias_priority`, `name_generator`, `defaults` or `known_types` entry, a strategy
    or `required` rule outside N12's words, a generator function naming no probe (`by:`). A
    typo here would silently strip every payload of the naming it believes it has."""
    where = f"loading model {path}"
    unknown = sorted(set(raw) - _SHAPE_MODEL_KEYS)
    serialization = raw.get("serialization") or {}
    unknown += sorted(f"serialization.{key}" for key in set(serialization) - _SERIALIZATION_KEYS)
    if unknown:
        raise CatalogError(f"{where}: unknown keys {unknown}")

    def dotted(value: Any) -> bool:
        return isinstance(value, str) and "." in value

    def call_entry(entry: Any, name: str, extra: frozenset[str] = frozenset()) -> None:
        if not (
            isinstance(entry, dict)
            and dotted(entry.get("call"))
            and _is_argument_reference(entry.get("arg"))
            and set(entry) <= {"call", "arg"} | extra
        ):
            raise CatalogError(f"{where}: `{name}` entry is `{{call, arg}}`, got {entry!r}")

    for entry in serialization.get("name_from") or []:
        if isinstance(entry, dict) and "annotation" in entry:
            continue
        call_entry(entry, "serialization.name_from")
    for entry in serialization.get("input_name_from") or []:
        call_entry(entry, "serialization.input_name_from")
    if "alias_priority" in serialization:
        priority = serialization["alias_priority"]
        call_entry(priority, "serialization.alias_priority", frozenset({"generator_wins"}))
        if not isinstance(priority.get("generator_wins"), int):
            raise CatalogError(f"{where}: `alias_priority.generator_wins` is an integer")
    generator = serialization.get("name_generator")
    if generator is not None:
        functions = generator.get("functions") if isinstance(generator, dict) else None
        config_calls = generator.get("config_call") if isinstance(generator, dict) else None
        if not (
            isinstance(generator, dict)
            and set(generator) <= {"config_field", "config_call", "arg", "by_name", "functions"}
            and isinstance(generator.get("config_field"), str)
            and (
                dotted(config_calls)
                or (
                    isinstance(config_calls, list)
                    and bool(config_calls)
                    and all(dotted(call) for call in config_calls)
                )
            )
            and _is_argument_reference(generator.get("arg"))
            and all(_is_argument_reference(one) for one in generator.get("by_name") or [])
            and isinstance(functions, list)
        ):
            raise CatalogError(
                f"{where}: `name_generator` is `{{config_field, config_call (one or a list), "
                f"arg, by_name?, functions}}`, got {generator!r}"
            )
        for entry in functions:
            if not (
                isinstance(entry, dict)
                and set(entry) == {"function", "strategy", "by"}
                and dotted(entry["function"])
                and entry["strategy"] in _GENERATOR_STRATEGIES
            ):
                raise CatalogError(
                    f"{where}: `name_generator.functions` entry is `{{function, strategy, by}}` "
                    f"with a strategy in {sorted(_GENERATOR_STRATEGIES)}, got {entry!r}"
                )
            _check_probe(entry["by"], where)
    if "required" in serialization and serialization["required"] not in _REQUIRED_RULES:
        raise CatalogError(
            f"{where}: `required` is one of {sorted(_REQUIRED_RULES)}, got "
            f"{serialization['required']!r}"
        )
    for entry in serialization.get("defaults") or []:
        when = entry.get("required_when") if isinstance(entry, dict) else None
        if not (
            isinstance(entry, dict)
            and set(entry) <= {"call", "default_arg", "required_when"}
            and dotted(entry.get("call"))
            and isinstance(entry.get("default_arg"), list)
            and all(_is_argument_reference(one) for one in entry["default_arg"])
            and (
                when is None
                or (
                    isinstance(when, dict)
                    and set(when) == {"arg", "equals_field"}
                    and _is_argument_reference(when["arg"])
                    and dotted(when["equals_field"])
                )
            )
        ):
            raise CatalogError(
                f"{where}: `defaults` entry is `{{call, default_arg: [<reference>], "
                f"required_when?: {{arg, equals_field}}}}`, got {entry!r}"
            )
    excluded = serialization.get("excluded_when")
    if "excluded_when" in serialization and not (
        isinstance(excluded, dict)
        and set(excluded) == {"keyword", "value"}
        and isinstance(excluded["keyword"], str)
        and excluded["keyword"].isidentifier()
        and isinstance(excluded["value"], str | int | float | bool)
    ):
        raise CatalogError(
            f"{where}: `excluded_when` is `{{keyword: <name>, value: <literal>}}`, got {excluded!r}"
        )
    serializers = serialization.get("serializers")
    if "serializers" in serialization and not (
        isinstance(serializers, list)
        and serializers
        and all(isinstance(name, str) and name.isidentifier() for name in serializers)
    ):
        raise CatalogError(
            f"{where}: `serializers` is a non-empty list of method names, got {serializers!r}"
        )
    names_when = serialization.get("serializer_names_when")
    if "serializer_names_when" in serialization and not (
        "serializers" in serialization
        and isinstance(names_when, dict)
        and set(names_when) == {"keyword", "value"}
        and isinstance(names_when["keyword"], str)
        and names_when["keyword"].isidentifier()
        and isinstance(names_when["value"], str | int | float | bool)
    ):
        raise CatalogError(
            f"{where}: `serializer_names_when` is `{{keyword: <name>, value: <literal>}}` beside "
            f"`serializers`, got {names_when!r}"
        )
    opened = serialization.get("open_when")
    if "open_when" in serialization and not (
        isinstance(opened, dict)
        and set(opened) == {"arg", "values"}
        and _is_argument_reference(opened["arg"])
        and isinstance(opened["values"], list)
        and opened["values"]
        and all(isinstance(value, str) for value in opened["values"])
    ):
        raise CatalogError(
            f"{where}: `open_when` is `{{arg: <argument>, values: [<literal>, ...]}}`, got "
            f"{opened!r}"
        )
    for entry in serialization.get("output_fields") or []:
        if not (
            isinstance(entry, dict)
            and set(entry) <= {"decorator", "name_from", "absent_when"}
            and dotted(entry.get("decorator"))
            and all(
                _is_argument_reference(entry[key])
                for key in ("name_from", "absent_when")
                if key in entry
            )
        ):
            raise CatalogError(
                f"{where}: `output_fields` entry is `{{decorator, name_from?, absent_when?}}`, "
                f"got {entry!r}"
            )
    for entry in serialization.get("output_open_when") or []:
        decorator = isinstance(entry, dict) and set(entry) == {"decorator"}
        method = (
            isinstance(entry, dict)
            and set(entry) <= {"method", "also_input", "except_declared_by"}
            and isinstance(entry.get("method"), str)
            and entry["method"].isidentifier()
            and isinstance(entry.get("also_input", False), bool)
            and ("except_declared_by" not in entry or dotted(entry["except_declared_by"]))
        )
        if not ((decorator and dotted(entry["decorator"])) or method):
            raise CatalogError(
                f"{where}: `output_open_when` entry is `{{decorator}}` or `{{method, also_input?, "
                f"except_declared_by?}}`, got {entry!r}"
            )
    prefix = serialization.get("private_prefix")
    if "private_prefix" in serialization and not (isinstance(prefix, str) and prefix):
        raise CatalogError(f"{where}: `private_prefix` is a non-empty string, got {prefix!r}")
    for entry in raw.get("known_types") or []:
        if not (
            isinstance(entry, dict)
            and set(entry) <= _KNOWN_TYPE_KEYS
            and isinstance(entry.get("type"), str)
            and isinstance(entry.get("wire"), str)
        ):
            raise CatalogError(
                f"{where}: `known_types` entry is `{{type, wire, format?, nullable?, by?}}`, "
                f"got {entry!r}"
            )
        if "by" in entry:
            _check_probe(entry["by"], where)


def _check_probe(by: Any, where: str) -> None:
    """A `by:` is the path of the probe that read the rule."""
    if not isinstance(by, str) or not by:
        raise CatalogError(f"{where}: `by` names the probe that read the rule, got {by!r}")


def _check_bean_model(raw: dict[str, Any], path: Path) -> None:
    """Refuses a malformed `conditions` or `presence` block of a bean model — or a malformed
    `stereotypes` / `configuration_annotation` / `stereotype_name_attrs` /
    `interface_registrations` / `qualifier_meta_annotations` — naming the file
    (spec 2026-10-22 conditional-beans §2a). What the resolve pass reads from them is a
    framework rule, so every entry carries the probe that measured it (`by:`): a rule nobody
    measured is a guess, and a typo here would silently strip every bean of its condition."""
    where = f"loading model {path}"
    if "conditions" in raw:
        declared = raw["conditions"]
        if not isinstance(declared, dict):
            raise CatalogError(
                f"{where}: `conditions` must be a mapping of kind to entry, got {declared!r}"
            )
        for kind, entry in declared.items():
            if kind not in _CONDITION_KINDS or not isinstance(entry, dict):
                raise CatalogError(
                    f"{where}: `conditions.{kind}`: the kinds are `profile`, `property` and "
                    "`other`, each a mapping"
                )
            if kind == "other":
                names = entry.get("annotations")
                if not isinstance(names, list) or not names or not entry.get("by"):
                    raise CatalogError(
                        f"{where}: `conditions.other` needs `annotations` (a list) and a `by:` probe"
                    )
            elif not isinstance(entry.get("annotation"), str) or not entry.get("by"):
                raise CatalogError(
                    f"{where}: `conditions.{kind}` needs `annotation` and a `by:` probe"
                )
            # Who sets the condition's inputs (spec 2026-10-23 deployment-set-conditions §3a):
            # a misspelling would silently decide from the module's files again.
            if "set_by" in entry and entry["set_by"] != "deployment":
                raise CatalogError(
                    f"{where}: `conditions.{kind}.set_by` is `deployment` or absent, "
                    f"got {entry['set_by']!r}"
                )
            if "set_by" in entry and not entry.get("set_by_probe"):
                raise CatalogError(
                    f"{where}: `conditions.{kind}.set_by` needs a `set_by_probe:` probe"
                )
    if "presence" in raw:
        presence = raw["presence"]
        strings = ("missing", "present", "order_reason", "present_cycle_reason")
        lists = ("type_attrs", "name_attrs", "annotation_attrs")
        if (
            not isinstance(presence, dict)
            or not all(isinstance(presence.get(key), str) for key in strings)
            or not all(isinstance(presence.get(key), list) for key in lists)
            or not presence.get("by")
        ):
            raise CatalogError(
                f"{where}: `presence` needs `missing` and `present` (annotation names), "
                "`type_attrs`, `name_attrs` and `annotation_attrs` (lists), `order_reason`, "
                "`present_cycle_reason` and a `by:` probe"
            )
    # Which classes are beans at all (CP-44 row 5): an empty or malformed list would make
    # every scanned class unconditional without a word, the failure the blocks above refuse.
    if "stereotypes" in raw:
        stereotypes = raw["stereotypes"]
        if (
            not isinstance(stereotypes, list)
            or not stereotypes
            or not all(isinstance(name, str) and name for name in stereotypes)
        ):
            raise CatalogError(
                f"{where}: `stereotypes` must be a non-empty list of annotation names, "
                f"got {stereotypes!r}"
            )
    if "configuration_annotation" in raw:
        configuration = raw["configuration_annotation"]
        if not isinstance(configuration, str) or not configuration:
            raise CatalogError(
                f"{where}: `configuration_annotation` must be one annotation name, "
                f"got {configuration!r}"
            )
    # The attribute naming a scanned bean, per stereotype (CP-44 row 6): a malformed entry
    # would give every scanned class its default name, read as decided.
    if "stereotype_name_attrs" in raw:
        naming = raw["stereotype_name_attrs"]
        if not isinstance(naming, dict) or not all(
            isinstance(name, str) and name and isinstance(attr, str) and attr
            for name, attr in naming.items()
        ):
            raise CatalogError(
                f"{where}: `stereotype_name_attrs` must map each annotation name to one "
                f"attribute, got {naming!r}"
            )
    # Which annotations make another a qualifier (spec 2026-11-05 §4 item 6): a bare string would
    # iterate as its characters and mark nothing, every qualified observer silently keyed.
    if "qualifier_meta_annotations" in raw:
        markers = raw["qualifier_meta_annotations"]
        if (
            not isinstance(markers, list)
            or not markers
            or not all(isinstance(name, str) and name for name in markers)
        ):
            raise CatalogError(
                f"{where}: `qualifier_meta_annotations` must be a non-empty list of annotation "
                f"names, got {markers!r}"
            )
    _check_injection(raw, where)
    # Interfaces the framework registers and implements at run time (CP-46): a malformed entry
    # would leave every such interface without a route, its calls reading as unanswered.
    if "interface_registrations" in raw:
        registrations = raw["interface_registrations"]
        optional = ("annotation", "excluded_by")
        if (
            not isinstance(registrations, list)
            or not registrations
            or not all(
                isinstance(entry, dict)
                and isinstance(entry.get("supertypes"), list)
                and entry["supertypes"]
                and all(isinstance(name, str) and name for name in entry["supertypes"])
                and all(isinstance(entry.get(key, ""), str) for key in optional)
                and isinstance(entry.get("by"), str)
                and entry["by"]
                for entry in registrations
            )
        ):
            raise CatalogError(
                f"{where}: `interface_registrations` must be a non-empty list of entries, each "
                "with `supertypes` (a non-empty list of type names), optional `annotation` and "
                f"`excluded_by` (annotation names) and a `by:` probe, got {registrations!r}"
            )


_INJECTIONS = ("exact_key", "candidates")
_NAMES_RECIPE = "names_recipe"
_EMPTY_RECIPES = ("parameter_type",)


def _check_names_recipe(raw: dict[str, Any], where: str) -> None:
    """`injection: names_recipe`'s keys (`_check_injection`): a misspelt one would leave every
    marked parameter filled by nothing, read as a parameter no call fills."""
    if "declaring_annotation" in raw:
        raise CatalogError(
            f"{where}: `injection: names_recipe` reads the recipe a call names; it declares no "
            "`declaring_annotation`"
        )
    calls = raw.get("recipe_calls")
    if not isinstance(calls, list) or not calls:
        raise CatalogError(f"{where}: `injection: names_recipe` needs a non-empty `recipe_calls`")
    for entry in calls:
        reference = entry.get("recipe_arg") if isinstance(entry, dict) else None
        if (
            not isinstance(entry, dict)
            or set(entry) != {"owner", "method", "recipe_arg"}
            or not all(isinstance(entry[key], str) and entry[key] for key in ("owner", "method"))
            or not _is_argument_reference(reference)
        ):
            raise CatalogError(
                f"{where}: a `recipe_calls` entry is `{{owner, method, recipe_arg}}`, "
                f"`recipe_arg` a position, `{{keyword: name}}` or `{{arg: N, keyword: name}}`, "
                f"got {entry!r}"
            )
    if raw.get("empty_recipe", _EMPTY_RECIPES[0]) not in _EMPTY_RECIPES:
        raise CatalogError(
            f"{where}: `empty_recipe` is one of {list(_EMPTY_RECIPES)}, got {raw['empty_recipe']!r}"
        )


def _is_argument_reference(value: Any) -> bool:
    """A position, or `{keyword: name}` / `{arg: N, keyword: name}` (`_check_argument_references`'
    form)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value >= 0
    if not isinstance(value, dict) or not set(value) <= _REFERENCE_KEYS:
        return False
    keyword, position = value.get("keyword"), value.get("arg", 0)
    return (
        isinstance(keyword, str)
        and keyword.isidentifier()
        and isinstance(position, int)
        and not isinstance(position, bool)
        and position >= 0
    )


# Spring's rungs (D02 §1c): `candidates` weighs the candidates by them, `exact_key` reads none.
_LADDER_KEYS = ("qualifier_annotation", "name_attrs", "primary_annotation")


def _check_injection(raw: dict[str, Any], where: str) -> None:
    """Refuses a malformed recipe vocabulary of a bean model (spec 2026-11-05 di-recipe-hop
    §2c). The value walk reads every model, so a model that declares recipes must say how
    the container matches a parameter to one: `exact_key` (Dagger's qualifier and full type)
    or `candidates` (Spring's ladder, whose keys it then needs). A model with no
    `declaring_annotation` declares no recipe and says nothing about injection.

    `names_recipe` (plan 2026-11-08 N5) is the third: the recipe is the value a marker call is
    handed, so the model names those calls (`recipe_calls`: `{owner, method, recipe_arg}`,
    `recipe_arg` an argument reference) and, optionally, what a call handed none makes the
    recipe (`empty_recipe: parameter_type`), and declares no `declaring_annotation`."""
    if raw.get("injection") == _NAMES_RECIPE:
        _check_names_recipe(raw, where)
        return
    if "declaring_annotation" not in raw:
        for key in ("injection", "multibinding_annotations", "injecting_annotations"):
            if key in raw:
                raise CatalogError(
                    f"{where}: `{key}` needs the `declaring_annotation` that marks a recipe"
                )
        return
    injection = raw.get("injection")
    if injection not in _INJECTIONS:
        raise CatalogError(
            f"{where}: a model with a `declaring_annotation` declares how a parameter is "
            f"matched to a recipe; `injection` is `exact_key` or `candidates`, "
            f"got {injection!r}"
        )
    if injection == "candidates":
        for key in _LADDER_KEYS:
            value = raw.get(key)
            if key == "name_attrs":
                valid = isinstance(value, list) and all(isinstance(v, str) and v for v in value)
            else:
                valid = isinstance(value, str) and bool(value)
            if not valid:
                raise CatalogError(
                    f"{where}: `injection: candidates` weighs candidates by the ladder; "
                    f"`{key}` is missing or malformed, got {value!r}"
                )
    elif not raw.get("qualifier_meta_annotations"):
        # Without it no annotation is a qualifier, and every qualified recipe would match an
        # unqualified parameter: a false value for each.
        raise CatalogError(
            f"{where}: `injection: exact_key` compares qualifiers; `qualifier_meta_annotations` "
            "must name the annotations that make one"
        )
    for key in ("multibinding_annotations", "injecting_annotations"):
        if key not in raw:
            continue
        names = raw[key]
        if (
            not isinstance(names, list)
            or not names
            or not all(isinstance(name, str) and name for name in names)
        ):
            raise CatalogError(
                f"{where}: `{key}` must be a non-empty list of annotation names, got {names!r}"
            )


def _declaration_only(raw: dict[str, Any], path: Path) -> bool:
    """Whether a file declares a model for its family and no boundary (D02 §1, amended
    2026-11-17): it has neither `style` nor `matches`, and then it needs `id`, `detect` and a
    `config_model`. No engine runs it. A file with either of the two keeps requiring both."""
    if "style" in raw or "matches" in raw:
        return False
    for key in ("id", "detect", "config_model"):
        _required(raw, key, path)
    return True


def _required(raw: dict[str, Any], key: str, path: Path) -> Any:
    if key not in raw:
        raise CatalogError(
            f"loading catalog {path}: no `{key}` — every catalog declares one (D02 §1)"
        )
    return raw[key]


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


def _closed_or_absent(raw: dict[str, Any], key: str, values: type[StrEnum], path: Path) -> str:
    """`protocol`/`direction`: one of D00's closed sets, or the empty string
    where the catalog declares the key at all (2O design §4).

    Absence is a CLAIM — "this catalog derives nothing with a wire identity" —
    and it is checked where the claim can be judged, not here. This layer knows
    which values are legal; it does not know which catalogs need one, because
    that is knowledge of `application/resolve`, which this layer must not
    import. `resolve/endpoints.py` refuses a catalog that MINTS ENDPOINT ROWS
    and declares no protocol, and one that mints none and declares one,
    carrying `Catalog.source` so either error still names the file — exactly
    the split the module docstring above states for `style` itself.

    A key written with a value outside the set is still refused right here: a
    typo is not an absence, and `protocol: htp` must never be read as "no wire
    identity".
    """
    if key not in raw:
        return ""
    return _closed(raw, key, values, path)


def _closed(raw: dict[str, Any], key: str, values: type[StrEnum], path: Path) -> str:
    """Checks one field against a closed set of D00 (`domain/closed_sets.py`).

    The sets are closed on purpose: adding a value is a schema change, never
    an implementation choice (NFR-5). So a value outside one is not a new
    kind of endpoint, it is a mistake, and the only place it is still cheap
    to name is the file it came from.
    """
    value = _required(raw, key, path)
    allowed = sorted(member.value for member in values)
    if value not in allowed:
        raise CatalogError(
            f"loading catalog {path}: `{key}: {value}` is not one of "
            f"{', '.join(allowed)} — D00's closed sets are closed (NFR-5)"
        )
    return str(value)


# The three ways one `terminals` rule may name a callee (D02 §2j). Exactly one
# per rule: a rule naming none reaches nothing and would sit in the catalog
# looking like a rule, and a rule naming two says two different things about
# the same answer.
_TERMINAL_ROUTES = ("owner", "supertype", "scanned_by")


def _terminals(raw: dict[str, Any], path: Path) -> list[dict[str, Any]]:
    """The `terminals` block, with every rule checked HERE (D02 §2j, W30).

    `kind` and `target` are written straight into closed columns of `call_edges`
    and out into the exported bundle, so they take the same check `protocol` and
    `direction` take and for the reason `_closed` gives: `kind: persistance`
    is not a new kind of terminal, it is a typo, and the file it came from is
    the last place naming it is cheap. Unchecked, it reached the column, the
    rendered `Reaches` cell and the bundle without a word.

    The route check is the same argument one level up. A rule naming none of
    the three matched nothing and said so nowhere; a missing `kind` raised a
    bare `KeyError` at resolve time, with no catalog path in it.
    """
    declared = raw.get("terminals", [])
    if not isinstance(declared, list):
        raise CatalogError(f"loading catalog {path}: `terminals` must be a list of rules")
    for rule in declared:
        if not isinstance(rule, dict):
            raise CatalogError(f"loading catalog {path}: each `terminals` rule must be a mapping")
        routes = [name for name in _TERMINAL_ROUTES if name in rule]
        if len(routes) != 1:
            raise CatalogError(
                f"loading catalog {path}: a `terminals` rule names "
                f"{', '.join(routes) or 'none'} — exactly one of "
                f"{', '.join(_TERMINAL_ROUTES)} is required (D02 §2j)"
            )
        _closed(rule, "kind", TerminalKind, path)
        if "target" in rule:
            _closed(rule, "target", TargetKind, path)
    return list(declared)


# The conditions a `hand_off_effects` entry may say a call refuses on (spec 2026-11-02 rule
# 7). A closed set: a condition the walk does not implement would read as never holding.
_REFUSALS = ("bound_elsewhere",)


def _hand_off_effect(entry: Any, path: Path) -> dict[str, Any]:
    """One `hand_off_effects` entry, checked and converted: the owner as a type symbol (the
    facts' spelling), each `argN` as its index."""
    where = f"loading value model {path}: a `hand_off_effects` entry"
    if not isinstance(entry, dict) or not all(
        entry.get(key) for key in ("owner", "method", "descriptor", "arg", "by")
    ):
        raise CatalogError(
            f"{where} needs `owner`, `method`, `descriptor`, `arg` and the `by` that measured "
            f"it, got {entry!r}"
        )
    unknown = set(entry) - {
        "owner",
        "method",
        "descriptor",
        "arg",
        "binds",
        "refuses",
        "hands_to",
        "by",
        "rows",
    }
    if unknown:
        raise CatalogError(f"{where} declares keys this loader does not read: {sorted(unknown)}")
    binds = entry.get("binds")
    if binds is not None and (
        not isinstance(binds, dict)
        or set(binds) != {"part", "to"}
        or not isinstance(binds["part"], str)
    ):
        raise CatalogError(f"{where}: `binds` is `{{part, to}}`, got {binds!r}")
    refuses = entry.get("refuses")
    if refuses is not None and (refuses not in _REFUSALS or binds is None):
        raise CatalogError(
            f"{where}: `refuses` is one of {list(_REFUSALS)} and needs `binds`, got {refuses!r}"
        )
    hands_to = entry.get("hands_to") or []
    if not isinstance(hands_to, list) or not all(
        isinstance(handed, dict)
        and set(handed) == {"owner", "method", "descriptor", "arg"}
        and all(handed.values())
        for handed in hands_to
    ):
        raise CatalogError(
            f"{where}: `hands_to` is a list of `{{owner, method, descriptor, arg}}`, "
            f"got {hands_to!r}"
        )
    return {
        "owner": type_descriptor(str(entry["owner"])),
        "method": str(entry["method"]),
        "descriptor": str(entry["descriptor"]),
        "arg": _arg_index(entry["arg"], where),
        "hands_to": [
            {
                "owner": type_descriptor(str(handed["owner"])),
                "method": str(handed["method"]),
                "descriptor": str(handed["descriptor"]),
                "arg": _arg_index(handed["arg"], where),
            }
            for handed in hands_to
        ],
        "binds": None
        if binds is None
        else {"part": binds["part"], "to": _arg_index(binds["to"], where)},
        "refuses": refuses,
        "by": str(entry["by"]),
    }


# What a `returns_argument` entry may say a call does: three forms name its argument N, two
# (`returns_receiver`, `returns_new`) name none
# (design 2026-11-06-reading-decorators §3d, §3e).
_RETURNS_FORMS = ("returns", "result_returns", "result_calls", "returns_receiver", "returns_new")
# The two forms one entry may state together (ruling R5/A1 of 2026-11-25): a decorator usable
# bare or with arguments (`login_required(view)`, `login_required(login_url=...)(view)`).
# Where the call writes argument N, `result_calls`: the result runs it. Where it does not,
# `result_returns`: the result is a decorator that hands back what it is applied to.
_TWO_USES = ("result_returns", "result_calls")
# The form that names no argument: the call returns its receiver, written `returns_receiver:
# true` as a `fluent` step writes it (ruling 4, spec 2026-10-30; plan 3 R13).
_RETURNS_RECEIVER = "returns_receiver"
# The other form that names no argument: the call returns a new object of the type written,
# `returns_new: pkg.Type` (ruled 2026-11-30), for a library call whose body is not read.
_RETURNS_NEW = "returns_new"


def _returns_argument(entry: Any, path: Path) -> dict[str, Any]:
    """One `returns_argument` entry, checked and converted: the owner as a type symbol (the
    facts' spelling, a module's included: `click.decorators` is `click/decorators#`), the one
    form it states, and its `argN` as the position N. The two-use form (`_TWO_USES`) states
    `result_calls` and, under `unwritten`, `result_returns`."""
    where = f"loading value model {path}: a `returns_argument` entry"
    if not isinstance(entry, dict):
        raise CatalogError(f"{where} is a mapping, got {entry!r}")
    forms = [form for form in _RETURNS_FORMS if form in entry]
    unknown = sorted(set(entry) - {"owner", "method", "by", *_RETURNS_FORMS})
    two_uses = tuple(forms) == _TWO_USES
    if two_uses and entry[forms[0]] != entry[forms[1]]:
        raise CatalogError(
            f"{where}: `result_calls` and `result_returns` on one entry state the two uses of "
            f"ONE argument, written and not written, got {entry!r}"
        )
    if two_uses:
        forms = ["result_calls"]
    if (
        unknown
        or len(forms) != 1
        or not isinstance(entry.get("owner"), str)
        or not isinstance(entry.get("method"), str)
        or not str(entry["method"]).isidentifier()
        or not entry.get("by")
    ):
        raise CatalogError(
            f"{where} is `{{owner, method, <one of {', '.join(_RETURNS_FORMS)}>: <value>, by}}`, "
            f"got {entry!r}"
        )
    if forms[0] == _RETURNS_RECEIVER and entry[_RETURNS_RECEIVER] is not True:
        raise CatalogError(f"{where}: `{_RETURNS_RECEIVER}` is written `true`, got {entry!r}")
    if forms[0] == _RETURNS_NEW and not (
        isinstance(entry[_RETURNS_NEW], str)
        and "." in entry[_RETURNS_NEW]
        and all(part.isidentifier() for part in entry[_RETURNS_NEW].split("."))
    ):
        raise CatalogError(f"{where}: `{_RETURNS_NEW}` is a dotted type name, got {entry!r}")
    stated: Any = entry[forms[0]]
    # `{ arg: N, element: M }`: where the argument is a written tuple, its element M.
    element = None
    if forms[0] == "returns" and isinstance(stated, dict):
        if set(stated) != {"arg", "element"} or not all(
            isinstance(stated[key], int) and not isinstance(stated[key], bool) and stated[key] >= 0
            for key in stated
        ):
            raise CatalogError(
                f"{where}: `returns` is `argN` or `{{arg: N, element: M}}`, got {entry!r}"
            )
        stated, element = f"arg{stated['arg']}", stated["element"]
    return {
        "owner": type_descriptor(str(entry["owner"])),
        "method": str(entry["method"]),
        "form": forms[0],
        # The receiver is no argument: the position is unused for that form.
        "arg": 0 if forms[0] in (_RETURNS_RECEIVER, _RETURNS_NEW) else _arg_index(stated, where),
        # `returns_new`: the type of the object the call returns, as a type symbol.
        "new": type_descriptor(stated) if forms[0] == _RETURNS_NEW else None,
        "element": element,
        # The two-use form: what the entry states of a call that does not write the argument.
        "unwritten": "result_returns" if two_uses else None,
        "by": str(entry["by"]),
    }


# The `returns_arguments` form an `environment_reads` entry is read as (`terms.ENVIRONMENT_READ`).
ENVIRONMENT_READ = "environment_read"
# The `returns_arguments` form a `key_reads` entry is read as (`terms.KEY_READ`).
KEY_READ = "key_read"


def _environment_read(entry: Any, path: Path) -> dict[str, Any]:
    """One `environment_reads` entry, checked and converted to a `returns_arguments` row."""
    where = f"loading value model {path}: an `environment_reads` entry"
    if not isinstance(entry, dict):
        raise CatalogError(f"{where} is a mapping, got {entry!r}")
    key = entry.get("key_arg")
    default = entry.get("default_arg")
    if (
        set(entry) - {"owner", "method", "key_arg", "default_arg", "by"}
        or not isinstance(entry.get("owner"), str)
        or not isinstance(entry.get("method"), str)
        or not str(entry["method"]).isidentifier()
        or not entry.get("by")
        or not _is_argument_reference(key)
        or (default is not None and not _is_argument_reference(default))
    ):
        raise CatalogError(
            f"{where} is `{{owner, method, key_arg, default_arg?, by}}` with each `*_arg` an "
            f"integer or `{{keyword: name}}`, got {entry!r}"
        )
    return {
        "owner": type_descriptor(str(entry["owner"])),
        "method": str(entry["method"]),
        "form": ENVIRONMENT_READ,
        "arg": key,
        "default": default,
        "by": str(entry["by"]),
    }


# The styles whose engines read an argument written in a keyword form (`{keyword: name}`,
# `{arg: N, keyword: name}`, design 2026-11-06-reading-decorators §3a), and the keys whose
# every reader there takes such a reference (`value_index.argument_slot`, `arg_at`): `single_call`'s
# own `methods` positions, a `mount`'s four (`router_arg`, `prefix_arg`, `dependencies_arg`,
# `host_arg`),
# a `router_holds` entry's two, a call-naming `request_params` entry's, and `request_body`'s
# `embed_arg` (plan 2026-11-08 Task 7, on a `fluent` catalog). Every
# other `*_arg` key is read as an integer somewhere (`client_arg`, `class_arg`, `value_arg`,
# `block_arg`, `options_arg`, `handler_arg`, `payload_arg`, `receiver_arg`, …), and so is
# `channel_arg` on a catalog that declares `dispatch` (`dispatch_hops`), so a mapping there
# would fail at run time: it is refused at load.
_KEYWORD_ARGUMENT_STYLES = ("fluent", "single_call")
_REFERENCE_ARGUMENT_KEYS = frozenset(
    {
        "url_arg",
        "channel_arg",
        "body_arg",
        "response_arg",
        "record_arg",
        "method_arg",
        "lambda_arg",
        "address_arg_2",
        "router_arg",
        "parent_arg",
        "prefix_arg",
        "dependencies_arg",
        "host_arg",
        "name_arg",
        "required_arg",
        "default_arg",
        "flag_arg",
        "embed_arg",
        "base_arg",
    }
)
# The `*_arg` keys that may hold a LIST of argument references: a `single_call` row's
# `body_arg` (plan 3 ruling R11, the body keywords a library takes in its own precedence) and
# `channel_arg` (ruled 2026-12-02, option A). `url_arg` takes none: that form was not approved.
_LIST_ARGUMENT_KEYS = frozenset({"body_arg", "channel_arg"})
# `annotation_arg` names an annotation attribute's condition (`protocol_hint`, `wrappers`), a
# mapping by design and no argument of a call.
_NOT_AN_ARGUMENT = frozenset({"annotation_arg"})
_REFERENCE_KEYS = frozenset({"arg", "keyword"})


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


def _check_argument_references(node: Any, style: Any, path: Path, dispatch: bool = False) -> None:
    """Every mapping a `*_arg` key in the catalog holds is an argument reference: exactly
    `{keyword: name}` or `{arg: N, keyword: name}`, a keyword that is an identifier and a
    position that is a non-negative integer, on a key whose every reader takes one in a style
    that reads it (`_REFERENCE_ARGUMENT_KEYS`). A mapping in another shape, on another key or
    on another style is refused naming the file, since its reader would read it as nothing,
    as half of what it says, or fail at run time."""
    if isinstance(node, dict) and dispatch is False and "dispatch" in node and "style" in node:
        dispatch = True
    if isinstance(node, list):
        for item in node:
            _check_argument_references(item, style, path, dispatch)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key == "url_arg" and isinstance(value, list):
            raise CatalogError(
                f"loading catalog {path}: `url_arg: {value!r}` — `url_arg` is one argument "
                f"reference; only `body_arg` and `channel_arg` take a list"
            )
        if key in _LIST_ARGUMENT_KEYS and isinstance(value, list):
            if (
                style != "single_call"
                or not value
                or not all(_is_argument_reference(one) for one in value)
            ):
                raise CatalogError(
                    f"loading catalog {path}: `{key}: {value!r}` — a list of argument "
                    f"references is read on a single_call row only, a non-empty list, each a "
                    f"position or `{{keyword: name}}` / `{{arg: N, keyword: name}}`"
                )
            continue
        if (
            isinstance(key, str)
            and key.endswith("_arg")
            and key not in _NOT_AN_ARGUMENT
            and isinstance(value, dict)
        ):
            keyword, position = value.get("keyword"), value.get("arg", 0)
            valid = (
                set(value) <= _REFERENCE_KEYS
                and isinstance(keyword, str)
                and keyword.isidentifier()
                and isinstance(position, int)
                and not isinstance(position, bool)
                and position >= 0
            )
            if not valid or style not in _KEYWORD_ARGUMENT_STYLES:
                raise CatalogError(
                    f"loading catalog {path}: `{key}: {value!r}` — an argument is a position, "
                    f"or `{{keyword: name}}` / `{{arg: N, keyword: name}}` on a "
                    f"{' or '.join(_KEYWORD_ARGUMENT_STYLES)} catalog"
                )
            if key not in _REFERENCE_ARGUMENT_KEYS or (dispatch and key == "channel_arg"):
                raise CatalogError(
                    f"loading catalog {path}: `{key}: {value!r}` — `{key}` is read as an "
                    f"argument position only; the keyword forms are read on "
                    f"{', '.join(sorted(_REFERENCE_ARGUMENT_KEYS))}"
                )
        _check_argument_references(value, style, path, dispatch)


# D00 §4's `root_kind` members a catalog may route its rows to (design
# 2026-11-06-reading-decorators §5, approved): only `entry_point`. An endpoint row reaches
# `roots` as `inbound_endpoint` and a scheduled one as `scheduled` without any catalog saying so.
_CATALOG_ROOT_KINDS = ("entry_point",)
# The one style whose engine routes rows by `root_kind`: a Python decorator registration is
# always a chain (the call that makes the decorator, then its `__call__`).
_ROOT_KIND_STYLES = ("fluent",)


def _root_kind(raw: dict[str, Any], path: Path) -> str | None:
    """`root_kind`, checked: absent, or `entry_point` on a `fluent` catalog that declares no
    `protocol` and no `direction` (a program has no wire identity)."""
    if "root_kind" not in raw:
        return None
    declared = raw["root_kind"]
    if declared not in _CATALOG_ROOT_KINDS:
        raise CatalogError(
            f"loading catalog {path}: `root_kind: {declared!r}` — a catalog routes its rows to "
            f"{', '.join(_CATALOG_ROOT_KINDS)} only"
        )
    if raw.get("style") not in _ROOT_KIND_STYLES:
        raise CatalogError(
            f"loading catalog {path}: `root_kind` is read on a "
            f"{', '.join(_ROOT_KIND_STYLES)} catalog only, not `{raw.get('style')}`"
        )
    if "protocol" in raw or "direction" in raw:
        raise CatalogError(
            f"loading catalog {path}: a `root_kind: {declared}` catalog derives no endpoint, so "
            f"it declares no `protocol` or `direction`"
        )
    return str(declared)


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


def _arg_index(value: Any, where: str) -> int:
    """`argN` as `N`, refused otherwise."""
    if isinstance(value, str) and re.fullmatch(r"arg\d+", value):
        return int(value[3:])
    raise CatalogError(f"{where}: an argument is written `argN`, got {value!r}")
