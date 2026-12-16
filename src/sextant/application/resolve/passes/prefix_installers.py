"""Reads the prefixes a module installs per controller package."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.effective_calls import effective_call_sites
from sextant.application.resolve.base.value_index import LITERAL, STRING, Answer, ValueIndex
from sextant.application.resolve.values import cached_value_index, resolve_positions
from sextant.domain.paths import is_path_shaped
from sextant.domain.symbols import bare_descriptor, dotted_package, names_a_type, owner_of

# The argument-grammar kind a lambda is spelled with (D00 §5), and the two labels §4 resolves
# its pair of values under.
_LAMBDA = "lambda"
# A slot holding a method PARAMETER, and one naming a class literal (D00 §5's argument
# grammar) — the two kinds §4's joins read off a slot rather than resolve through the walk.
_PARAMETER_KIND = "parameter"
_CLASS_KIND = "class"
_PREFIX = "prefix"
_PATTERN = "pattern"
# The Ant wildcard that spans SEGMENTS, as against the one that spans characters.
_ANY_SEGMENTS = "**"


# ---------------------------------------------------------------------------
# §4: the prefix a module INSTALLS, per controller package
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Installed:
    """One entry of an installed prefix map, read off the code that declares it.

    `prefix` is the address prefix, `pattern` the Ant pattern over package names it applies
    to, and `annotation` the annotation the predicate requires the handler's class to carry
    — all three from the declaration, none of them assumed.
    """

    prefix: str
    pattern: str
    annotation: str


def installed_prefixes(
    workspace: Workspace,
    entry: dict[str, Any],
    not_hand_offs: Sequence[str] = (),
    hand_off_effects: Sequence[Mapping[str, Any]] = (),
    bean_models: Mapping[str, Mapping[str, Any]] | None = None,
    value_annotations: Sequence[str] = (),
    returns_arguments: Sequence[Mapping[str, Any]] = (),
) -> tuple[Installed, ...]:
    """Every entry the module declares in code, measured.

    The shape, off `yudao-spring-boot-starter-web`'s facts rather than assumed:

        mapping.setPathPrefixes(prefixes);                      // 1. the installer
        pathPrefixes.put(api.getPrefix(),                       // 2. an entry, 3. the prefix
                clazz -> clazz.isAnnotationPresent(RestController.class)   // 6. the gate
                        && matcher.match(api.getController(),   // 4. the pattern
                                clazz.getPackage().getName()));            // 5. about a PACKAGE

    **Three independent tests, and each of them answers a question the others cannot.**

    1. **Which map.** An entry counts only where the map it writes into is the map an
       installer receives, compared by the object's ORIGIN (`_origins`) rather than by its
       static type or its method. Without this, a module that installs prefixes anywhere has
       EVERY package-keyed predicate map in it read as a prefix declaration — measured on a
       probe: an unrelated `categories.put("AUDIT", clazz -> matcher.match("**.controller.
       audit.**", clazz.getPackage().getName()))` published `GET /AUDIT/audit-logs/{id}` at
       `resolved`, an address the app does not serve.
    2. **That the predicate is about a package** (`_matches_a_package`): `match`'s second
       argument comes from `Package#getName` on `Class#getPackage`. A module has other
       `match` calls, and this is what tells a prefix rule from a request-path test.
    3. **Which classes the predicate admits** (`_required_annotation`): the framework asks
       the predicate only about the handlers that mapping serves, and the predicate itself
       asks for an annotation. A declaration that tests no annotation contributes nothing,
       because "every class this mapping serves" is not a set these facts can name.
    """
    sites = effective_call_sites(workspace)
    installers = _installer_sites(workspace, sites, entry["installer"])
    if not installers:
        return ()
    index = cached_value_index(
        workspace,
        not_hand_offs,
        hand_off_effects,
        bean_models,
        value_annotations,
        returns_arguments=returns_arguments,
    )
    # WHICH MAP carries prefixes: the origin of every installer's argument 0.
    carries: set[tuple[str, int]] = set()
    for site in installers:
        arguments = site["arguments"] or []
        if arguments:
            carries |= _origins(index, str(site["caller"]), arguments[0], frozenset())
    if not carries:
        return ()

    bodies: dict[str, list[dict[str, Any]]] = {}
    for site in sites:
        bodies.setdefault(bare_descriptor(str(site["caller"])), []).append(site)

    found: list[Installed] = []
    for site in sites:
        if not _declares(site, entry["entry"]):
            continue
        arguments = site["arguments"] or []
        if len(arguments) < 2 or not isinstance(arguments[1], dict):
            continue
        body = arguments[1].get("symbol") if arguments[1].get("kind") == _LAMBDA else None
        if not isinstance(body, str):
            continue
        if not (_receiver_origins(index, site) & carries):
            continue
        lambda_body = bodies.get(body, [])
        for matcher in lambda_body:
            about = _matches_a_package(index, matcher, entry)
            if about is None:
                continue
            annotation = _required_annotation(lambda_body, about, entry)
            if annotation is None:
                continue
            found.extend(
                Installed(prefix=prefix, pattern=pattern, annotation=annotation)
                for prefix, pattern in _paired(workspace, index, site, matcher)
            )
    return tuple(dict.fromkeys(found))


def _installer_sites(
    workspace: Workspace, sites: list[dict[str, Any]], declared: dict[str, Any]
) -> list[dict[str, Any]]:
    """The calls that INSTALL a prefix map — the gate, and nothing is read without one.

    An exact owner, or a SUBCLASS of one: `class MyMapping extends
    RequestMappingHandlerMapping` is an ordinary Spring customisation, javac emits
    `invokevirtual MyMapping.setPathPrefixes`, and an exact-owner gate reads such a module as
    installing nothing — measured on a probe, where the admin controller then published its
    unprefixed path. The hierarchy is the module's own (`dispatch_of`'s `subtypes`, which
    `routing_conflicts` already reads for the same question), and it is built only when a
    call NAMES the method, so a module with no such call pays nothing for it.
    """
    # A call whose owner the facts leave to the resolver (D00 §5) names no owner to match.
    named = [
        site
        for site in sites
        if str(site["name"]) == declared["name"] and site["owner"] is not None
    ]
    if not named:
        return []
    owners = frozenset(declared["owners"])
    found = [site for site in named if str(site["owner"]) in owners]
    if len(found) == len(named):
        return found
    subtypes = workspace.once(dispatch_of).subtypes
    descendants = frozenset(
        descendant for owner in owners for descendant in subtypes.get(owner, ())
    )
    return [
        site
        for site in named
        if str(site["owner"]) in owners or bare_descriptor(str(site["owner"])) in descendants
    ]


def _origins(
    index: ValueIndex, method: str, argument: Any, seen: frozenset[tuple[str, int]]
) -> frozenset[tuple[str, int]]:
    """WHERE the object a slot holds came from, as `(method, value id)` — the test that
    answers "is this the same map?".

    Object identity is not something the value walk answers: it resolves what a value IS,
    and two maps are two objects holding the same nothing. So this walks the object BACKWARD
    to the frame it was created in and compares that:

    * a value a callee RETURNED is followed into the callee's own returned value — this is
      what makes `ruoyi` work, where the installer's argument is
      `buildPathPrefixes()`'s return and the `put` happens one frame deeper still;
    * a PARAMETER is followed to each caller's argument at that position, which is the other
      half of the same case — `putPathPrefix(pathPrefixes, …)` receives the map;
    * anything else is terminal, and the frame plus the value id IS the identity. A `new
      LinkedHashMap()` carries no producer edge at all (the value is the `new`, the call is
      the `<init>` made on it), which is why this is keyed on the value rather than on the
      call that made it.

    `seen` stops a cycle. The answer is a SET because a map can arrive from several callers,
    and an entry counts where any origin is shared with an installer — a map reaching the
    installer down one path and the `put` down another is still one map.
    """
    if not isinstance(argument, dict):
        return frozenset()
    source = argument.get("source")
    if source is not None:
        return _from_value(index, method, int(str(source)), seen)
    if argument.get("kind") == _PARAMETER_KIND and argument.get("value") is not None:
        return _from_parameter(index, method, int(str(argument["value"])), seen)
    return frozenset()


def _from_value(
    index: ValueIndex, method: str, value: int, seen: frozenset[tuple[str, int]]
) -> frozenset[tuple[str, int]]:
    here = (method, value)
    if here in seen:
        return frozenset()
    seen = seen | {here}
    found: set[tuple[str, int]] = set()
    for _, callee in index.returns.get(here, ()):
        for _, returned in index.returned_values.get(callee, ()):
            found |= _origins(index, callee, returned, seen)
    # A value nothing deeper explains is its own origin: the frame it lives in and the id the
    # extractor gave it. Two `put`s on one local map agree here; two maps never do.
    return frozenset(found) or frozenset({here})


def _from_parameter(
    index: ValueIndex, method: str, position: int, seen: frozenset[tuple[str, int]]
) -> frozenset[tuple[str, int]]:
    found: set[tuple[str, int]] = set()
    for caller, ordinal, argument in index.callers.get((method, position), ()):
        site = index.sites.get((caller, ordinal))
        arguments = (site or {}).get("arguments") or []
        if 0 <= argument < len(arguments):
            # The walk's own convention (`Parameters.parameter`): parameter N is the argument the
            # binding names at the site that bound it.
            found |= _origins(index, caller, arguments[argument], seen)
    return frozenset(found)


def _receiver_origins(index: ValueIndex, site: dict[str, Any]) -> frozenset[tuple[str, int]]:
    """The origin of the object a call was made ON — the map a `put` writes into."""
    receiver = site.get("receiver")
    caller = str(site["caller"])
    if receiver is not None:
        return _from_value(index, caller, int(str(receiver)), frozenset())
    position = site.get("receiver_parameter")
    if position is not None:
        return _from_parameter(index, caller, int(str(position)), frozenset())
    return frozenset()


def _paired(
    workspace: Workspace,
    index: ValueIndex,
    entry_site: dict[str, Any],
    matcher_site: dict[str, Any],
) -> list[tuple[str, str]]:
    """The prefix and the pattern, paired BY PATH rather than by site.

    **Pairing by site is not enough, and this is the measurement that says so.** `ruoyi`'s
    declaration has ONE `put` site, called twice from `buildPathPrefixes` with two different
    `Api` objects, so the prefix resolves to `/admin-api` AND `/app-api` and the pattern to
    `**.controller.admin.**` AND `**.controller.app.**`. Four pairings exist and two of them
    would publish a wrong address at `resolved`.

    `resolve_positions` refuses those two: both values leave through the same context — the
    two `new Api(…)` sites in `WebProperties#<init>`, reached through the walk's sixth edge —
    and a pair that chose differently there is incoherent. Measured 2026-10-18: the crossed
    pairs are refused, the two true ones survive.

    A pair is kept only when both answers are string literals AND the prefix is path-shaped.
    `prefixes.put("${api.ops-prefix}", …)` is a real spelling — `getPathPrefix` passes the key
    through `embeddedValueResolver.resolveStringValue` before using it (`javap -c`, 5.3.39 and
    7.0.9 byte-identical) — and publishing the placeholder verbatim put `${api.ops-prefix}/
    ops/{id}` in `endpoints` and in `roots` on a probe. A prefix nobody has resolved is
    refused here rather than published; what Spring would resolve it to is `resolved_config`'s
    question, and no corpus has asked it yet.
    """
    pairs: list[tuple[str, str]] = []
    for answers in resolve_positions(
        workspace, {_PREFIX: (entry_site, 0), _PATTERN: (matcher_site, 0)}, index
    ):
        prefix, pattern = _text(answers.get(_PREFIX)), _text(answers.get(_PATTERN))
        if prefix and pattern and is_path_shaped(prefix):
            pairs.append((prefix, pattern))
    return pairs


def _text(answer: Answer | None) -> str | None:
    """The string an answer states, or None for everything else — an unresolved reason, an
    expression carrying a hole, a number, or one branch of several literals (`narrowed`,
    ruling 7: a prefix table holds the prefix, and "one of these" is not one)."""
    if answer is None or answer.kind != LITERAL or answer.literal_kind != STRING:
        return None
    if answer.narrowed:
        return None
    value = str(answer.value).strip()
    return value or None


def _declares(site: dict[str, Any], declared: dict[str, Any]) -> bool:
    """Whether `site` calls the `{owners, name}` the model names.

    An entry declaring NO owner matches on the method name alone, which is the loader's third
    case and the one `entry` uses: `put` against whatever type the map variable was declared
    as. Every other symbol in the model names its owner and is matched on both.
    """
    if str(site["name"]) != declared["name"]:
        return False
    return not declared["owners"] or (
        site["owner"] is not None and str(site["owner"]) in declared["owners"]
    )


def _matches_a_package(
    index: ValueIndex, site: dict[str, Any], entry: dict[str, Any]
) -> int | None:
    """WHICH PARAMETER of the lambda `site` matches a package name against, or None.

    Read through `produced_by`: the argument names the value it came from, that value's
    producer must be `Package#getName`, and the receiver that call was made on must itself
    come from `Class#getPackage`. Two hops, both of them facts, and neither of them the
    walk — the walk answers what a value IS, and the question here is where it came FROM.

    The parameter is returned rather than a bare yes, because the OTHER conjunct must be
    about the same class: a predicate that matches one class's package while testing another
    class's annotations is not the shape this reads (`_required_annotation`).
    """
    if not _declares(site, entry["matcher"]):
        return None
    arguments = site["arguments"] or []
    if len(arguments) < 2 or not isinstance(arguments[1], dict):
        return None
    caller = str(site["caller"])
    for named in _produced_by(index, caller, arguments[1].get("source"), entry["package_name"]):
        for inner in _produced_by(index, caller, named.get("receiver"), entry["package_of"]):
            about = inner.get("receiver_parameter")
            if about is not None:
                return int(str(about))
    return None


def _required_annotation(
    body: list[dict[str, Any]], about: int, entry: dict[str, Any]
) -> str | None:
    """The annotation the predicate requires of the class at parameter `about`, or None.

    `clazz.isAnnotationPresent(RestController.class)` is the conjunct that says WHICH rows
    the mapping this prefix is installed on actually serves. Reading the package match alone
    prefixed a functional-routing row on a probe — `RouterFunctions.route(GET("/fn/items"))`
    in a class that happened to sit in a prefixed package — and `RouterFunctionMapping` has
    no `pathPrefixes` field at all (`javap`, spring-webmvc 7.0.9), so the published address
    was one the app does not serve.

    A declaration that tests NO annotation contributes nothing: what it means is "every
    handler this mapping serves", and which rows those are is not a question these facts
    answer without naming a framework. That is an under-report with a boundary stated in
    COVERAGE, which is the side of the line this repository stays on.
    """
    for site in body:
        if not _declares(site, entry["annotation_test"]):
            continue
        if site.get("receiver_parameter") is None or int(str(site["receiver_parameter"])) != about:
            # A test about some OTHER class says nothing about the one being matched.
            continue
        arguments = site["arguments"] or []
        named = arguments[0] if arguments and isinstance(arguments[0], dict) else {}
        if named.get("kind") == _CLASS_KIND and isinstance(named.get("symbol"), str):
            return bare_descriptor(str(named["symbol"]))
    return None


def _produced_by(
    index: ValueIndex, caller: str, value: Any, declared: dict[str, Any]
) -> list[dict[str, Any]]:
    """The call sites in `caller` that produced `value` AND call `declared`."""
    if value is None:
        return []
    found = []
    for ordinal in index.producers.get((caller, int(str(value))), ()):
        site = index.sites.get((caller, ordinal))
        if site is not None and _declares(dict(site), declared):
            found.append(dict(site))
    return found


def for_handler(
    handler: Any, installed: tuple[Installed, ...], annotated: dict[str, frozenset[str]]
) -> str:
    """The installed prefix a row's HANDLER CLASS takes, or `""`.

    Both halves of the declaration are asked, because the framework asks both: the class
    carries the annotation the predicate tests, and its package matches the pattern. A
    handler whose class does neither takes nothing, which is the common case in a module
    that prefixes one package family — Actuator's own handlers, a framework error controller,
    a functional route.

    A package that SEVERAL prefixes claim takes nothing either: the framework applies the
    first entry of a `LinkedHashMap` and the facts do not record that order, so a prefix is
    refused rather than chosen — `agreed`'s rule one source over.
    """
    if not installed or not isinstance(handler, str):
        return ""
    package = dotted_package(handler)
    if package is None:
        return ""
    owner = owner_of(bare_descriptor(handler))
    carries = annotated.get(owner, frozenset()) if owner is not None else frozenset()
    matched = {
        one.prefix
        for one in installed
        if one.annotation in carries and _ant_matches(one.pattern, package)
    }
    return matched.pop() if len(matched) == 1 else ""


def annotated_types(workspace: Workspace) -> dict[str, frozenset[str]]:
    """`bare type -> the annotations it carries ITSELF`, which is what
    `Class#isAnnotationPresent` answers.

    Its own, not a hierarchy or meta-annotation search, and that is mirroring rather than
    laziness: `isAnnotationPresent` reads the class's own declared annotations (plus
    `@Inherited` ones, which `@RestController` and `@Controller` are not), so a
    `@MyRestController` composed from `@RestController` answers FALSE in Spring too. A
    composed read here would prefix rows the framework leaves alone.
    """
    carried: dict[str, set[str]] = {}
    for row in workspace.query("annotations"):
        target = bare_descriptor(str(row["target"]))
        if names_a_type(target):
            carried.setdefault(target, set()).add(bare_descriptor(str(row["annotation"])))
    return {target: frozenset(found) for target, found in carried.items()}


# ---------------------------------------------------------------------------
# Ant matching over a PACKAGE name, `.` as the separator
# ---------------------------------------------------------------------------
#
# Spring reads these patterns with `new AntPathMatcher(".")` — the author's own code above —
# so the separator is the dot and a segment is a package component. `**` is zero or more
# segments, `*` is zero or more characters within one, `?` is exactly one character.
#
# Implemented rather than approximated by a prefix test, because the approximation is wrong
# in a way that publishes wrong addresses: `**.controller.admin.**` must NOT match
# `com.acme.controller.administration.user`, and a `startswith` on the literal part does.
#
# Checked against the real thing: a differential harness ran 14.4 MILLION pattern/name pairs
# against `AntPathMatcher(".")` out of `spring-core-7.0.9.jar` with ZERO disagreements over
# every shape a package name can take. The only divergences found need something a package
# name cannot contain — a `{…}` URI template (where this is strictly narrower), an empty
# segment, a leading or trailing separator — so each is an under-report and none can publish
# a wrong address.


def _ant_matches(pattern: str, name: str) -> bool:
    """Whether the Ant `pattern` matches the dotted `name`."""
    return _segments_match(tuple(pattern.split(".")), tuple(name.split(".") if name else ()))


def _segments_match(pattern: tuple[str, ...], name: tuple[str, ...]) -> bool:
    if not pattern:
        return not name
    head, rest = pattern[0], pattern[1:]
    if head == _ANY_SEGMENTS:
        # Zero or more, so every split is tried. A TRAILING `**` matches the empty remainder,
        # which is Spring's own reading — `a.b.**` matches `a.b` — and the reason
        # `**.controller.admin.**` covers the package it names as well as its children.
        return not rest or any(_segments_match(rest, name[at:]) for at in range(len(name) + 1))
    return bool(name) and _segment_matches(head, name[0]) and _segments_match(rest, name[1:])


def _segment_matches(pattern: str, segment: str) -> bool:
    """One segment against one component: `*` any characters, `?` exactly one, everything
    else literal. Translated here rather than handed to `fnmatch`, which also reads `[…]`
    as a character class — a bracket in a package pattern is a literal to Ant."""
    expression = "".join(
        ".*" if character == "*" else "." if character == "?" else re.escape(character)
        for character in pattern
    )
    return re.fullmatch(expression, segment) is not None
