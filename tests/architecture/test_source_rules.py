"""ARCHITECTURE §10's rules about what a file *says*.

The import contracts in `pyproject.toml` cover the rules about what a file
*imports*. These four cannot be expressed that way: a protocol name in a query
and a Kotlin flag in the resolver are both perfectly legal imports.

Every exception below is written down with its reason. A rule quietly loosened
until it passes is worse than no rule, because it still reads as enforcement.
"""

import ast
from collections.abc import Iterator
from functools import cache

import pytest
import yaml
from rules import SRC, offenders, python_files, sql_files, yaml_files

FRAMEWORKS = {
    "spring",
    "micronaut",
    "quarkus",
    "feign",
    "retrofit",
    "jackson",
    "hibernate",
    "dropwizard",
    "vertx",
    "ktor",
    "jersey",
    "resteasy",
    "django",
    "fastapi",
    "flask",
    "akka",
    "pekko",
}
# Every member of `domain.closed_sets.Protocol`, spelled out rather than read off the
# enum: the rule below is about NAMES appearing in `storage/`, and a rule that imported
# the set it polices could never catch a member the enum gained and the rule forgot. What
# catches that instead is `test_the_protocol_set_policed_here_is_the_whole_set`, which
# compares the two — `pulsar` and `rsocket` had been missing since they were added, and
# were the only protocol names `storage/` was free to mention.
PROTOCOLS = {
    "http",
    "kafka",
    "jms",
    "grpc",
    "soap",
    "graphql",
    "amqp",
    "sqs",
    "pubsub",
    "websocket",
    "sse",
    "pulsar",
    "rsocket",
    "temporal",
    "eventbus",
    "actor",
    "in_process",
}
LANGUAGES = {"java", "kotlin", "golang", "rust", "typescript", "javascript", "swift", "scala"}
JVM_NAMES = {"jvm", "java", "kotlin", "bytecode", "asm", "classfile", "classpath"}


def test_no_framework_is_named_anywhere_in_code():
    """The claim the whole design rests on: framework knowledge is catalog
    data, never code (D02). Catalogs are excluded because naming frameworks is
    exactly what they are for — the rule is about the engines that read them."""
    assert offenders(python_files() + sql_files(), FRAMEWORKS) == {}


def test_no_catalog_word_or_table_starts_with_message():
    """Spec 2026-11-05 (ruling A): in-process dispatch is one general mechanism, not
    messaging — messaging names an address a broker routes on and keeps its endpoint rows.
    The words built first for actors (`message_handlers`, `message_sends`,
    `message_class_via`) read as messaging and named one framework's idea, so no catalog
    key and no graph table may start with `message_`. Keys are read through
    `yaml.safe_load`, so a comment is free to say why."""
    offending = [
        f"{path.relative_to(SRC)}: {key}"
        for path in yaml_files("catalogs")
        for key in _keys(yaml.safe_load(path.read_text(encoding="utf-8")))
        if key.startswith("message_")
    ]
    schema = (SRC / "storage" / "duckdb" / "schema.sql").read_text(encoding="utf-8")
    offending += [
        f"schema.sql: {line.strip()}"
        for line in schema.splitlines()
        if line.upper().startswith("CREATE TABLE")
        and line.split()[-2 if line.rstrip().endswith("(") else -1].lower().startswith("message_")
    ]
    offending += [
        f"{path.relative_to(SRC)}: {path.name}"
        for path in sql_files("storage")
        if "message_" in path.name
    ]

    assert offending == []


def _keys(node: object) -> Iterator[str]:
    """Every mapping key anywhere in a loaded YAML document."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from _keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from _keys(value)


def test_catalogs_use_one_fqn_notation():
    """2E-prep design §1c: every annotation fqn in every catalog is dotted
    (`org.springframework.web.bind.annotation.RequestBody`), never the SCIP
    symbol form the fact stream uses (`org/springframework/.../RequestBody#`).
    `catalog_symbol` (`shapes/rooting.py`) is the one seam that converts
    between the two notations; a `#` surviving into a catalog value is that
    seam skipped, not applied. Values are read through `yaml.safe_load`,
    never a raw-text scan, because a YAML comment legitimately starts with
    `#` and must not trip this rule."""
    offending = []
    for path in yaml_files("catalogs"):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        for value in _string_values(document):
            if "#" in value:
                offending.append(f"{path.relative_to(SRC)}: {value}")

    assert offending == []


def test_storage_names_no_framework_language_or_protocol():
    """§10 storage ignorance. `storage/` knows SQL and D01. A protocol name
    reaching a query means a catalog's value has been baked into the engine,
    and the next protocol needs a code change instead of a YAML file."""
    files = python_files("storage") + sql_files("storage")
    assert offenders(files, FRAMEWORKS | PROTOCOLS | LANGUAGES) == {}


def test_the_protocol_set_policed_here_is_the_whole_set():
    """The rule above is only as wide as its list, and the list is hand-written — so a
    protocol added to `Protocol` and not added here is a name `storage/` may mention with
    nothing objecting. That is not hypothetical: `pulsar`, `rsocket`, `temporal` and
    `eventbus` were each added to the enum in their own wave, and the first two were still
    missing here two waves later. This compares the two sets, so the next member fails a
    test instead of quietly widening what `storage/` may say."""
    from sextant.domain.closed_sets import Protocol

    assert PROTOCOLS == {member.value for member in Protocol}


# The one statement whose rows carry a value nothing downstream will ever mask.
_METADATA_INSERT = "endpoint_metadata_insert"
_FLUENT = "application/resolve/engines/fluent/"


@cache
def _parsed(text: str) -> ast.Module:
    return ast.parse(text)


@cache
def _calls_the_insert(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call)
        and any(
            isinstance(argument, ast.Constant) and argument.value == _METADATA_INSERT
            for argument in node.args
        )
        for node in ast.walk(tree)
    )


def _builds_a_redactor(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Attribute) and node.attr == "from_rules" for node in ast.walk(tree)
    )


def _row_values(tree: ast.AST) -> list[ast.expr]:
    """The `value` of each metadata row a module builds: a dict literal with a `requirement`
    (a column no call argument has), or a copy that replaces the value (`{**row, "value": x}`;
    one that writes a `kind` too is a D00 §5 argument)."""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        written = {key.value: value for key, value in zip(node.keys, node.values) if _is_text(key)}
        copies = None in node.keys and "kind" not in written
        if "value" in written and ("requirement" in written or copies):
            found.append(written["value"])
    return found


def _is_text(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _is_none(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) and value.value is None


def _is_masked(value: ast.expr) -> bool:
    """Whether every arm of `value` is None, the mask, or what the redactor hands back."""
    if isinstance(value, ast.IfExp):
        return _is_masked(value.body) and _is_masked(value.orelse)
    return (
        _is_none(value)
        or (isinstance(value, ast.Name) and value.id == "REDACTED")
        or (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr == "redact_value"
        )
    )


def _unmasked_origins(sources: dict[str, str]) -> list[str]:
    """What breaks the rule below, over `sources` (each module's text by its path in `SRC`)."""
    trees = {path: _parsed(text) for path, text in sources.items()}
    found = []
    for path, tree in trees.items():
        if not _calls_the_insert(tree) or _builds_a_redactor(tree):
            continue
        if path == f"{_FLUENT}engine.py":
            masks = trees[f"{_FLUENT}side_rows.py"]
            if not _builds_a_redactor(masks) or not _row_values(masks):
                found.append(f"{path}: side_rows.py builds no redactor, or no row")
            found += [
                f"{path}: {built} builds a row with an unmasked value: {ast.unparse(value)}"
                for built, other in trees.items()
                if built.startswith(_FLUENT)
                for value in _row_values(other)
                if not _is_masked(value)
            ]
        elif path == f"{_FLUENT}entry_points.py":
            values = _row_values(tree)
            if not values or not all(map(_is_none, values)):
                found.append(f"{path}: its rows have a value: {[*map(ast.unparse, values)]}")
        else:
            found.append(f"{path}: no redactor")
    return found


def _module_sources() -> dict[str, str]:
    return {
        path.relative_to(SRC).as_posix(): path.read_text(encoding="utf-8")
        for path in python_files()
    }


def test_every_origin_writing_endpoint_metadata_holds_a_redactor():
    """`schema.sql`'s `value` column, `insert_endpoint_metadata.sql`'s header and
    `export_queries.py`'s export map all state one invariant: a metadata value is masked AT THE
    ORIGIN, because nothing downstream masks one and the table is exported whole. Three
    passes write that table, and nothing tied the invariant to any of them — two of the
    three were writing values in the clear into a bundle, for waves, with every document
    saying they could not be.

    So the rule is stated where it can be checked: a module that reaches
    `endpoint_metadata_insert` builds a `Redactor`. It does not check that the redactor is
    USED on the right column, but it does mean a fourth origin cannot be written without
    meeting this, which is how the first two got in.

    Two modules insert with no redactor of their own, each named in `_unmasked_origins` and
    held to what makes it safe. `fluent/engine.py` inserts the rows its package builds:
    `side_rows.py` builds a redactor and masks the value, and no module of the package builds
    a row with an unmasked one. `fluent/entry_points.py` writes rows whose value is the
    constant None. An engine package is not exempt as a whole: a module added to one meets
    the rule as any other does.

    **A STRONGER rule exists and this is not it**, which is worth stating plainly because
    an earlier draft of this docstring claimed no source rule could go further. One can:
    pin the `value` entry of the row dict itself — every dict literal in these modules
    carrying the row's key set must have its `value` expression mention `redact_value` or
    `REDACTED`. Measured 2026-09-22, that rule passes on all three origins as they stand
    and flags the pre-fix `request_requirements.py`, so it would have caught this bug by
    the column rather than by the import. It is not adopted here because it is keyed to
    an incidental code SHAPE — the three origins happen to build a dict literal in one
    place, and a row assembled incrementally or spread with `**` would satisfy it
    vacuously. That defeat is itself detectable (the module would match no row dict at
    all), so the stronger rule is a real option, deliberately declined rather than
    unavailable. The limitation is recorded here so the next reader weighs it instead of
    rediscovering it.

    Structural rather than textual: the docstrings of these modules name the statement
    while explaining the invariant, and a rule that fired on its own rationale would be
    deleted (`rules.py`'s own note)."""
    missing = _unmasked_origins(_module_sources())

    assert missing == [], f"origins writing {_METADATA_INSERT} unmasked: {missing}"


_RAW_INSERT = """
def run(workspace, value):
    workspace.derive("endpoint_metadata_insert", rows=[{"kind": "header", "value": value}])
"""


@pytest.mark.parametrize(
    ("path", "find", "replace", "offender"),
    [
        (
            f"{_FLUENT}side_rows.py",
            "Redactor.from_rules()",
            "None",
            f"{_FLUENT}engine.py: side_rows.py builds no redactor, or no row",
        ),
        (
            f"{_FLUENT}side_rows.py",
            "_REDACTOR.redact_value(name, literal)",
            "literal",
            f"{_FLUENT}engine.py: {_FLUENT}side_rows.py builds a row with an unmasked value",
        ),
        (
            f"{_FLUENT}side_rows.py",
            '{**row, "caller"',
            '{**row, "value": text, "caller"',
            f"{_FLUENT}engine.py: {_FLUENT}side_rows.py builds a row with an unmasked value",
        ),
        (
            f"{_FLUENT}parameters.py",
            '"value": None',
            '"value": name',
            f"{_FLUENT}engine.py: {_FLUENT}parameters.py builds a row with an unmasked value",
        ),
        (
            f"{_FLUENT}entry_points.py",
            '"value": None',
            '"value": name',
            f"{_FLUENT}entry_points.py: its rows have a value",
        ),
        (f"{_FLUENT}zz.py", "", _RAW_INSERT, f"{_FLUENT}zz.py: no redactor"),
        (
            "application/resolve/engines/zz.py",
            "",
            _RAW_INSERT,
            "application/resolve/engines/zz.py: no redactor",
        ),
    ],
)
def test_an_unmasked_metadata_value_is_an_offender(
    path: str, find: str, replace: str, offender: str
):
    """The near-misses of the rule above, each one edit away from the source as it is; a path
    with no module yet is a new one."""
    sources = _module_sources()
    assert sources.get(path, "").count(find) == 1
    sources[path] = sources.get(path, "").replace(find, replace)

    assert [one for one in _unmasked_origins(sources) if one.startswith(offender)] != []


def test_jvm_names_stay_in_the_jvm_extractor():
    """§10 language confinement.

    Three exceptions, all deliberate. The composition root names concrete
    adapters — that is what a composition root is for, and hiding it would only
    move the coupling. `domain/facts.py` calls a field `classpath`, which is
    a JVM name for a language-neutral idea: the ordered set of places symbols
    were read from, with a tier each. Renaming it is a D00 schema change, so it
    is recorded here rather than waved through. And `ingress/detect/gradle_model.py`
    reads the SAME word off Gradle's own init-script JSON (2M design §1's
    pinned schema: `"classpath": [{"path","group?","name?","version?"}]`) —
    the wire key is Gradle's own name for the identical language-neutral idea,
    not a JVM implementation detail leaking out of the extractor, so it is
    recorded here for the same reason rather than smuggled past the check.

    `ingress/detect/maven_model.py` joins them on the same standard (W3b): it reads
    the property key `java.version` because that is what MAVEN calls the
    setting, and Spring Boot's parent pom sets that one and nothing else. It is
    a wire key, not a language branch — the detector's behaviour does not vary
    by language, and `maven.py` goes out of its way to say so ("this detector is
    keyed by build system, so it has no business naming one"). Dropping the key
    instead was measured and rejected: the commonest Boot module in the estate
    would then report no declared release at all, and multi-release selection
    would fall back to the class-file major — a worse answer than the pom
    actually states.

    Since 2026-10-21 the Maven detector carries `classpath`, in three files, for the
    reason Gradle's entry does: it is the build tool's own word for the same language-neutral
    idea, the places symbols were read from. `maven_run.py` starts
    `dependency:build-classpath`, the name of MAVEN's goal; `maven_classpath.py`
    reads the file that goal writes; and `maven.py` calls the two and passes on
    the reason there is no such file (`classpath_reason`). `gradle_parts.py`
    writes the key `gradle_model.py` reads: a project Gradle gave no record for
    gets an empty `"classpath"`.

    `api/analysis.py` is the composition-root exception (2N Task 5, §5b): the
    reactor-walk/scan composition that used to live inline in `cli/app.py`'s
    own command bodies — the one place allowed to name
    `AsmScanner`/`JvmGeneratedNaming` directly — moved into `sextant.api`,
    whose `analysis.py` is now the ONLY place that does; `cli` itself dropped
    out of this exception (2N Task 6) once `cli/resources.py` — the last file under it
    that named JVM things — was retired in favor of `sextant.resources`
    (below). The exact filename, not a bare `"api"` prefix (fix round 1,
    MINOR-8): a prefix would silently exempt any future `api_*` module too,
    which is not this exception's claim. `resources.py` (top-level) is
    `sextant.resources`, the one real implementation now (2N Task 6 retired
    `cli/resources.py`'s delegating copy entirely); it carries the same
    `extractor-jvm` path segment/prose that made the file need an exception
    before, and after.
    """
    allowed = {"ingress/extract/jvm", "api/analysis.py", "resources.py"}
    files = [
        path
        for path in python_files() + sql_files()
        if not any(str(path.relative_to(SRC)).startswith(prefix) for prefix in allowed)
    ]

    # A MAPPING, not a file set plus a blanket name check: each recorded file
    # is pinned to the exact name it may carry, so a file allowed `classpath`
    # cannot start carrying `java` without this failing.
    known_leak = {
        # `classpath` as above. `jvm` is a value of `ModuleFact.lookup`, the name of the
        # lookup rule the JVM uses. The user approved the value in the Python reader
        # spec (2026-11-06 §3b), so it is a wire value and not a language branch.
        "domain/facts.py": {"classpath", "jvm"},
        "ingress/detect/gradle_model.py": {"classpath"},
        "ingress/detect/gradle_parts.py": {"classpath"},
        "ingress/detect/maven.py": {"classpath"},
        "ingress/detect/maven_classpath.py": {"classpath"},
        "ingress/detect/maven_model.py": {"java"},
        "ingress/detect/maven_run.py": {"classpath"},
        # The platform's root type, where every method lookup ends (JVMS 5.4.3.3). Its name
        # is a wire name, like `java.version`; it is not a language branch. `jvm` is the
        # name of one of the two lookup rules (`ModuleFact.lookup`, spec 2026-11-06 §3b):
        # the JVM's order and the `c3` rule, Python's method resolution order, are two
        # named rules because the languages differ (DR-6), and `Dispatch.lookup_order`
        # branches on the rule's name, never on a language.
        # `call_rules.py` is the one place that names the rule (`lookup_of`, `rules_of`).
        "application/resolve/base/call_rules.py": {"jvm"},
        "application/resolve/base/dispatch.py": {"java", "jvm"},
    }

    found = offenders(files, JVM_NAMES)
    assert {str(path): hits for path, hits in found.items()} == known_leak, found


def test_a_language_extension_namespace_is_read_only_by_its_own_adapter():
    """§10 extension namespace. `ext.<lang>` is the pressure valve that keeps
    D00's closed sets closed, and it only works while one adapter owns each
    namespace — a resolver reading `ext.kotlin` puts language knowledge back in
    the language-blind half. Nothing reads one yet; this guards the first."""
    namespaces = {f"ext_{language}" for language in LANGUAGES | {"jvm"}}
    files = [
        path
        for path in python_files()
        if not str(path.relative_to(SRC)).startswith("ingress/extract")
    ]

    assert offenders(files, namespaces) == {}


def test_ports_hold_only_contracts():
    """A port that grows behaviour stops being a seam. Protocols, frozen
    dataclasses and errors are contracts; so is a do-nothing implementation
    such as `NullProgress`, which exists precisely so a caller needs no
    special case. Anything with a real method body belongs in an adapter."""
    offending = []
    for path in python_files("application/ports"):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef) and not _is_contract(node):
                offending.append(f"{path.relative_to(SRC)}::{node.name}")

    assert offending == []


def test_closed_sets_are_defined_only_where_the_schema_defines_them():
    """NFR-5. Widening a closed set is a schema change requiring
    re-extraction, so a second definition elsewhere is a set widened by
    accident — and the accident is invisible until two runs disagree."""
    defined = []
    for path in python_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef) and any(
                isinstance(base, ast.Name) and base.id in {"Enum", "StrEnum", "IntEnum"}
                for base in node.bases
            ):
                defined.append(str(path.relative_to(SRC)))

    assert set(defined) == {"domain/closed_sets.py"}


def test_application_reads_no_files():
    """Item 2's rule, encoded so it cannot come back. `application` orchestrates
    and derives; every I/O concern reaches it through a port. The catalog loader
    was the one exception, and it hid the fact that D02 §6's second catalog
    source could not be expressed at all."""
    io_calls = {
        "open",
        "read_text",
        "write_text",
        "read_bytes",
        "write_bytes",
        "glob",
        "rglob",
        "iterdir",
        "mkdir",
        "unlink",
    }
    io_modules = {"yaml", "subprocess", "shutil", "os"}

    found: dict[str, set[str]] = {}
    for path in python_files("application"):
        hits = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and node.attr in io_calls:
                hits.add(node.attr)
            elif isinstance(node, ast.Name) and node.id in io_calls:
                hits.add(node.id)
            elif isinstance(node, ast.alias) and node.name.split(".")[0] in io_modules:
                hits.add(node.name)
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.split(".")[0] in io_modules
            ):
                hits.add(node.module)
        if hits:
            found[str(path.relative_to(SRC))] = hits

    assert found == {}


def _string_values(node: object) -> Iterator[str]:
    """Every string leaf in a parsed YAML document, walked recursively —
    the values a catalog author writes, as opposed to the comments beside
    them, which `yaml.safe_load` already discards."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _string_values(value)
    elif isinstance(node, list):
        for item in node:
            yield from _string_values(item)


def _is_contract(node: ast.ClassDef) -> bool:
    protocol = any(isinstance(base, ast.Name) and base.id == "Protocol" for base in node.bases)
    error = any(
        isinstance(base, ast.Name) and base.id.endswith(("Error", "Exception"))
        for base in node.bases
    )
    dataclass = any(
        isinstance(decorator, ast.Call) and getattr(decorator.func, "id", "") == "dataclass"
        for decorator in node.decorator_list
    )
    return protocol or error or dataclass or _does_nothing(node)


def _does_nothing(node: ast.ClassDef) -> bool:
    """Every method body is `...` or `pass` — a null object, not behaviour."""
    methods = [child for child in node.body if isinstance(child, ast.FunctionDef)]
    return bool(methods) and all(
        all(
            isinstance(statement, ast.Pass)
            or (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
            for statement in method.body
        )
        for method in methods
    )
