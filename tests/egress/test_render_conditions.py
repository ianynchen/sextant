"""Every row a conditional bean derives states where it exists (spec 2026-10-22-conditional-
beans §3): an outbound call, a scheduled job and an error handler get the two detail lines an
inbound endpoint got in PR #61, all read from ONE index over `bean_conditions` and
`bean_presence` — never from per-kind copies, and "holds in N of M" from `bean_presence` alone
(two mutually exclusive factories would otherwise read as "exists nowhere")."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from sextant.application.ports.detector import ModuleModel
from sextant.application.query.trace import Step, Trace
from sextant.application.resolve.passes.pipeline import ResolveReport
from sextant.application.resolve.passes.roots import Root, RootIdentity
from sextant.domain.closed_sets import Resolution, RootKind, TraceStop
from sextant.domain.redaction import REDACTED, RedactionRules, Redactor
from sextant.egress.render.document import render_module_document

MODULE = ModuleModel(
    module_id="com.acme:orders-service",
    coordinates="com.acme/orders-service",
    version="1.0.0",
    root=Path("fixtures/orders-service"),
    kind="service",
    languages=frozenset({"java"}),
    source_roots=(),
    output_dirs=(),
)

COORDS = "s maven c 1 "
CLIENT = COORDS + "com/acme/BillingClient#"
JOBS = COORDS + "com/acme/Jobs#"
ADVICE = COORDS + "com/acme/Advice#"
USERS = COORDS + "com/acme/Users#"
CONFIG = COORDS + "com/acme/UserConfig#"
ENVIRONMENTS = ("default", "prod", "staging")

PROFILE_PROD = '{"expressions": ["prod"]}'
PROFILE_STAGING = '{"expressions": ["staging"]}'


def _condition(
    bean: str,
    kind: str | None,
    expression: str | None,
    holds: dict[str, str],
    *,
    via: str | None = None,
    bean_kind: str = "class",
    resolution: str = "resolved",
    evidence: object = "compiler",
) -> list[dict[str, object]]:
    """One condition of one route of `bean`, a row per environment."""
    return [
        {
            "bean": bean,
            "bean_kind": bean_kind,
            "via": via,
            "kind": kind,
            "expression": expression,
            "environment": environment,
            "holds": verdict,
            "resolution": resolution,
            "evidence": evidence[environment] if isinstance(evidence, dict) else evidence,
        }
        for environment, verdict in holds.items()
    ]


def _presence(
    bean: str, holds: dict[str, str], resolution: str = "resolved"
) -> list[dict[str, object]]:
    return [
        {
            "bean": bean,
            "environment": environment,
            "holds": verdict,
            "resolution": resolution,
            "evidence": None,
        }
        for environment, verdict in holds.items()
    ]


PROD_ONLY = {"default": "false", "prod": "true", "staging": "false"}


def _belongs(symbol: str, bean: str) -> dict[str, object]:
    """One `symbol_beans` row: the bean a code symbol belongs to, as the workspace's one rule
    (own symbol first, then owner class) decided it — the document reads it, never re-derives
    it (Task 5, ruling 1)."""
    return {"symbol": symbol, "bean": bean}


def _document(**tables: list[dict[str, object]]) -> str:
    report = ResolveReport(facts_loaded=1, coverage={"documents": 1}, **tables)  # type: ignore[arg-type]
    return render_module_document(MODULE, report, "a3f91c")


def _outbound(caller: str) -> dict[str, object]:
    return {
        "protocol": "http",
        "direction": "outbound",
        "method": "GET",
        "path": "/billing/balances",
        "peer": "billing",
        "caller": caller,
        "resolution": "resolved",
        "format": None,
    }


def _inbound(handler: str) -> dict[str, object]:
    return {
        "protocol": "http",
        "direction": "inbound",
        "method": "GET",
        "path": "/ops/status",
        "handler": handler,
        "resolution": "resolved",
        "format": None,
    }


def _block(document: str, header: str) -> str:
    """The detail block whose header line contains `header`, up to the next blank line that
    is followed by something that is not part of the block."""
    lines = document.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("- ") and header in line)
    end = start + 1
    while end < len(lines) and (lines[end].startswith("  ") or lines[end] == ""):
        end += 1
    return "\n".join(lines[start:end])


EXISTS_PROD = "  - Exists only when: the active profile matches one of: `prod`\n"
OF_ENVIRONMENTS = (
    "  - Of this module's environments: holds in 1 of 3 environments — not in `default`, `staging`"
)


@pytest.mark.pins("render.OUTBOUND-rows-and-schedules-state-their-condition")
def test_an_outbound_call_of_a_conditional_bean_states_where_it_exists():
    """A client class under `@Profile("prod")`: its outbound row gets the two lines its
    caller's bean carries — the call exists only where its bean does."""
    caller = CLIENT + "balances()."
    document = _document(
        endpoints=[_outbound(caller)],
        bean_conditions=_condition(CLIENT, "profile", PROFILE_PROD, PROD_ONLY),
        bean_presence=_presence(CLIENT, PROD_ONLY),
        symbol_beans=[_belongs(caller, CLIENT)],
    )
    block = _block(document, "BillingClient#balances")
    assert EXISTS_PROD in block + "\n"
    assert OF_ENVIRONMENTS in block


@pytest.mark.pins("render.OUTBOUND-rows-and-schedules-state-their-condition")
def test_a_scheduled_job_of_a_conditional_bean_states_where_it_exists():
    handler = JOBS + "nightly()."
    document = _document(
        scheduled_work=[
            {
                "handler": handler,
                "trigger": "cron",
                "name": None,
                "expression": "0 0 * * *",
                "expression_source": None,
                "resolution": "resolved",
                "evidence": "compiler",
                "catalog_id": "spring-scheduling",
            }
        ],
        bean_conditions=_condition(JOBS, "profile", PROFILE_PROD, PROD_ONLY),
        bean_presence=_presence(JOBS, PROD_ONLY),
        symbol_beans=[_belongs(handler, JOBS)],
    )
    block = _block(document, "Jobs#nightly")
    assert EXISTS_PROD in block + "\n"
    assert OF_ENVIRONMENTS in block


def test_an_error_handler_of_a_conditional_bean_states_where_it_exists():
    handler = ADVICE + "notFound()."
    document = _document(
        error_handlers=[
            {
                "handler": handler,
                "advice": "com/acme/Advice#",
                "declared_by": "org/springframework/web/bind/annotation/ControllerAdvice#",
                "scope": None,
                "exception": "com/acme/OrderNotFound#",
                "status": None,
                "response_shape": None,
                "resolution": "resolved",
                "evidence": "compiler",
                "catalog_id": "spring-advice",
            }
        ],
        bean_conditions=_condition(ADVICE, "profile", PROFILE_PROD, PROD_ONLY),
        bean_presence=_presence(ADVICE, PROD_ONLY),
        symbol_beans=[_belongs(handler, ADVICE)],
    )
    block = _block(document, "Advice#notFound")
    assert EXISTS_PROD in block + "\n"
    assert OF_ENVIRONMENTS in block


def test_an_inbound_endpoint_is_found_the_same_way():
    """One lookup for every derived thing: the inbound block reads the same index."""
    handler = CLIENT + "status()."
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_condition(CLIENT, "profile", PROFILE_PROD, PROD_ONLY),
        bean_presence=_presence(CLIENT, PROD_ONLY),
        symbol_beans=[_belongs(handler, CLIENT)],
    )
    block = _block(document, "BillingClient#status")
    assert EXISTS_PROD in block + "\n"
    assert OF_ENVIRONMENTS in block


def test_an_inherited_endpoint_states_the_condition_of_the_class_serving_it():
    """Ruling 8, fix round 1: the row names the class serving it (`served_by`), and the
    document reads that class's bean, not the handler's owner class — the same rule as the
    `endpoint_conditions` view. `USERS` (conditional) serves a method declared in `CLIENT`
    (conditional on another profile): the block states `USERS`' condition only."""
    handler = CLIENT + "status()."
    document = _document(
        endpoints=[{**_inbound(handler), "served_by": USERS}],
        bean_conditions=[
            *_condition(USERS, "profile", PROFILE_PROD, PROD_ONLY),
            *_condition(
                CLIENT,
                "profile",
                PROFILE_STAGING,
                {"default": "false", "prod": "false", "staging": "true"},
            ),
        ],
        bean_presence=[
            *_presence(USERS, PROD_ONLY),
            *_presence(CLIENT, {"default": "false", "prod": "false", "staging": "true"}),
        ],
        symbol_beans=[_belongs(handler, CLIENT)],
    )
    block = _block(document, "BillingClient#status")
    assert EXISTS_PROD in block + "\n"
    assert "staging`\n" not in block.split("Of this module")[0] + "\n"


def test_a_lambda_that_is_its_own_bean_is_found_before_its_owner_class():
    """The view's order: the row's own symbol first. A lambda a `@Bean` factory creates is
    the factory's bean, with the factory's route; its owner class's rows are not consulted."""
    lambda_body = CLIENT + "lambda$balances$0()."
    document = _document(
        endpoints=[_outbound(lambda_body)],
        bean_conditions=[
            *_condition(
                lambda_body,
                "profile",
                PROFILE_STAGING,
                {"default": "false", "prod": "false", "staging": "true"},
            ),
            *_condition(CLIENT, "profile", PROFILE_PROD, PROD_ONLY),
        ],
        bean_presence=[
            *_presence(lambda_body, {"default": "false", "prod": "false", "staging": "true"}),
            *_presence(CLIENT, PROD_ONLY),
        ],
        symbol_beans=[_belongs(lambda_body, lambda_body)],
    )
    block = _block(document, "lambda$balances$0")
    assert "  - Exists only when: the active profile matches one of: `staging`\n" in block + "\n"
    assert "holds in 1 of 3 environments — not in `default`, `prod`" in block


def test_a_row_of_an_unconditional_bean_has_no_condition_lines():
    caller = CLIENT + "balances()."
    document = _document(
        endpoints=[_outbound(caller), _inbound(JOBS + "status().")],
        scheduled_work=[
            {
                "handler": JOBS + "nightly().",
                "trigger": "cron",
                "name": None,
                "expression": "0 0 * * *",
                "expression_source": None,
                "resolution": "resolved",
                "evidence": "compiler",
                "catalog_id": "spring-scheduling",
            }
        ],
    )
    assert "Exists only when" not in document
    assert "Of this module's environments" not in document
    assert "Exists when any of these" not in document


# --- Several routes ---------------------------------------------------------------------

FACTORY_PROD = CONFIG + "prodUsers(sig_aa)."
FACTORY_STAGING = CONFIG + "stagingUsers(sig_bb)."


def _two_exclusive_factories() -> list[dict[str, object]]:
    return [
        *_condition(
            USERS,
            "profile",
            PROFILE_PROD,
            {"default": "false", "prod": "true", "staging": "false"},
            via=FACTORY_PROD,
            bean_kind="factory",
        ),
        *_condition(
            USERS,
            "profile",
            PROFILE_STAGING,
            {"default": "false", "prod": "false", "staging": "true"},
            via=FACTORY_STAGING,
            bean_kind="factory",
        ),
    ]


@pytest.mark.pins("render.existence-is-read-from-PRESENCE-only")
def test_two_exclusive_factories_state_each_route_and_the_presence_verdict():
    """Neither factory's row holds everywhere, and read as one list of conditions the bean
    would exist nowhere. It exists in `prod` (one factory) and `staging` (the other): the
    count is `bean_presence`'s, the routes are spelled one line each."""
    handler = USERS + "all()."
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_two_exclusive_factories(),
        bean_presence=_presence(USERS, {"default": "false", "prod": "true", "staging": "true"}),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert "  - Exists when any of these registers it:\n" in block + "\n"
    assert "| `UserConfig#prodUsers` | the active profile matches one of: `prod` |" in block
    assert "| `UserConfig#stagingUsers` | the active profile matches one of: `staging` |" in block
    assert "  - Of this module's environments: holds in 2 of 3 environments — not in `default`" in (
        block
    )
    assert "Exists only when" not in block


def test_an_unconditional_route_reads_always_and_a_constructed_one_says_it_is_not_decided():
    handler = USERS + "all()."
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=[
            *_condition(USERS, "profile", PROFILE_PROD, PROD_ONLY),
            *_condition(
                USERS,
                None,
                None,
                {"default": "true", "prod": "true", "staging": "true"},
                via=FACTORY_STAGING,
                bean_kind="factory",
            ),
            *_condition(
                USERS,
                None,
                None,
                {"default": "unresolved", "prod": "unresolved", "staging": "unresolved"},
                via=COORDS + "com/acme/Wiring#build().",
                bean_kind="constructed",
                resolution="unresolved",
                evidence="also constructed outside any factory, in Wiring#build",
            ),
        ],
        bean_presence=_presence(USERS, {"default": "true", "prod": "true", "staging": "true"}),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert "| `Users` | the active profile matches one of: `prod` |" in block
    assert "| `UserConfig#stagingUsers` | always |" in block
    assert "| `Wiring#build` | constructed outside any bean factory — not decided |" in block
    assert "holds in 3 of 3 environments" in block


def test_a_bean_open_in_every_environment_is_not_evaluated_in_any():
    handler = USERS + "all()."
    unresolved = {"default": "unresolved", "prod": "unresolved", "staging": "unresolved"}
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_condition(
            USERS,
            "other",
            '{"annotation": "org/springframework/boot/autoconfigure/condition/ConditionalOnClass#"}',
            unresolved,
            resolution="unresolved",
        ),
        bean_presence=_presence(USERS, unresolved, "unresolved"),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert "not evaluated by this analysis in any of the 3 environments" in block


# --- Bean-presence conditions ----------------------------------------------------------

MISSING = (
    '{"annotation": "org/springframework/boot/autoconfigure/condition/ConditionalOnMissingBean#",'
    ' "annotations": [], "mode": "missing", "names": [], "types": ["com/acme/UserService#"]}'
)
PRESENT = (
    '{"annotation": "org/springframework/boot/autoconfigure/condition/ConditionalOnBean#",'
    ' "annotations": [], "mode": "present", "names": [], "types": ["com/acme/UserService#"]}'
)
PARTIAL = "decided from this module's beans only; a library or the processing order may differ"
LDAP_NOTE = "profile `ldap` is named but this module has no `ldap` environment"


def _competitors(entries: str) -> str:
    return f"{PARTIAL}; competitors: {entries}"


def test_a_missing_bean_condition_names_its_competitors_and_the_profile_nobody_activates():
    handler = USERS + "all()."
    holds = {"default": "true", "prod": "true", "staging": "true"}
    listed = (
        '[{"bean": "' + COORDS + 'com/acme/LdapUserService#", "holds": "false", '
        '"note": "' + LDAP_NOTE + '", "via": "' + CONFIG + 'ldapUsers()."}]'
    )
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_condition(
            USERS,
            "presence",
            MISSING,
            holds,
            resolution="partial",
            evidence=_competitors(listed),
        ),
        bean_presence=_presence(USERS, holds, "partial"),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "  - Exists only when: no other bean of type `UserService` is registered — decided from "
        "this module's beans only (`partial`); the other beans of that type: `LdapUserService` "
        f"(not in any environment; {LDAP_NOTE})\n"
    ) in block + "\n"
    assert "competitors" not in block
    assert "[{" not in block


def test_a_bean_condition_names_a_competitor_by_where_it_exists():
    handler = USERS + "all()."
    holds = {"default": "false", "prod": "true", "staging": "false"}
    entries = {
        environment: '[{"bean": "'
        + COORDS
        + 'com/acme/Other#", "holds": "'
        + ("true" if environment == "prod" else "false")
        + '", "via": null}]'
        for environment in holds
    }
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_condition(
            USERS,
            "presence",
            PRESENT,
            holds,
            resolution="partial",
            evidence={e: _competitors(v) for e, v in entries.items()},
        ),
        bean_presence=_presence(USERS, holds, "partial"),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "a bean of type `UserService` is registered — decided from this module's beans only "
        "(`partial`); the other beans of that type: `Other` (in `prod`; not in `default`, "
        "`staging`)"
    ) in block


def test_a_missing_bean_condition_names_every_competitor_in_order():
    """Apollo portal's shape: `DefaultUserService` stands back for three other `UserService`
    beans, each under a profile no environment of the module activates. Every one is named,
    sorted, after the lead-in — none dropped, none merged."""
    handler = USERS + "all()."
    holds = {"default": "true", "prod": "true", "staging": "true"}
    listed = (
        "["
        + ", ".join(
            '{"bean": "' + COORDS + f'com/acme/{name}#", "holds": "false", "note": '
            f'"profile `{profile}` is named but this module has no `{profile}` environment", '
            '"via": null}'
            for name, profile in (
                ("LdapUserService", "ldap"),
                ("OidcLocalUserServiceImpl", "oidc"),
                ("SpringSecurityUserService", "auth"),
            )
        )
        + "]"
    )
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_condition(
            USERS, "presence", MISSING, holds, resolution="partial", evidence=_competitors(listed)
        ),
        bean_presence=_presence(USERS, holds, "partial"),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "no other bean of type `UserService` is registered — decided from this module's beans "
        "only (`partial`); the other beans of that type: "
        "`LdapUserService` (not in any environment; profile `ldap` is named but this module "
        "has no `ldap` environment), "
        "`OidcLocalUserServiceImpl` (not in any environment; profile `oidc` is named but this "
        "module has no `oidc` environment), "
        "`SpringSecurityUserService` (not in any environment; profile `auth` is named but this "
        "module has no `auth` environment)\n"
    ) in block + "\n"


def test_one_route_with_two_conditions_joins_them_with_and():
    """A bean registered ONE way under two conditions exists where both hold, so its line
    joins them with "and" — one sentence about the bean, not PR #61's one pair per
    condition (presence is per bean)."""
    handler = USERS + "all()."
    property_expression = (
        '{"having_value": "on", "keys": ["users.enabled"], "match_if_missing": false}'
    )
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=[
            *_condition(USERS, "profile", PROFILE_PROD, PROD_ONLY),
            *_condition(
                USERS,
                "property",
                property_expression,
                {"default": "true", "prod": "true", "staging": "false"},
            ),
        ],
        bean_presence=_presence(USERS, PROD_ONLY),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "  - Exists only when: the active profile matches one of: `prod` and the configuration "
        "key `users.enabled` is `on`\n"
    ) in block + "\n"
    assert block.count("Exists only when") == 1


# --- Narrowed call sites (spec §3, second bullet; Task 5) --------------------------------

API = COORDS + "com/acme/Api#"
SENDER_SEND = "com/acme/Sender#send()."
KAFKA = COORDS + "com/acme/KafkaSender#"
REDIS = COORDS + "com/acme/RedisSender#"
DEFAULT_USERS = COORDS + "com/acme/DefaultUserService#"
LDAP_USERS = COORDS + "com/acme/LdapUserService#"


def _narrowed_trace(*callees: str, target: str = SENDER_SEND) -> Trace:
    """`Api#handle` (an inbound root) calls `Api#send`, whose one call site dispatches to
    each of `callees` with none picked."""
    send = API + "send()."
    steps = [
        Step(
            depth=1,
            caller=API + "handle().",
            ordinal=0,
            invoke_kind="virtual",
            target="com/acme/Api#send().",
            callee=send,
            result=None,
            resolution=Resolution.RESOLVED,
            stop=None,
        ),
        *(
            Step(
                depth=2,
                caller=send,
                ordinal=0,
                invoke_kind="interface",
                target=target,
                callee=callee,
                result=None,
                resolution=Resolution.NARROWED,
                stop=TraceStop.BOUNDARY,
            )
            for callee in callees
        ),
    ]
    return Trace(
        root=Root(
            handler=API + "handle().",
            kind=RootKind.INBOUND_ENDPOINT,
            identities=(RootIdentity(protocol="http", method="POST", path="/send"),),
        ),
        steps=tuple(steps),
        response=(),
    )


def _candidate(
    callee: str, bean: str | None, holds: dict[str, str], resolution: str = "resolved"
) -> list[dict[str, object]]:
    """`candidate_presence` rows for one candidate of `Api#send`'s site."""
    return [
        {
            "caller": API + "send().",
            "ordinal": 0,
            "callee": callee,
            "bean": bean,
            "environment": environment,
            "holds": verdict,
            "resolution": resolution,
        }
        for environment, verdict in holds.items()
    ]


def _traced(trace: Trace, **tables: list[dict[str, object]]) -> str:
    report = ResolveReport(facts_loaded=1, coverage={"documents": 1}, **tables)  # type: ignore[arg-type]
    return render_module_document(MODULE, report, "a3f91c", traces=[trace])


@pytest.mark.pins("render.a-NARROWED-site-states-its-candidates-per-environment")
def test_a_narrowed_site_states_which_candidates_exist_in_each_environment():
    """Two `@ConditionalOnProperty` senders behind one interface call — `sender-type=kafka`
    in `application-kafka.yml`, `redis` in `application.yml`. The trace still lists both; the
    block then says which one exists in each environment. Nothing is dropped."""
    kafka_send, redis_send = KAFKA + "send().", REDIS + "send()."
    trace = _narrowed_trace(kafka_send, redis_send)
    document = _traced(
        trace,
        candidate_presence=[
            *_candidate(kafka_send, KAFKA, {"default": "false", "kafka": "true"}),
            *_candidate(redis_send, REDIS, {"default": "true", "kafka": "false"}),
        ],
    )
    block = _block(document, "Api#handle")
    assert (
        "  - `Api#send` calls `Sender#send`, answered by one of: `KafkaSender`, `RedisSender`\n"
        "  - in `default`: `RedisSender`\n"
        "  - in `kafka`: `KafkaSender`\n"
    ) in block + "\n"
    # Both candidates stay in the step table and in the diagram's `alt` block.
    assert block.count("narrowed") == 2
    assert "alt KafkaSender" in document and "else RedisSender" in document


def test_a_partial_candidate_says_it_was_decided_from_this_modules_beans_only():
    """A `@ConditionalOnMissingBean` default beside a `@Profile("ldap")` override: where the
    default exists it exists by a verdict from the module's own beans (`partial`), and its
    line says so; an unconditional candidate is listed everywhere; an open one is not
    evaluated."""
    default_find, ldap_find, plain_find = (
        DEFAULT_USERS + "find().",
        LDAP_USERS + "find().",
        COORDS + "com/acme/CachedUserService#find().",
    )
    open_find = COORDS + "com/acme/RemoteUserService#find()."
    trace = _narrowed_trace(
        default_find, ldap_find, plain_find, open_find, target="com/acme/UserService#find()."
    )
    document = _traced(
        trace,
        candidate_presence=[
            *_candidate(
                default_find, DEFAULT_USERS, {"default": "true", "ldap": "false"}, "partial"
            ),
            *_candidate(ldap_find, LDAP_USERS, {"default": "false", "ldap": "true"}),
            *_candidate(plain_find, None, {"default": "true", "ldap": "true"}),
            *_candidate(
                open_find,
                COORDS + "com/acme/RemoteUserService#",
                {"default": "unresolved", "ldap": "unresolved"},
                "unresolved",
            ),
        ],
    )
    block = _block(document, "Api#handle")
    assert (
        "  - in `default`: `CachedUserService`, `DefaultUserService` (decided from this module's "
        "beans only)\n"
        # The `ldap` line names no `partial` candidate, but it leaves out `DefaultUserService`,
        # whose absence there is the same kind of verdict (`partial`).
        "  - in `ldap`: `CachedUserService`, `LdapUserService` (decided from this module's "
        "beans only)\n"
        "  - not evaluated in `default`, `ldap`: `RemoteUserService`\n"
    ) in block + "\n"


def test_a_line_whose_left_out_candidate_was_ruled_out_partially_says_so():
    """A candidate left out of an environment's line because it does not exist there is a
    verdict too, and when that verdict is `partial` (a `@ConditionalOnMissingBean` default
    displaced by a bean of this module, judged from this module's beans only) the line is
    hedged the way a line naming a `partial` candidate is — including the line that says none
    of them. An environment whose left-out candidates are all `resolved` stays unhedged, and
    the two do not share a line."""
    default_find, ldap_find = DEFAULT_USERS + "find().", LDAP_USERS + "find()."
    document = _traced(
        _narrowed_trace(default_find, ldap_find, target="com/acme/UserService#find()."),
        candidate_presence=[
            *_candidate(
                default_find, DEFAULT_USERS, {"default": "false", "ldap": "false"}, "partial"
            ),
            *_candidate(default_find, DEFAULT_USERS, {"test": "false"}),
            *_candidate(
                ldap_find, LDAP_USERS, {"default": "false", "ldap": "true", "test": "false"}
            ),
        ],
    )
    block = _block(document, "Api#handle")
    assert (
        "  - in `default`: none of them (decided from this module's beans only)\n"
        "  - in `ldap`: `LdapUserService` (decided from this module's beans only)\n"
        "  - in `test`: none of them\n"
    ) in block + "\n"


def test_environments_with_the_same_candidates_share_one_line():
    kafka_send, redis_send = KAFKA + "send().", REDIS + "send()."
    holds_redis = {"default": "true", "kafka": "false", "test": "true"}
    document = _traced(
        _narrowed_trace(kafka_send, redis_send),
        candidate_presence=[
            *_candidate(kafka_send, KAFKA, {"default": "false", "kafka": "true", "test": "false"}),
            *_candidate(redis_send, REDIS, holds_redis),
        ],
    )
    block = _block(document, "Api#handle")
    assert "  - in `default`, `test`: `RedisSender`\n" in block + "\n"
    assert "  - in `kafka`: `KafkaSender`\n" in block + "\n"


def test_an_unconditional_narrowed_site_renders_unchanged():
    """A narrowed site none of whose candidates is a conditional bean has no
    `candidate_presence` rows, and its trace renders byte for byte as it did before — no
    empty per-environment block. Rows for a site this trace never reaches change nothing."""
    trace = _narrowed_trace(
        COORDS + "com/acme/JdbcRepo#send().", COORDS + "com/acme/JpaRepo#send()."
    )
    elsewhere = [
        {**row, "caller": COORDS + "com/acme/Elsewhere#run()."}
        for row in _candidate(KAFKA + "send().", KAFKA, {"default": "true"})
    ]
    before = _traced(trace)
    after = _traced(trace, candidate_presence=elsewhere)
    assert after == before
    assert "answered by one of" not in after


def test_an_environment_where_no_candidate_exists_says_so():
    """Every candidate conditional and none holding in `default` (the ruoyi module that sets
    no `sender-type`): the line says none of them, rather than leaving the environment out."""
    kafka_send, redis_send = KAFKA + "send().", REDIS + "send()."
    document = _traced(
        _narrowed_trace(kafka_send, redis_send),
        candidate_presence=[
            *_candidate(kafka_send, KAFKA, {"default": "false", "kafka": "true"}),
            *_candidate(redis_send, REDIS, {"default": "false", "kafka": "false"}),
        ],
    )
    block = _block(document, "Api#handle")
    assert "  - in `default`: none of them\n  - in `kafka`: `KafkaSender`\n" in block + "\n"


# --- An inherited body (ruled 2026-10-22) ----------------------------------------------

ABSTRACT_SEND = COORDS + "com/acme/AbstractSender#send()."
LOCAL = COORDS + "com/acme/LocalSender#"
KAFKA_HEIR = COORDS + "com/acme/KafkaSender#"
LOCAL_ONLY = {"default": "true", "prod": "false", "staging": "false"}


def test_a_row_in_an_inherited_body_names_each_heir_as_a_route():
    """An outbound call in `AbstractSender#send`, which two `@Component` heirs run: the body's
    rows are its heirs' routes, each named by the heir class, and it exists where either does."""
    property_expression = (
        '{"having_value": "local", "keys": ["sender-type"], "match_if_missing": true}'
    )
    document = _document(
        endpoints=[_outbound(ABSTRACT_SEND)],
        bean_conditions=[
            *_condition(ABSTRACT_SEND, "property", property_expression, LOCAL_ONLY, via=LOCAL),
            *_condition(ABSTRACT_SEND, "profile", PROFILE_PROD, PROD_ONLY, via=KAFKA_HEIR),
        ],
        bean_presence=_presence(
            ABSTRACT_SEND, {"default": "true", "prod": "true", "staging": "false"}
        ),
        symbol_beans=[_belongs(ABSTRACT_SEND, ABSTRACT_SEND)],
    )
    block = _block(document, "AbstractSender#send")
    assert (
        "| `LocalSender` | the configuration key `sender-type` is `local` (or is absent) |"
    ) in block
    assert "| `KafkaSender` | the active profile matches one of: `prod` |" in block
    assert "holds in 2 of 3 environments — not in `staging`" in block


def test_a_row_in_an_inherited_body_no_bean_runs_says_it_is_not_decided():
    unresolved = {"default": "unresolved", "prod": "unresolved", "staging": "unresolved"}
    document = _document(
        endpoints=[_outbound(ABSTRACT_SEND)],
        bean_conditions=_condition(
            ABSTRACT_SEND,
            None,
            None,
            unresolved,
            bean_kind="inherited",
            resolution="unresolved",
            evidence="no bean of this module runs this inherited body",
        ),
        bean_presence=_presence(ABSTRACT_SEND, unresolved, "unresolved"),
        symbol_beans=[_belongs(ABSTRACT_SEND, ABSTRACT_SEND)],
    )
    block = _block(document, "AbstractSender#send")
    assert (
        "  - Exists only when: no bean of this module runs this inherited body — not decided\n"
    ) in block + "\n"
    assert "not evaluated by this analysis in any of the 3 environments" in block


# --- an open verdict says why; a framework-generated implementation is a candidate -------

APOLLO = "the active profiles here come from `${apollo_profile}`, which this module does not fill"


def test_a_row_open_in_some_environments_says_why_in_words():
    """Task 7b fix ruling 3: `not evaluated in …` names what left the verdict open — the
    evidence's reason, its JSON spelled as the document spells it."""
    handler = USERS + "all()."
    holds = {"default": "unresolved", "github": "unresolved", "kubernetes": "true"}
    presence = [
        {**row, "evidence": APOLLO if row["holds"] == "unresolved" else "compiler"}
        for row in _presence(USERS, holds)
    ]
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_condition(USERS, "profile", '{"expressions": ["kubernetes"]}', holds),
        bean_presence=presence,
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert f"holds in 1 of 3 environments; not evaluated in `default`, `github` — {APOLLO}" in block


FIVE = ("default", "h2", "hsqldb", "mysql", "postgres")
DEPLOYMENT_PROFILES = "active profiles are set by the deployment; "
OWN_DEFAULT = DEPLOYMENT_PROFILES + "this module's own default is `h2,spring-data-jpa`"


def _with_evidence(rows: list[dict[str, object]], evidence: object) -> list[dict[str, object]]:
    """`rows`, each carrying the evidence its environment names (one string for all)."""
    return [
        {
            **row,
            "evidence": evidence[row["environment"]] if isinstance(evidence, dict) else evidence,
        }
        for row in rows
    ]


def test_a_profile_bean_is_not_evaluated_in_any_environment_and_says_the_deployment_sets_them():
    """Spec 2026-10-23-deployment-set-conditions §3c, ruling 1: `@Profile("jpa")` is decided
    by which profiles the deployment activates, so it is open in every environment — the line
    keeps its shape (2026-10-22 §3) and its reason is the module's own default, once."""
    handler = USERS + "all()."
    unresolved = dict.fromkeys(FIVE, "unresolved")
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_with_evidence(
            _condition(
                USERS, "profile", '{"expressions": ["jpa"]}', unresolved, resolution="unresolved"
            ),
            OWN_DEFAULT,
        ),
        bean_presence=_with_evidence(_presence(USERS, unresolved, "unresolved"), OWN_DEFAULT),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "  - Of this module's environments: not evaluated by this analysis in any of the 5 "
        f"environments — {OWN_DEFAULT}\n"
    ) in block + "\n"
    assert "holds in" not in block


def test_a_bean_decided_by_its_own_environments_name_reads_decided_there_only():
    """`@Profile("h2")` holds in `h2` (the environment's own name) and nowhere else is
    decided: the deployment may or may not activate `h2` in the others."""
    handler = USERS + "all()."
    holds = {e: ("true" if e == "h2" else "unresolved") for e in FIVE}
    evidence = {e: ("compiler" if e == "h2" else OWN_DEFAULT) for e in FIVE}
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_with_evidence(
            _condition(USERS, "profile", '{"expressions": ["h2"]}', holds), evidence
        ),
        bean_presence=_with_evidence(_presence(USERS, holds), evidence),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "  - Of this module's environments: holds in 1 of 5 environments; not evaluated in "
        f"`default`, `hsqldb`, `mysql`, `postgres` — {OWN_DEFAULT}\n"
    ) in block + "\n"


def test_a_negated_profile_failing_in_its_own_environment_reads_as_not_there():
    """`@Profile("!h2")` fails in `h2` — the environment's own name decides it — and is open
    in the rest."""
    handler = USERS + "all()."
    holds = {e: ("false" if e == "h2" else "unresolved") for e in FIVE}
    evidence = {e: ("compiler" if e == "h2" else OWN_DEFAULT) for e in FIVE}
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_with_evidence(
            _condition(USERS, "profile", '{"expressions": ["!h2"]}', holds), evidence
        ),
        bean_presence=_with_evidence(_presence(USERS, holds), evidence),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "holds in 0 of 5 environments — not in `h2`; not evaluated in "
        f"`default`, `hsqldb`, `mysql`, `postgres` — {OWN_DEFAULT}"
    ) in block


def test_a_module_that_activates_no_profile_says_so_as_the_reason():
    handler = USERS + "all()."
    unresolved = dict.fromkeys(ENVIRONMENTS, "unresolved")
    reason = DEPLOYMENT_PROFILES + "this module activates none"
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_with_evidence(
            _condition(USERS, "profile", PROFILE_PROD, unresolved, resolution="unresolved"), reason
        ),
        bean_presence=_with_evidence(_presence(USERS, unresolved, "unresolved"), reason),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert ("not evaluated by this analysis in any of the 3 environments — " + reason) in block


def test_a_property_condition_names_each_environments_configured_value():
    """The property's value differs per environment, so each environment's reason is stated
    with it — the value having been masked by its key where the verdict was written."""
    handler = USERS + "all()."
    unresolved = dict.fromkeys(ENVIRONMENTS, "unresolved")
    evidence = {
        "default": "`billing.enabled` is set by the deployment; this module's `default` "
        "configuration sets nothing",
        "prod": "`billing.enabled` is set by the deployment; this module's `prod` "
        "configuration sets `false`",
        "staging": "`billing.enabled` is set by the deployment; this module's `staging` "
        "configuration sets `false`",
    }
    expression = '{"having_value": "true", "keys": ["billing.enabled"], "match_if_missing": false}'
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_with_evidence(
            _condition(USERS, "property", expression, unresolved, resolution="unresolved"),
            evidence,
        ),
        bean_presence=_with_evidence(_presence(USERS, unresolved, "unresolved"), evidence),
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "not evaluated by this analysis in any of the 3 environments; in `default` — "
        f"{evidence['default']}; in `prod` — {evidence['prod']}; in `staging` — "
        f"{evidence['staging']}"
    ) in block


@pytest.mark.pins("conditions.a-QUOTED-value-is-masked-by-the-modules-own-rules-at-every-exit")
@pytest.mark.parametrize(
    "rules",
    [
        RedactionRules(key_patterns=("billing",)),
        RedactionRules(value_patterns=("^kept-quiet-7$",)),
    ],
    ids=["key-pattern", "value-pattern"],
)
def test_a_quoted_configured_value_is_masked_by_the_modules_own_rules_in_the_document(
    rules: RedactionRules,
):
    """Final review, Important: the evidence is masked where it is written by the built-ins
    alone, so a key the module's `.sextant.yml` names a secret (`billing`), or a value its
    value pattern matches, reached the conditions line and a trace's candidate line in the
    clear — and through the document, the enrichment brief. Both lines mask it under the
    module's own rules, the redactor this exit is handed."""
    handler = USERS + "all()."
    kafka_send, redis_send = KAFKA + "send().", REDIS + "send()."
    unresolved = {"prod": "unresolved"}
    evidence = (
        "`billing.enabled` is set by the deployment; this module's `prod` configuration sets "
        "`kept-quiet-7`"
    )
    expression = '{"having_value": "true", "keys": ["billing.enabled"], "match_if_missing": false}'
    report = ResolveReport(
        facts_loaded=1,
        coverage={"documents": 1},
        endpoints=[_inbound(handler)],
        bean_conditions=_with_evidence(
            _condition(USERS, "property", expression, unresolved, resolution="unresolved"),
            evidence,
        ),
        bean_presence=_with_evidence(_presence(USERS, unresolved, "unresolved"), evidence),
        symbol_beans=[_belongs(handler, USERS)],
        candidate_presence=_with_evidence(
            [
                *_candidate(kafka_send, KAFKA, unresolved, "unresolved"),
                *_candidate(redis_send, REDIS, {"prod": "true"}),
            ],
            evidence,
        ),
    )
    document = render_module_document(
        MODULE,
        report,
        "a3f91c",
        traces=[_narrowed_trace(kafka_send, redis_send)],
        redactor=Redactor.from_rules(rules),
    )

    masked = evidence.replace("`kept-quiet-7`", f"`{REDACTED}`")
    assert f"not evaluated by this analysis in any of the 1 environments — {masked}" in (
        _block(document, "Users#all")
    )
    assert f"  - not evaluated in `prod`: `KafkaSender` — {masked}" in _block(
        document, "Api#handle"
    )
    assert "kept-quiet-7" not in document


def test_a_condition_not_evaluated_is_named_not_quoted_as_json():
    handler = USERS + "all()."
    unresolved = {"default": "unresolved", "prod": "unresolved"}
    expression = '{"annotation": "org/springframework/context/annotation/Conditional#", "args": {}}'
    presence = [
        {**row, "evidence": "a condition this analysis does not evaluate: " + expression}
        for row in _presence(USERS, unresolved, "unresolved")
    ]
    document = _document(
        endpoints=[_inbound(handler)],
        bean_conditions=_condition(USERS, "other", expression, unresolved, resolution="unresolved"),
        bean_presence=presence,
        symbol_beans=[_belongs(handler, USERS)],
    )
    block = _block(document, "Users#all")
    assert (
        "not evaluated by this analysis in any of the 2 environments — a condition this "
        "analysis does not evaluate: `@Conditional`"
    ) in block


def test_a_framework_generated_implementation_answers_a_call_beside_the_classes():
    """CP-46: `SpringDataOwnerRepository` is an interface Spring Data implements at run time.
    Its `candidate_presence` rows carry no `callee`; the site names it as the framework's
    implementation, says where it exists, and says why it is open where it is."""
    jdbc = COORDS + "com/acme/JdbcOwnerRepositoryImpl#send()."
    proxy = COORDS + "com/acme/SpringDataOwnerRepository#"
    trace = _narrowed_trace(jdbc, target="com/acme/OwnerRepository#send().")
    opened = (
        "named only in the base's `spring.profiles.active`; the activation selecting this "
        "environment decides it"
    )
    document = _traced(
        trace,
        candidate_presence=[
            *_candidate(
                jdbc,
                COORDS + "com/acme/JdbcOwnerRepositoryImpl#",
                {"default": "false", "mysql": "false"},
            ),
            {**_candidate(None, proxy, {"default": "true"})[0], "callee": None},  # type: ignore[arg-type]
            {
                **_candidate(None, proxy, {"mysql": "unresolved"}, "unresolved")[0],  # type: ignore[arg-type]
                "evidence": opened,
            },
        ],
    )
    block = _block(document, "Api#handle")
    assert (
        "  - `Api#send` calls `OwnerRepository#send`, answered by one of: `JdbcOwnerRepositoryImpl`, "
        "a framework-generated implementation of `SpringDataOwnerRepository`\n"
        "  - in `default`: a framework-generated implementation of `SpringDataOwnerRepository`\n"
        "  - not evaluated in `mysql`: a framework-generated implementation of "
        f"`SpringDataOwnerRepository` — {opened}\n"
    ) in block + "\n"


def test_a_resolved_call_into_an_interface_only_the_framework_implements_names_it():
    """A call whose named method no class of the module implements is RESOLVED to the
    boundary; where an interface bean's implementation answers it, the site says so rather
    than reading as answered by nothing."""
    proxy = COORDS + "com/acme/SpringDataOwnerRepository#"
    narrowed = _narrowed_trace(COORDS + "com/acme/Unused#send().")
    boundary = replace(
        narrowed.steps[1],
        callee=None,
        resolution=Resolution.RESOLVED,
        target="com/acme/OwnerRepository#send().",
    )
    trace = replace(narrowed, steps=(narrowed.steps[0], boundary))
    rows = [{**row, "callee": None} for row in _candidate(None, proxy, {"default": "true"})]  # type: ignore[arg-type]
    block = _block(_traced(trace, candidate_presence=rows), "Api#handle")
    assert (
        "  - `Api#send` calls `OwnerRepository#send`, answered by one of: "
        "a framework-generated implementation of `SpringDataOwnerRepository`\n"
    ) in block + "\n"


@pytest.mark.pins("render.a-NARROWED-site-states-its-candidates-per-environment")
def test_a_site_every_candidate_of_which_exists_everywhere_gets_no_environment_lines():
    """An unconditional Spring Data repository (jhipster) holds `true`, `resolved` in every
    environment: the "answered by one of" line already says it, and one line per environment
    would repeat it. A site with even one candidate that varies keeps its lines."""
    proxy = COORDS + "com/acme/OwnerRepository#"
    trace = _narrowed_trace(
        COORDS + "com/acme/Unused#send().", target="com/acme/OwnerRepository#send()."
    )
    rows = [
        {**row, "callee": None}
        for row in _candidate(None, proxy, {"default": "true", "prod": "true"})  # type: ignore[arg-type]
    ]
    block = _block(_traced(trace, candidate_presence=rows), "Api#handle")
    assert "answered by one of: a framework-generated implementation of `OwnerRepository`" in block
    assert "  - in `" not in block
    assert "not evaluated" not in block


def test_a_reason_every_candidate_of_a_line_shares_is_said_once():
    """`h2` and `mysql` leave both candidates open for the SAME reason: the line names both
    candidates, then the reason once, joined by one dash; the reason carries its own clause
    break as a semicolon, so a line holds no second dash. Candidates with different reasons
    keep each reason beside its candidate."""
    kafka_send, redis_send = KAFKA + "send().", REDIS + "send()."
    shared = (
        "named only in the base's `spring.profiles.active`; the activation selecting this "
        "environment decides it"
    )
    other = (
        "the active profiles here come from `${apollo_profile}`, which this module does not fill"
    )

    def open_in(callee: str, bean: str, **reasons: str) -> list[dict[str, object]]:
        return [
            {**row, "evidence": reasons[str(row["environment"])]}
            for row in _candidate(callee, bean, dict.fromkeys(reasons, "unresolved"), "unresolved")
        ]

    document = _traced(
        _narrowed_trace(kafka_send, redis_send),
        candidate_presence=[
            *open_in(kafka_send, KAFKA, h2=shared, mysql=shared, pg=shared),
            *open_in(redis_send, REDIS, h2=shared, mysql=shared, pg=other),
        ],
    )
    block = _block(document, "Api#handle") + "\n"
    assert f"  - not evaluated in `h2`, `mysql`: `KafkaSender`, `RedisSender` — {shared}\n" in block
    assert (
        f"  - not evaluated in `pg`: `KafkaSender` — {shared}; `RedisSender` — {other}\n" in block
    )
    assert block.count("`h2`, `mysql`") == 1


@pytest.mark.pins("schedules.the-DOCUMENT-states-a-schedules-configured-values")
@pytest.mark.pins("render.OUTBOUND-rows-and-schedules-state-their-condition")
def test_a_conditional_placeholder_job_states_its_configured_value_first_then_its_conditions():
    """A `@ConditionalOnProperty` scheduler whose job reads its cron from configuration: one
    detail block, headed by the job's whole identity, says first what this repository
    configures for the schedule per environment and then where the bean exists — the
    configured line is the job's own, the conditions its bean's."""
    handler = JOBS + "nightly()."
    cron = "${jobs.nightly.cron}"
    expression = '{"having_value": "true", "keys": ["jobs.enabled"], "match_if_missing": false}'
    document = _document(
        scheduled_work=[
            {
                "handler": handler,
                "trigger": "cron",
                "name": None,
                "expression": cron,
                "expression_source": None,
                "resolution": "unresolved",
                "evidence": "compiler",
                "catalog_id": "spring-scheduling",
            }
        ],
        resolved_schedules=[
            {
                "handler": handler,
                "trigger": "cron",
                "name": None,
                "expression": cron,
                "environment": environment,
                "keys": '["jobs.nightly.cron"]',
                "value": value,
                "unresolved_reason": None if value else "external",
                "unresolved_detail": None if value else "jobs.nightly.cron is not set",
            }
            for environment, value in (
                ("default", "0 0 1 * * *"),
                ("prod", "0 0 1 * * *"),
                ("staging", None),
            )
        ],
        bean_conditions=_condition(JOBS, "property", expression, PROD_ONLY),
        bean_presence=_presence(JOBS, PROD_ONLY),
        symbol_beans=[_belongs(handler, JOBS)],
    )
    assert _block(document, "Jobs#nightly") == (
        f"- `com/acme/Jobs#nightly().` — cron `{cron}`\n"
        "  - as configured in this repository: `0 0 1 * * *` in `default`, `prod`; "
        "not set in `staging` (external: jobs.nightly.cron is not set)\n"
        "  - Exists only when: the configuration key `jobs.enabled` is `true`\n"
        f"{OF_ENVIRONMENTS}\n"
    )


def _existence(route: int, test: str, holds: bool, position: int = 0) -> dict[str, object]:
    """One `endpoint_existence` row of the row numbered 7 (OI-368)."""
    return {
        "row_id": 7,
        "route": route,
        "position": position,
        "via": "app/main#<clinit>",
        "kind": "test",
        "expression": json.dumps({"holds": holds, "reads": [], "test": test}, sort_keys=True),
        "environment": "default",
        "holds": "unresolved",
        "resolution": "unresolved",
        "evidence": f"a condition this analysis does not evaluate: `{test}`",
    }


def test_a_row_registered_under_an_undecided_test_is_not_evaluated():
    """OI-368: a route whose registering calls run only under tests the analysis does not
    decide states the tests, each as the code writes it with the arm it is in, and that it is
    not evaluated in any environment — read off the row's own `endpoint_existence` rows."""
    document = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[
            _existence(0, "settings.DEBUG", True, 0),
            _existence(0, "not os.path.exists('/static')", False, 1),
        ],
    )
    block = _block(document, "Users#status")
    # Outermost first (review Minor 10): the caller's test, then the helper's early return.
    assert (
        "  - Exists only when: the code's test `settings.DEBUG` is true and the code's test "
        "`not os.path.exists('/static')` is false, not evaluated"
    ) in block
    assert (
        "  - Of this module's environments: not evaluated by this analysis in any of the 1 "
        "environments — a condition this analysis does not evaluate: "
        "`not os.path.exists('/static')`; a condition this analysis does not evaluate: "
        "`settings.DEBUG`"
    ) in block


def test_a_row_registered_two_ways_under_two_tests_states_both():
    document = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[_existence(0, "a", True), _existence(1, "b", False)],
    )
    block = _block(document, "Users#status")
    assert (
        "  - Exists only when: (the code's test `a` is true) or (the code's test `b` is false), "
        "not evaluated"
    ) in block


def test_a_condition_on_a_keys_value_reads_as_a_property_condition():
    """A condition that states the value a configuration key has (`having_value`; the
    routes of a Django root, ruling R3 of 2026-11-25) is said in the property condition's
    words, before the code's test it is joined with."""
    held = {
        **_existence(0, "ROOT_URLCONF == 'shop.urls'", True, 0),
        "kind": "property",
        "expression": json.dumps(
            {
                "holds": True,
                "reads": ["ROOT_URLCONF"],
                "test": "ROOT_URLCONF == 'shop.urls'",
                "keys": ["ROOT_URLCONF"],
                "having_value": "shop.urls",
            },
            sort_keys=True,
        ),
    }
    document = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[held, _existence(0, "settings.DEBUG", True, 1)],
    )
    assert (
        "  - Exists only when: the configuration key `ROOT_URLCONF` is `shop.urls` and the "
        "code's test `settings.DEBUG` is true, not evaluated"
    ) in _block(document, "Users#status")


def _root_condition(row_id: int, root: str, holds: str = "unresolved") -> dict[str, object]:
    """The one `endpoint_existence` row of a route reached through the root `root`."""
    test = f"ROOT_URLCONF == '{root}'"
    return {
        **_existence(0, test, True),
        "row_id": row_id,
        "kind": "property",
        "holds": holds,
        "expression": json.dumps(
            {
                "holds": True,
                "reads": ["ROOT_URLCONF"],
                "test": test,
                "keys": ["ROOT_URLCONF"],
                "having_value": root,
            },
            sort_keys=True,
        ),
    }


def test_the_condition_of_a_root_is_printed_one_time_for_its_routes():
    """Ruled 2026-11-25 (Q3, C): the condition "`ROOT_URLCONF` is `shop.urls`" is on every
    row in the data; the document states it one time, for the routes that have it. Such a
    route states only the conditions it has besides (weblate: `not URL_PREFIX` on each). A
    route of another root, or of none, says the common condition does not apply."""

    def at(path: str, row_id: int) -> dict[str, object]:
        return {**_inbound(USERS + "status()."), "path": path, "row_id": row_id}

    document = _document(
        endpoints=[at("/a", 7), at("/b", 8), at("/jobs", 9), at("/free", 10)],
        endpoint_existence=[
            _root_condition(7, "shop.urls"),
            _root_condition(8, "shop.urls"),
            {**_existence(0, "settings.DEBUG", True, 1), "row_id": 8},
            _root_condition(9, "jobs.urls"),
        ],
    )

    said = "the configuration key `ROOT_URLCONF` is `shop.urls`"
    assert document.count(said) == 1
    common = _block(document, "2 endpoints have one condition in common")
    assert f"  - Exists only when: {said}, not evaluated" in common
    assert "  - Of this module's environments:" in common
    assert "  - " not in _block(document, "GET /a`")
    assert (
        "  - Exists only when: the code's test `settings.DEBUG` is true, not evaluated"
    ) in _block(document, "GET /b`")
    other = _block(document, "GET /jobs`")
    assert "  - Common condition: does not apply; its own conditions follow" in other
    assert "the configuration key `ROOT_URLCONF` is `jobs.urls`" in other
    free = _block(document, "GET /free`")
    assert "  - Common condition: does not apply\n" in free + "\n" and "Exists" not in free


def test_a_route_of_a_root_never_reads_as_existing_where_the_root_does_not_hold():
    """bookwyrm's two settings modules: the root holds in one and not in the other. A route
    with one more test, true in both, states that test alone, and its verdict is still of
    all its conditions: it exists in 1 of 2 environments, never "2 of 2" (review of
    2026-11-26). A route whose root no environment decides is no member: one statement must
    be true of each of its routes."""

    def root(row_id: int, holds: tuple[str, str] = ("true", "false")) -> list[dict[str, object]]:
        return [
            {**_root_condition(row_id, "shop.urls", held), "environment": environment}
            for environment, held in zip(("shop.settings", "worker.settings"), holds, strict=True)
        ]

    document = _document(
        endpoints=[
            {**_inbound(USERS + "status()."), "path": f"/{row_id}", "row_id": row_id}
            for row_id in (7, 8, 9)
        ],
        endpoint_existence=[
            *root(7),
            *root(8),
            *(
                {
                    **_existence(0, "settings.DEBUG", True, 1),
                    "row_id": 8,
                    "environment": environment,
                    "holds": "true",
                }
                for environment in ("shop.settings", "worker.settings")
            ),
            *root(9, ("unresolved", "unresolved")),
        ],
    )

    assert "2 endpoints have one condition in common" in document
    member = _block(document, "GET /8`")
    assert "  - Exists only when: the code's test `settings.DEBUG` is true" in member
    assert "holds in 1 of 2 environments" in member and "2 of 2" not in member
    apart = _block(document, "GET /9`")
    assert "  - Common condition: does not apply; its own conditions follow" in apart
    assert "the configuration key `ROOT_URLCONF` is `shop.urls`, not evaluated" in apart


def test_two_conditions_as_many_routes_share_give_one_document():
    """A tie is broken by the condition's own text, not by the order a set gives."""

    def both(row_id: int) -> list[dict[str, object]]:
        return [
            _root_condition(row_id, "a.urls"),
            {**_root_condition(row_id, "b.urls"), "position": 1},
        ]

    document = _document(
        endpoints=[
            {**_inbound(USERS + "status()."), "path": f"/{row_id}", "row_id": row_id}
            for row_id in (7, 8)
        ],
        endpoint_existence=[*both(7), *both(8)],
    )
    common = _block(document, "2 endpoints have one condition in common")
    assert "`ROOT_URLCONF` is `b.urls`" in common and "a.urls" not in common


def test_a_route_one_alternative_reaches_under_the_root_alone_states_no_more():
    """Reached two ways, one under the root alone: the root is all it needs."""
    document = _document(
        endpoints=[
            {**_inbound(USERS + "status()."), "path": f"/{row_id}", "row_id": row_id}
            for row_id in (7, 8)
        ],
        endpoint_existence=[
            _root_condition(7, "shop.urls"),
            _root_condition(8, "shop.urls"),
            {**_root_condition(8, "shop.urls"), "route": 1},
            {**_existence(1, "settings.DEBUG", True, 1), "row_id": 8},
        ],
    )
    assert "  - " not in _block(document, "GET /8`")


def test_a_root_condition_one_route_alone_has_stays_in_its_block():
    document = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[_root_condition(7, "shop.urls")],
    )
    assert "`ROOT_URLCONF` is `shop.urls`" in _block(document, "Users#status")
    assert "condition in common" not in document


def test_a_test_decided_in_an_environment_states_where_the_row_exists():
    """A test on a setting is decided in an environment whose settings module fixes the key
    (ruling R3 of 2026-11-25): the row's line says where it exists, where it does not and
    where it is not evaluated, as a conditional bean's does."""

    def row(environment: str, holds: str) -> dict[str, object]:
        return {
            **_existence(0, "settings.DEBUG", True),
            "kind": "property",
            "environment": environment,
            "holds": holds,
            "resolution": "unresolved" if holds == "unresolved" else "resolved",
            "evidence": f"`DEBUG` is set by the deployment; this module's `{environment}` "
            "configuration sets `x`",
        }

    document = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[row("a", "true"), row("b", "false"), row("c", "unresolved")],
    )
    block = _block(document, "Users#status")
    assert "  - Exists only when: the code's test `settings.DEBUG` is true, not evaluated" in block
    assert "  - Of this module's environments: holds in 1 of 3 environments — not in `b`; " in block
    assert "not evaluated in `c`" in block

    decided = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[row("a", "true"), row("b", "false")],
    )
    block = _block(decided, "Users#status")
    assert "  - Exists only when: the code's test `settings.DEBUG` is true\n" in block + "\n"
    assert "  - Of this module's environments: holds in 1 of 2 environments — not in `b`" in block


def test_a_row_with_no_existence_rows_has_no_condition_lines():
    document = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[{**_existence(0, "a", True), "row_id": 8}],
    )
    assert "Exists only when" not in _block(document, "Users#status")


def test_alternatives_are_in_their_numbered_order():
    """Review Minor 10: alternative 2 before alternative 10."""
    document = _document(
        endpoints=[{**_inbound(USERS + "status()."), "row_id": 7}],
        endpoint_existence=[_existence(10, "ten", True), _existence(2, "two", True)],
    )
    assert "(the code's test `two` is true) or (the code's test `ten` is true)" in _block(
        document, "Users#status"
    )
