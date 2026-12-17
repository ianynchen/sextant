"""A bean that exists in some environments only (spec 2026-10-22-conditional-beans §2, §2a,
ruled 2026-10-22) — the general rule spec 2026-10-21-conditional-controllers was one case
of: the conditions the container evaluates when it REGISTERS a bean, stated on the bean as
structured data and evaluated per environment the module resolves — never deciding whether
any row derived from the bean exists.

The framework knowledge is the bean model's (`bean-models/spring.yml`, D02 §1c): which
annotations make a class a bean (`stereotypes`, `configuration_annotation`), which declares
a factory method (`declaring_annotation`), and the conditions (`conditions`), each citing the
probe that read the rule off the jar. This pass writes `bean_conditions`: one row per (bean,
registration route, condition, environment). Every row of every kind — an endpoint in either
direction, a scheduled job, an error handler — finds its bean through its own code's owner
class (`symbols.enclosing`); `endpoint_conditions` is the view of that join for endpoints.

Which classes are beans, and which conditions apply — the container's own rule (CP-44,
`scripts/probes/cp44_bean_registration_conditions.md`, rows 1-5):

* `class` — a class carrying a stereotype is registered by scanning, and the scanner
  evaluates the class's own conditions (row 4, `isConditionMatch`; row 5, the stereotypes).
* `factory` — a factory method is registered with its own conditions evaluated (row 4,
  `loadBeanDefinitionsForBeanMethod`), and the bean is the class it constructs — the classes
  its body runs `new` on that are assignable to its declared return type (`type_hierarchy`).
  A helper the body builds and hands to the bean is not assignable and is no bean: a
  structural rule, never a model of what a body does with what it builds.
* `configuration` — the factory method's own configuration class's conditions too: a
  skipped configuration registers none of its factory methods (row 4, the reader returns
  before it reads them).
* A class merely constructed is never handed to the evaluator (row 4), so its own
  annotations are not consulted on that route.
* `proxy` — an INTERFACE the framework registers and implements at run time (the bean
  model's `interface_registrations`; CP-46, `scripts/probes/cp46_repository_interface_beans.md`:
  Spring Data's repository scanner is the component scanner, its own filters admitting an
  interface assignable to `Repository` or carrying `@RepositoryDefinition`, refusing one
  carrying `@NoRepositoryBean`, and evaluating the interface's own conditions). The bean is
  the interface; every interface bean, conditional or not, is written to `interface_beans`
  with each type it is assignable to, which is how `candidate_presence` lists the
  framework's implementation as a candidate of a call naming one of them.
* A lambda body a factory method's own body creates (the `dynamic` call edge from it to a
  synthetic body, followed through lambdas it creates in turn) is that factory's code: its
  bean is the lambda body itself, on the factory's route, `via` the method — a functional
  route or a configurer the factory returns runs only where the factory registers.
  **Stated limits:** only a lambda the factory's OWN body creates is followed, not one created
  in a helper the body calls; and a lambda a compiler emits as a CLASS (named by the
  `lambda_bodies` read of `effective_calls`) is reached by a `new`, not by a `dynamic` call
  edge, so it is not on the factory's route here.

**A stereotype or a condition may arrive through a COMPOSED annotation** (CP-44 row 5: the
scanner matches meta-annotations). An annotation counts when it is one of the model's, or is
meta-annotated by one, transitively — through module-local annotation types and through
dependency annotation types whose class-level annotations the `type_header` read recorded
(D00 §5) — by the composition fold `effective_annotations.composed_mapping_rows` every
annotation-driven engine already uses; a composed condition's declared arguments are folded
under the use site's. **Stated limits:** an annotation type whose header was not read (no
classpath, or a type in no archive on it) composes nothing; a module class whose supertypes
`type_hierarchy` cannot reach (an ancestor in no archive) is assignable to nothing above
that point, so a factory declared to return such a supertype gets no route for it.

A class registered more than one way EXISTS wherever ANY of its routes registers it (ruled
2026-10-22: each scan, import or factory registers its own bean definition, and the code
runs wherever one exists). So every route of a class with at least one conditional route is
written: a conditional route as its evaluated conditions (AND within the route), an
unconditional bean route (a stereotype class or a factory method with no condition) as one
condition-less row per environment holding `true`, and a plain `new` outside any factory
body as one condition-less `constructed` row per environment, `unresolved` — which bean's
code path runs it is not known. The `bean_presence` view folds them per environment (OR
across routes); the per-condition rows stay what the documents spell.

What it evaluates, and what it refuses (spec 2026-10-21 §3b, §4; the profile rule changed by
spec 2026-10-22 §2d, below):

* `profile` — a bare name holds where that profile is ACTIVE, `!name` where it is not; any
  expression carrying `&`, `|` or a parenthesis (CP-42 row 3) is `unresolved` in every
  environment — stated, never evaluated. The active profiles are read from configuration as
  the container reads them (CP-45; Task 7b, ruled 2026-10-22), by `active_profiles.active_profiles`:
  in the base environment, the profiles its `active_keys` and `include_keys` list, else its
  `default_keys`', else the `default_profile`; in a profile file's environment `p`, `p` and the
  base's included ones — a profile named ONLY in the base's active list is `unresolved` there, since
  the activation selecting `p` replaces or extends that list and which it does is the deployment's;
  where either key holds a placeholder nothing fills, every profile not decided so is `unresolved`;
  a profile group (row 8) makes its members active wherever its name is, as certain as the name. A
  name active nowhere fails.
* `property` — the key's resolved value in that environment against `having_value`
  (case-insensitive; EMPTY means "not `false`", CP-43 row 2); an absent key is decided by
  `match_if_missing` (CP-43 row 3); a key whose value is a placeholder nobody filled is
  `unresolved` there.
* `presence` — the model's `presence` block, `@ConditionalOnMissingBean` / `@ConditionalOnBean`
  (spec §2c, decision 2 as ruled; CP-44 rows 1-3, 6): judged AFTER the others, from the
  module's own bean definitions — a competitor exists where its own conditions all hold —
  and published at `partial` with the reason `presence_verdicts.ON_MODULE_BEANS`, since the
  container's search sees what is registered so far and a library may register more
  (`presence_verdicts.presence_verdicts`).
* `other` — any annotation in the model's `conditions` block this pass has no rule for is
  written verbatim with `holds = unresolved`; nothing outside that block is read.

**The `profile` and `property` readings above are the repository's, and since spec
2026-10-23-deployment-set-conditions (ruling 1) they are EVIDENCE, not the verdict**, for
every kind the bean model marks `set_by: deployment` (CP-47: an environment variable or a
command-line argument outranks every file the module ships). What is written is
`condition_evidence.verdict_of`'s: such a condition is `unresolved` unless the environment's
own definition decides it — in profile environment `p`, a profile term naming `p` holds and
`!p` fails — and nothing decides one in the base environment. The presence phase judges
competitors by the same verdicts.

Cost per resolve (GUIDELINES §8.7): the shared `annotation_index` (one decode per load), the
factory-method fold `beans.declared_beans` already keeps (one `method_declarations` read per
load, shared with `bean_via`), one `constructor_edges` read, one `type_hierarchy` read, one
`interface_symbols` read (annotation types and plain interfaces, the composing types) and one
`interface_declarations` read (the plain interfaces: told apart from the annotation types for
composition, and the candidates of an interface registration), one `type_header_annotations`
read (the composing dependency types), one `method_declarations` read for the compiler's
`synthetic` mark and one `lambda_edges` read (the lambdas a factory creates), one
`resolved_config` read (each environment's active profiles computed from it once, in
memory, a placeholder's spelling taken from the shared per-load `config_entries` rows), one
`dispatched_bodies` read with one `Dispatch` built from the
cached fact reads for the inherited bodies (`_inherited_rows`; 10 ms + 46 ms on apollo-portal,
1,945 bodies), and one insert — once per distinct bean model, none per catalog, per
bean or per row. The presence phase reads nothing more: its competitors are the definitions
`condition_routes.class_routes_of` already found, matched in memory (one scan of them per presence
condition), and its verdicts settle in rounds over (condition, environment) pairs.
"""

import json
from collections.abc import Sequence
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.conditions import annotation_index, enclosing_type_of
from sextant.application.resolve.base.dispatch import Dispatch, dispatch_of
from sextant.application.resolve.base.run import After, Pass
from sextant.application.resolve.passes.condition_routes import class_routes_of
from sextant.application.resolve.passes.presence_verdicts import presence_key, presence_verdicts
from sextant.application.resolve.passes.route_facts import (
    ancestors_of,
    constructed_by,
    lambdas_created_by,
    supertype_closure,
)
from sextant.application.resolve.rules.active_profiles import active_by_environment, profiles_model
from sextant.application.resolve.rules.condition_evidence import (
    condition_expression_of,
    deployment_reading,
    verdict_of,
)
from sextant.application.resolve.rules.condition_types import (
    CLASS,
    CONSTRUCTED,
    FACTORY,
    HOLDS,
    PRESENCE,
    PROXY,
    UNRESOLVED,
    ActiveProfiles,
    Presence,
    Route,
)
from sextant.application.resolve.values import EXTERNAL
from sextant.domain.symbols import bare_descriptor, is_type_descriptor

# An inherited body no bean of the module resolves its method to (ruled 2026-10-22): it runs
# as part of no bean here, so where it exists is not decided.
INHERITED = "inherited"
NO_HEIR = "no bean of this module runs this inherited body"


def record_bean_conditions(workspace: Workspace, catalogs: Sequence[Catalog]) -> None:
    vocabularies = _bean_models(catalogs)
    if not vocabularies:
        return
    index = annotation_index(workspace)
    config = _config_by_environment(workspace)
    environments = sorted(config) or ["default"]
    active = active_by_environment(workspace, catalogs, config, environments)
    default_environment = str(profiles_model(catalogs).get("default_profile", "default"))
    reading = deployment_reading(
        active.get(default_environment, ActiveProfiles(known=frozenset())), default_environment
    )
    constructed = constructed_by(workspace)
    created = lambdas_created_by(workspace)
    ancestors = ancestors_of(workspace)
    reached = _reached_bodies(workspace)
    dispatch = workspace.once(dispatch_of) if reached else None
    rows: list[dict[str, Any]] = []
    proxies: list[dict[str, str]] = []
    for model in vocabularies:
        every, registrations = class_routes_of(
            workspace, model, index, constructed, created, ancestors
        )
        # Every interface bean, conditional or not, and each type it is assignable to: what a
        # call site names decides whether the framework's implementation answers it.
        proxies.extend(
            {"bean": bean, "type": supertype}
            for bean, found in sorted(every.items())
            if any(route.route == PROXY for route in found)
            for supertype in sorted(supertype_closure(bare_descriptor(bean), ancestors))
        )
        routes = {
            bean: found for bean, found in every.items() if any(route.conditions for route in found)
        }
        presence = presence_verdicts(
            registrations, ancestors, config, environments, active, default_environment, reading
        )
        written: dict[str, list[dict[str, Any]]] = {}
        for bean in sorted(routes):
            written[bean] = _rows_for(
                bean,
                routes[bean],
                config,
                environments,
                presence,
                active,
                default_environment,
                reading,
            )
            rows.extend(written[bean])
        if dispatch is not None:
            rows.extend(_inherited_rows(reached, dispatch, every, written, environments))
    if rows:
        workspace.derive("bean_conditions_insert", rows=rows)
    if proxies:
        workspace.derive("interface_beans_insert", rows=proxies)


def _reached_bodies(workspace: Workspace) -> dict[str, tuple[str, str, str]]:
    """Every body a virtual or interface call site dispatches to, with the method it names
    (`name`, `descriptor`, as the site wrote them) and the type that declares the body
    (`symbols.enclosing`) — one entry per body, the first in the query's order."""
    reached: dict[str, tuple[str, str, str]] = {}
    for row in workspace.query("dispatched_bodies"):
        reached.setdefault(
            str(row["body"]), (str(row["name"]), str(row["descriptor"]), str(row["enclosing"]))
        )
    return reached


def _inherited_rows(
    reached: dict[str, tuple[str, str, str]],
    dispatch: Dispatch,
    routes: dict[str, list[Route]],
    written: dict[str, list[dict[str, Any]]],
    environments: list[str],
) -> list[dict[str, Any]]:
    """An INHERITED body — declared on a type the module registers as no bean (an abstract
    class, an interface's default method) above at least one bean — has no bean of its own:
    it runs as part of every bean whose class RESOLVES the method to it (ruled 2026-10-22),
    by the module's own JVMS 5.4.3.3 walk (`Dispatch.resolve`, the one `method_resolution`
    and every call edge use). So it exists wherever any of those beans does — OR across
    them, each bean's own routes copied under the body (`via` the bean's own route, or the
    bean class for a scanned one, so two heirs stay two routes in `bean_presence`). An
    unconditional heir makes it exist everywhere, which is no row at all, as for any
    unconditional bean; no heir at all leaves it `unresolved`, `NO_HEIR`.

    **Stated limits:** only a body some virtual or interface call site reaches is considered
    (a `super` call runs an overridden body as part of the overriding bean, which resolution
    does not see); an abstract type with no bean below it is no inherited body here."""
    beans = {
        bare_descriptor(bean): bean
        for bean, found in routes.items()
        if is_type_descriptor(bean)
        and any(route.route in (CLASS, FACTORY, PROXY) for route in found)
    }
    rows: list[dict[str, Any]] = []
    for body, (name, descriptor, enclosing) in sorted(reached.items()):
        declaring = bare_descriptor(enclosing)
        if declaring in beans or body in routes:
            continue
        below = [beans[sub] for sub in dispatch.subtypes.get(declaring, ()) if sub in beans]
        if not below:
            continue
        heirs = [
            bean
            for bean in below
            if dispatch.resolve(bare_descriptor(bean), name, descriptor)[0] == declaring
        ]
        if not heirs:
            rows.extend(
                {
                    "bean": body,
                    "bean_kind": INHERITED,
                    "via": None,
                    "kind": None,
                    "expression": None,
                    "environment": environment,
                    "holds": UNRESOLVED,
                    "resolution": UNRESOLVED,
                    "evidence": NO_HEIR,
                }
                for environment in environments
            )
        elif all(heir in written for heir in heirs):
            rows.extend(
                {**row, "bean": body, "via": row["via"] or heir}
                for heir in heirs
                for row in written[heir]
            )
    return rows


def _bean_models(catalogs: Sequence[Catalog]) -> list[dict[str, Any]]:
    """The distinct bean models the catalogs name that carry a `conditions` block, once each
    however many catalogs name one — keyed by the model's own `id`, which is its file's."""
    models: dict[str, dict[str, Any]] = {}
    for catalog in catalogs:
        model = catalog.bean_model
        if model.get("conditions"):
            models.setdefault(str(model.get("id")), model)
    return [models[identity] for identity in sorted(models)]


def _rows_for(
    bean: str,
    routes: list[Route],
    config: dict[str, dict[str, str | None]],
    environments: list[str],
    presence: dict[tuple[str, str, str], Presence],
    active: dict[str, ActiveProfiles],
    default_environment: str,
    reading: str,
) -> list[dict[str, Any]]:
    """One row per (route, condition, environment), evaluated; one condition-less row per
    (route, environment) for a route with no condition — `true` for a bean route,
    `unresolved` for a plain `new`. A bean-presence condition's rows carry the verdict its
    holder's condition was judged to (`presence_verdicts`). `bean_presence` folds them."""
    distinct = sorted(
        {(route.route, route.via or ""): route for route in routes}.values(),
        key=lambda route: (route.route, route.via or ""),
    )
    rows: list[dict[str, Any]] = []
    for route in distinct:
        if not route.conditions:
            for environment in environments:
                constructed = route.route == CONSTRUCTED
                rows.append(
                    {
                        "bean": bean,
                        "bean_kind": route.route,
                        "via": route.via,
                        "kind": None,
                        "expression": None,
                        "environment": environment,
                        "holds": UNRESOLVED if constructed else HOLDS,
                        "resolution": UNRESOLVED if constructed else "resolved",
                        "evidence": (
                            f"also constructed outside any factory, in {route.via}"
                            if constructed
                            else "compiler"
                        ),
                    }
                )
            continue
        for bean_kind, model, args in route.conditions:
            if model.kind == PRESENCE:
                # The class or method the annotation is on, which `presence_verdicts` keys by.
                holder = (
                    bean
                    if bean_kind in (CLASS, PROXY)
                    else route.via
                    if bean_kind == FACTORY
                    else enclosing_type_of(route.via or "")
                )
                judged = presence[presence_key(holder or "", model, args)]
                for environment in environments:
                    holds, resolution, evidence = judged.verdicts[environment]
                    rows.append(
                        {
                            "bean": bean,
                            "bean_kind": bean_kind,
                            "via": route.via,
                            "kind": PRESENCE,
                            "expression": json.dumps(judged.expression, sort_keys=True),
                            "environment": environment,
                            "holds": holds,
                            "resolution": resolution,
                            "evidence": evidence,
                        }
                    )
                continue
            kind, expression = condition_expression_of(model, args)
            for environment in environments:
                # An open verdict's evidence says why it is open (Task 7b; spec 2026-10-23).
                holds, resolution, evidence = verdict_of(
                    model,
                    kind,
                    expression,
                    environment,
                    config.get(environment, {}),
                    active[environment],
                    default_environment,
                    reading,
                )
                rows.append(
                    {
                        "bean": bean,
                        "bean_kind": bean_kind,
                        "via": route.via,
                        "kind": kind,
                        "expression": json.dumps(expression, sort_keys=True),
                        "environment": environment,
                        "holds": holds,
                        "resolution": resolution,
                        "evidence": evidence,
                    }
                )
    return rows


def _config_by_environment(workspace: Workspace) -> dict[str, dict[str, str | None]]:
    """`resolved_config` as environment -> key -> value; a key resolved to no value (a
    placeholder nobody filled, an `external` row) is present with `None`, which
    `_holds` reads as `unresolved` for a `property` — distinct from a key never seen."""
    config: dict[str, dict[str, str | None]] = {}
    for row in workspace.query("resolved_config"):
        environment = str(row["environment"])
        key = str(row["key"])
        value = row["value"]
        reason = row.get("unresolved_reason")
        bucket = config.setdefault(environment, {})
        if value is None and reason == EXTERNAL and row.get("source") is None:
            # The config layer writes one row per key per environment even where that
            # environment never defines it, so the gap is visible; here "never defined" is
            # the ABSENT case `match_if_missing` decides, not an unfilled value. `source`
            # tells the two apart (D01: NULL only when no file ever declared the key): a
            # DECLARED key whose `${REF}` nobody filled resolves `external` too, with
            # its file as `source`, and the framework would see SOME value there — so it
            # stays, as `None`, and reads `unresolved`.
            continue
        bucket[key] = None if value is None else str(value)
    return config


PASS = Pass(
    "record_bean_conditions",
    lambda run: record_bean_conditions(run.workspace, run.catalogs),
    empties=("bean_conditions",),
    after=(
        After("record_module_config", "a condition is decided per environment"),
        After(
            "bind_receivers",
            "what a factory constructs is read from the final edges and `type_hierarchy`",
        ),
    ),
)
