"""Tests for the `scheduled_chain` engine (D02 §2's `scheduled_chain` style; Quartz spec
2026-10-28 §3a, §3b): one `scheduled_work` entry per `newTrigger()` root, with its kind,
its name and its schedule.

Most read `fixtures/orders-quartz`, analysed once through `module analyze`, because the
shapes that matter cross methods — a cron from a getter two calls away, a schedule builder
handed through a helper — and the value walk is what crosses them. The two shapes the
fixture does not hold (a name with no group, two identical unnamed triggers) are hand-built
facts in the `test_call_engines.py` style. The job a trigger runs is found from whatever
pairs them (§3c): `forJob(...)` on the chain, or a `scheduleJob(job, trigger)` the value walk
reaches, and the handler is the body the JVM's dispatch rule picks for the job class.
"""

from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner
from resolving import derive_endpoints, value_index

from fixture_build import FIXTURES, compile_fixture
from flow_facts import straight_line
from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines import scheduled_chain
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.passes.roots import record_roots
from sextant.application.resolve.shapes.chain_entries import chain_words
from sextant.application.resolve.shapes.chains import configuring_calls
from sextant.application.resolve.values import producers_of, terms
from sextant.cli.app import cli
from sextant.domain.closed_sets import OriginTier
from sextant.domain.factfile import write_fact_file
from sextant.domain.facts import (
    CallArgument,
    CallSiteFact,
    CallTarget,
    Document,
    MethodReturnFact,
    SymbolFact,
)
from sextant.domain.symbols import method_descriptor
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

QUARTZ = FIXTURES / "orders-quartz"
CAPABILITIES = {"call_site", "string_constants", "chain_reconstruction"}

TRIGGER_BUILDER = "org/quartz/TriggerBuilder#"
CRON_BUILDER = "org/quartz/CronScheduleBuilder#"


def _catalogs() -> list[Catalog]:
    return YamlCatalogSource(catalogs_dir()).load()


def _quartz(catalogs: list[Catalog]) -> Catalog:
    return next(catalog for catalog in catalogs if catalog.id == "quartz")


@pytest.fixture(scope="module")
def analyzed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`orders-quartz`, analysed once the way a user analyses it."""
    workspace_dir = tmp_path_factory.mktemp("quartz-chains")
    compile_fixture(QUARTZ)
    result = CliRunner().invoke(
        cli, ["module", "analyze", str(QUARTZ), "--workspace", str(workspace_dir)]
    )
    assert result.exit_code == 0, result.output
    return workspace_dir / "workspace.duckdb"


def _entries_in(analyzed: Path, method: str) -> list[dict]:
    """The rows the engine derives from the `newTrigger()` chains in `method`
    (`Class#method`), in the walk's order."""
    catalogs = _catalogs()
    workspace = DuckDbWorkspace(analyzed)
    try:
        entries = scheduled_chain.entries(Resolve(workspace, catalogs), _quartz(catalogs))
    finally:
        workspace.close()
    return [entry.row for entry in entries if f"/{method}(" in entry.caller]


def test_each_new_trigger_is_one_entry(analyzed: Path):
    """`QuartzConfig` builds four triggers, one per `newTrigger()`; its two `newJob()` chains
    are no triggers. Every one names its job, so every one has a handler (re-pinned
    2026-10-29, Task 10: the handler was NULL before the job was looked for)."""
    rows = [
        row
        for method in ("sweepEvery30s", "sweepNightly", "auditTrigger", "officeHours")
        for row in _entries_in(analyzed, f"QuartzConfig#{method}")
    ]
    assert len(rows) == 4, rows
    assert {row["trigger"] for row in rows} == {"simple", "cron", "dailyTimeInterval"}
    assert all(row["handler"] is not None and row["catalog_id"] == "quartz" for row in rows)
    assert _entries_in(analyzed, "QuartzConfig#sweepDetail") == []


@pytest.mark.declines("quartz")
@pytest.mark.pins("quartz.a-REBUILT-trigger-is-not-an-entry")
def test_a_rebuilt_trigger_is_not_an_entry(analyzed: Path):
    """`updateJob` reschedules an existing trigger through `trigger.getTriggerBuilder()`: the
    same trigger with a new schedule, not a new one (ruling 3), so no entry."""
    assert _entries_in(analyzed, "RowScheduler#updateJob") == []


def test_a_cron_literal_is_resolved_verbatim(analyzed: Path):
    [row] = _entries_in(analyzed, "QuartzConfig#sweepNightly")
    assert (row["trigger"], row["name"], row["expression"], row["resolution"]) == (
        "cron",
        "orders.nightly",
        "0 0 2 * * ?",
        "resolved",
    )
    assert row["expression_source"] is None


def test_a_configured_cron_is_unresolved_and_gets_resolved_schedules(analyzed: Path):
    """`cronSchedule(sweepCron)` with `@Value("${orders.sweep.cron}") String sweepCron`: the
    placeholder verbatim, `unresolved`, and the repository's own value beside it."""
    [row] = _entries_in(analyzed, "QuartzConfig#auditTrigger")
    assert (row["trigger"], row["name"], row["expression"], row["resolution"]) == (
        "cron",
        None,
        "${orders.sweep.cron}",
        "unresolved",
    )
    workspace = DuckDbWorkspace(analyzed)
    try:
        values = [
            value["value"]
            for value in workspace.query("resolved_schedules")
            if value["expression"] == "${orders.sweep.cron}"
        ]
    finally:
        workspace.close()
    assert values == ["0 */5 * * * ?"], values


def test_a_simple_chain_is_its_text(analyzed: Path):
    """A schedule that is not `cronSchedule(String)` is its builder chain as written
    (ruling 4), a nested builder argument and javac's boxed weekday constants included."""
    [simple] = _entries_in(analyzed, "QuartzConfig#sweepEvery30s")
    assert (simple["trigger"], simple["name"], simple["expression"], simple["resolution"]) == (
        "simple",
        "orders.every30s",
        "simpleSchedule().withIntervalInSeconds(30).repeatForever()",
        "resolved",
    )
    [daily] = _entries_in(analyzed, "QuartzConfig#officeHours")
    assert (daily["trigger"], daily["expression"], daily["resolution"]) == (
        "dailyTimeInterval",
        (
            "dailyTimeIntervalSchedule().onDaysOfTheWeek(3, 5)"
            ".startingDailyAt(TimeOfDay.hourAndMinuteOfDay(9, 0)).withIntervalInHours(1)"
        ),
        "resolved",
    )


@pytest.mark.pins("values.a-branch-of-calls-on-one-receiver-passes-through")
def test_a_builder_through_a_branching_helper_is_followed_to_its_root(analyzed: Path):
    """The RuoYi shape. `createJob` hands `withSchedule` the result of `misfire(row,
    builder)`, whose body branches between two calls on its parameter. Both branches are
    builder calls on ONE receiver, so the chain reader passes through to it, in the calling
    context it came through, and reaches `cronSchedule(row.getCron())`: `cron`, read at
    runtime from the getter (re-pinned 2026-10-29, fix round 1: it stopped at the branch and
    named no source)."""
    [row] = _entries_in(analyzed, "RowScheduler#createJob")
    assert (row["trigger"], row["name"], row["expression"], row["resolution"]) == (
        "cron",
        None,
        None,
        "partial",
    )
    assert "OrderJobRow#getCron(" in str(row["expression_source"]), row


@pytest.mark.pins("values.a-passed-through-branch-keeps-its-calling-context")
def test_a_passed_through_branch_stays_in_its_calling_context(analyzed: Path):
    """`misfire` is called from `createJob` AND from `updateJob`, each with its own
    `cronSchedule(row.getCron())`. Walked from `createJob`'s trigger, its parameter is the
    argument at `createJob`'s call alone: the chain is `createJob`'s `cronSchedule`, never
    `updateJob`'s rebuilt trigger's."""
    workspace = DuckDbWorkspace(analyzed)
    try:
        index = value_index(workspace)
        [with_schedule] = [
            site
            for (caller, _), site in index.sites.items()
            if "/RowScheduler#createJob(" in caller and site["name"] == "withSchedule"
        ]
        builders = {
            (str(site["owner"]), str(site["name"]))
            for site in index.sites.values()
            if site["owner"] == CRON_BUILDER
        }
        producers = producers_of(index, with_schedule, 0, builders, along_receivers=True)
    finally:
        workspace.close()
    assert [
        [(caller.split("/")[-1].split("(")[0], ordinal) for caller, ordinal in p.chain]
        for p in producers
    ] == [[("RowScheduler#createJob", 7)]]
    assert producers[0].rooted and producers[0].inexact


@pytest.mark.pins("quartz.a-runtime-cron-is-PARTIAL-not-dropped")
def test_a_cron_from_a_row_getter_is_partial_with_its_source(analyzed: Path):
    """`register` reads `row.getCron()` and hands it to `buildTrigger(cron)`, which calls
    `cronSchedule(cron)`: the walk crosses the parameter and stops at the getter, whose value
    is a runtime row's (ruling 2). The entry stays, `partial`, naming the getter."""
    [row] = _entries_in(analyzed, "TriggerFactory#buildTrigger")
    assert (row["trigger"], row["expression"], row["resolution"]) == ("cron", None, "partial")
    assert "OrderJobRow#getCron(" in str(row["expression_source"]), row


# --- hand-built facts: the two shapes the fixture does not hold ---------------------------


def _document() -> Document:
    return Document(
        document_id="doc_1",
        relative_path="com/acme/jobs/Triggers.java",
        module_id="com.acme:jobs",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )


def _site(
    caller: str,
    ordinal: int,
    owner: str,
    name: str,
    descriptor: str,
    *,
    receiver: int | None = None,
    result: int | None = None,
    arguments: tuple[CallArgument, ...] = (),
) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=owner, name=name, descriptor=descriptor),
        invoke_kind="static" if receiver is None else "virtual",
        ordinal=ordinal,
        receiver=receiver,
        result=result,
        arguments=list(arguments),
    )


def _cron_trigger(caller: str, *identity: str) -> list[CallSiteFact]:
    """`newTrigger()[.withIdentity(…identity)].withSchedule(cronSchedule("0 0 * * * ?"))
    .build()` in `caller`, as javac emits it."""
    builder = "Lorg/quartz/TriggerBuilder;"
    sites = [_site(caller, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1)]
    current = 1
    if identity:
        strings = "Ljava/lang/String;" * len(identity)
        sites.append(
            _site(
                caller,
                1,
                TRIGGER_BUILDER,
                "withIdentity",
                f"({strings}){builder}",
                receiver=current,
                result=2,
                arguments=tuple(CallArgument(kind="string", value=part) for part in identity),
            )
        )
        current = 2
    sites += [
        _site(
            caller,
            2,
            CRON_BUILDER,
            "cronSchedule",
            "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
            result=3,
            arguments=(CallArgument(kind="string", value="0 0 * * * ?"),),
        ),
        _site(
            caller,
            3,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){builder}",
            receiver=current,
            result=4,
            arguments=(CallArgument(kind="unresolved", source=3),),
        ),
        _site(caller, 4, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=4, result=5),
    ]
    return sites


def _scheduled(
    tmp_path: Path,
    facts: list[CallSiteFact],
    catalog: Catalog | None = None,
    roots: list[str] | None = None,
) -> list[dict]:
    """The `scheduled_work` rows `facts` derive; with `roots` given, the handlers of the
    scheduled roots are appended to it."""
    write_fact_file(tmp_path / "facts" / "Triggers.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    try:
        workspace.load_facts(tmp_path / "facts")
        record_return_flows(workspace)
        record_call_edges(workspace)
        catalog = catalog if catalog is not None else _quartz(_catalogs())
        skipped = derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
        assert skipped == []
        if roots is not None:
            record_roots(workspace)
            roots.extend(
                str(root["handler"])
                for root in workspace.query("roots")
                if root["root_kind"] == "scheduled"
            )
        return workspace.query("scheduled_work")
    finally:
        workspace.close()


def test_a_name_without_a_group_takes_the_default_group(tmp_path: Path):
    """`withIdentity("x")`: Quartz's `Key` puts a key with no group in `DEFAULT` (CP-55 rows
    10-18), and the name is written `group.name`."""
    [row] = _scheduled(tmp_path, _cron_trigger("com/acme/jobs/Triggers#hourly().", "x"))
    assert (row["name"], row["trigger"], row["expression"]) == ("DEFAULT.x", "cron", "0 0 * * * ?")


def test_two_unnamed_triggers_are_two_rows(tmp_path: Path):
    """Two `newTrigger()` chains with the same schedule and no name are two triggers (ruling
    3), even with every column equal: nothing collapses them."""
    rows = _scheduled(
        tmp_path,
        _cron_trigger("com/acme/jobs/Triggers#first().")
        + _cron_trigger("com/acme/jobs/Triggers#second()."),
    )
    assert [(row["name"], row["trigger"], row["expression"]) for row in rows] == [
        (None, "cron", "0 0 * * * ?"),
        (None, "cron", "0 0 * * * ?"),
    ]


_MODULE = "sextant-jvm maven com.acme/jobs 1.0.0 "
_TRIGGERS = "com/acme/jobs/Triggers#"
_SIMPLE = "org/quartz/SimpleScheduleBuilder#"
_SIMPLE_TYPE = "Lorg/quartz/SimpleScheduleBuilder;"
_TRIGGER_TYPE = "Lorg/quartz/TriggerBuilder;"


def _method_symbol(name: str, jvm: str) -> SymbolFact:
    return SymbolFact(
        document_id="doc_1",
        symbol=_MODULE + method_descriptor(_TRIGGERS, name, jvm),
        construct_kind="method",
        enclosing=_MODULE + _TRIGGERS,
    )


def _scheduled_with(caller: str, builder: list, schedule_source: int) -> list:
    """`newTrigger().withSchedule(<value schedule_source>).build()` in `caller`, after the
    `builder` sites that make the schedule (ordinals 1.., values 2..)."""
    return [
        _site(caller, 0, TRIGGER_BUILDER, "newTrigger", f"(){_TRIGGER_TYPE}", result=1),
        *builder,
        _site(
            caller,
            20,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){_TRIGGER_TYPE}",
            receiver=1,
            result=21,
            arguments=(CallArgument(kind="unresolved", source=schedule_source),),
        ),
        _site(
            caller, 21, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=21, result=22
        ),
    ]


def test_a_builder_chain_continued_on_a_helpers_parameter_is_written_whole(tmp_path: Path):
    """`withSchedule(forever(simpleSchedule().withIntervalInSeconds(30)))` with `forever(b)`
    returning `b.repeatForever()`: the chain's last call is on the helper's PARAMETER, so its
    root is in the caller. The reader continues through that receiver in the calling context
    and the chain is written whole, across the two methods. Nothing pairs the trigger with a
    job, so the row is `partial` (§3a: `resolved` needs the handler too; re-pinned 2026-10-29,
    Task 10)."""
    forever_jvm = f"({_SIMPLE_TYPE}){_SIMPLE_TYPE}"
    helper = _MODULE + method_descriptor(_TRIGGERS, "forever", forever_jvm)
    caller = _MODULE + method_descriptor(_TRIGGERS, "every30s", "()Lorg/quartz/Trigger;")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        _method_symbol("forever", forever_jvm),
        _method_symbol("every30s", "()Lorg/quartz/Trigger;"),
        CallSiteFact(
            document_id="doc_1",
            caller=helper,
            target=CallTarget(owner=_SIMPLE, name="repeatForever", descriptor=f"(){_SIMPLE_TYPE}"),
            invoke_kind="virtual",
            ordinal=0,
            receiver_parameter=0,
            result=2,
        ),
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=2),
        ),
        *_scheduled_with(
            caller,
            [
                _site(caller, 1, _SIMPLE, "simpleSchedule", f"(){_SIMPLE_TYPE}", result=3),
                _site(
                    caller,
                    2,
                    _SIMPLE,
                    "withIntervalInSeconds",
                    f"(I){_SIMPLE_TYPE}",
                    receiver=3,
                    result=4,
                    arguments=(CallArgument(kind="int", value=30),),
                ),
                _site(
                    caller,
                    3,
                    _TRIGGERS,
                    "forever",
                    forever_jvm,
                    result=5,
                    arguments=(CallArgument(kind="unresolved", source=4),),
                ),
            ],
            schedule_source=5,
        ),
    ]
    [row] = _scheduled(tmp_path, facts)
    assert (row["trigger"], row["expression"], row["resolution"]) == (
        "simple",
        "simpleSchedule().withIntervalInSeconds(30).repeatForever()",
        "partial",
    )
    assert row["handler"] is None


@pytest.mark.pins("quartz.KIND-from-the-declared-return-type")
def test_the_kind_comes_from_a_helpers_declared_return_type(tmp_path: Path):
    """The dolphinscheduler shape: the schedule builder comes from a factory in a jar
    (`Schedules.nightly()`), whose body is not read, so the walk reaches no builder call. The
    factory is DECLARED to return `CronScheduleBuilder`, which the compiler wrote, so the kind
    is `cron` whatever it does inside; the expression is not in the code."""
    caller = "com/acme/jobs/Triggers#nightly()."
    facts = _scheduled_with(
        caller,
        [
            _site(
                caller,
                1,
                "com/vendor/Schedules#",
                "nightly",
                "()Lorg/quartz/CronScheduleBuilder;",
                result=3,
            )
        ],
        schedule_source=3,
    )
    [row] = _scheduled(tmp_path, facts)
    assert (row["trigger"], row["expression"], row["resolution"]) == ("cron", None, "partial")


_MISFIRE = "withMisfireHandlingInstructionDoNothing"


def _configuring_quartz() -> Catalog:
    """The shipped catalog, which declares its trigger steps and every schedule builder's own
    setters `returns_receiver: true`, as Quartz's builders do (ruling 4, spec 2026-10-30):
    each returns `this`. The `CronScheduleBuilder` step is what the chain reader that reads
    the schedule (`schedules`) takes as configuring."""
    catalog = _quartz(_catalogs())
    assert any(
        step["method"] == _MISFIRE and step.get("returns_receiver")
        for step in catalog.matches["steps"]
    )
    return catalog


def test_only_the_flagged_overload_is_a_configuring_call():
    """A step narrowed by `descriptor` flags that one overload (ruling 4): the set the
    chain reader takes names the exact call, so `forJob(JobKey)` beside a flagged
    `forJob(String)` is not one."""
    flagged = "(Ljava/lang/String;)Lorg/quartz/TriggerBuilder;"
    other = "(Lorg/quartz/JobKey;)Lorg/quartz/TriggerBuilder;"
    catalog = _quartz(_catalogs())
    step = {
        "owner": "org.quartz.TriggerBuilder",
        "method": "forJob",
        "descriptor": flagged,
        "returns_receiver": True,
    }
    catalog = replace(catalog, matches={**catalog.matches, "steps": [step]})
    sites = [
        {"owner": TRIGGER_BUILDER, "name": "forJob", "descriptor": descriptor}
        for descriptor in (flagged, other)
    ]
    assert configuring_calls(chain_words(catalog), sites) == {(TRIGGER_BUILDER, "forJob", flagged)}


@pytest.mark.pins("values.a-CONFIGURING-call-is-not-an-escape")
def test_a_trigger_built_over_several_statements_keeps_its_name_and_cron(tmp_path: Path):
    """`tb = newTrigger(); tb.withIdentity("x"); cb = cronSchedule("0 0 * * * ?");
    cb.withMisfireHandlingInstructionDoNothing(); tb.withSchedule(cb);
    scheduleJob(newJob(AJob.class).build(), tb.build())`. Each step returns the builder it
    was called on, so each configures it (ruling 4): the trigger walked forward is named
    `x`, the schedule read backward from `withSchedule` is the cron with the misfire call
    in its chain rather than `escapes`, and the job it is paired with is `AJob`."""
    caller = f"{_JOBS}Triggers#hourly()."
    builder = "Lorg/quartz/TriggerBuilder;"
    facts = [
        *_classes("AJob"),
        _site(caller, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1),
        _site(
            caller,
            1,
            TRIGGER_BUILDER,
            "withIdentity",
            f"(Ljava/lang/String;){builder}",
            receiver=1,
            result=2,
            arguments=(_string("x"),),
        ),
        _site(
            caller,
            2,
            CRON_BUILDER,
            "cronSchedule",
            "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
            result=3,
            arguments=(_string("0 0 * * * ?"),),
        ),
        _site(
            caller,
            9,
            CRON_BUILDER,
            _MISFIRE,
            "()Lorg/quartz/CronScheduleBuilder;",
            receiver=3,
            result=10,
        ),
        _site(
            caller,
            10,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){builder}",
            receiver=1,
            result=4,
            arguments=(CallArgument(kind="unresolved", source=3),),
        ),
        _site(caller, 11, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=1, result=5),
        _site(
            caller,
            12,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=6,
            arguments=(_class("AJob"),),
        ),
        _site(caller, 13, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=6, result=7),
        _site(
            caller,
            14,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=99,
            result=8,
            arguments=(
                CallArgument(kind="unresolved", source=7),
                CallArgument(kind="unresolved", source=5),
            ),
        ),
    ]
    rows = _scheduled(tmp_path, facts, _configuring_quartz())
    assert [
        (row["name"], _handler_of(row), row["trigger"], row["expression"], row["resolution"])
        for row in rows
    ] == [("DEFAULT.x", "AJob#execute", "cron", "0 0 * * * ?", "resolved")]


# --- the job and its handler (§3c) ---------------------------------------------------------


def _handler_of(row: dict) -> str | None:
    """A handler as `Class#method`, or None for a NULL one."""
    handler = row["handler"]
    return None if handler is None else str(handler).split("/")[-1].split("(")[0]


def test_forJob_by_name_and_group_finds_the_job(analyzed: Path):
    """`forJob("sweep", "orders")` names the `JobBuilder` chain whose `withIdentity` is
    `orders.sweep`, in another method: both `sweep` triggers run `SweepJob`, a
    `QuartzJobBean`, whose handler is its `executeInternal`."""
    rows = [
        row
        for method in ("sweepEvery30s", "sweepNightly")
        for row in _entries_in(analyzed, f"QuartzConfig#{method}")
    ]
    assert [(_handler_of(row), row["resolution"]) for row in rows] == [
        ("SweepJob#executeInternal", "resolved"),
        ("SweepJob#executeInternal", "resolved"),
    ]


def test_forJob_by_detail_follows_the_bean_reference(analyzed: Path):
    """`auditTrigger(JobDetail auditDetail, …)` is a `@Bean` method, so Spring injects its
    parameter: of the two `@Bean JobDetail`s, the one named like the parameter
    (`auditDetail`), as the container picks it. Its chain is `newJob(AuditJob.class)`; the
    configured cron keeps the row `unresolved`."""
    [row] = _entries_in(analyzed, "QuartzConfig#auditTrigger")
    assert (_handler_of(row), row["resolution"]) == ("AuditJob#execute", "unresolved")


def test_scheduleJob_pairs_across_a_returned_trigger(analyzed: Path):
    """The ruoyi-vue-pro shape: `buildTrigger` returns the trigger, and `register` hands it
    to `scheduleJob(newJob(AuditJob.class).build(), …)`. The value walk pairs them across
    the return; the cron is read off a row, so the row is `partial`."""
    [row] = _entries_in(analyzed, "TriggerFactory#buildTrigger")
    assert (_handler_of(row), row["resolution"]) == ("AuditJob#execute", "partial")


@pytest.mark.pins("quartz.equal-HANDLERS-collapse")
def test_a_ternary_job_class_with_one_inherited_body_is_one_row(analyzed: Path):
    """The RuoYi shape: `newJob(jobClass(row))`, `jobClass` returning `concurrent ?
    ConcurrentRowJob.class : SerialRowJob.class`. The walk answers both, `narrowed`; both
    inherit `BaseRowJob.execute`, so the one body is one row, at its own resolution."""
    [row] = _entries_in(analyzed, "RowScheduler#createJob")
    assert (_handler_of(row), row["trigger"], row["resolution"]) == (
        "BaseRowJob#execute",
        "cron",
        "partial",
    )


def test_an_accessor_called_on_the_built_job_keeps_its_job(analyzed: Path):
    """The line RuoYi, NBlog and aurora all write between `build()` and `scheduleJob`:
    `detail.getJobDataMap().put("row", row)`. `getJobDataMap()` is a call ON the built
    `JobDetail`, but it hands back another object and takes nothing, so it does not change
    which call built the detail: the job, and its handler, are still found."""
    workspace = DuckDbWorkspace(analyzed)
    try:
        accessed = [
            site
            for site in workspace.query("call_sites")
            if "/RowScheduler#createJob(" in str(site["caller"]) and site["name"] == "getJobDataMap"
        ]
    finally:
        workspace.close()
    assert len(accessed) == 1, "the fixture must call the accessor on the built detail"
    [row] = _entries_in(analyzed, "RowScheduler#createJob")
    assert _handler_of(row) == "BaseRowJob#execute"


def test_a_set_built_in_a_jar_leaves_the_handler_null(analyzed: Path):
    """The dolphinscheduler shape: `scheduleJob(job, Set.of(trigger), true)`. The set is
    made in the JDK, so the walk from the consumer answers `external` and reaches no
    trigger: the job is not found, the row is `partial`, and it starts no trace."""
    [row] = _entries_in(analyzed, "TriggerMaker#make")
    assert (row["handler"], row["trigger"], row["resolution"]) == (None, "cron", "partial")
    workspace = DuckDbWorkspace(analyzed)
    try:
        scheduled = [row for row in workspace.query("scheduled_work")]
        roots = {
            str(root["handler"])
            for root in workspace.query("roots")
            if root["root_kind"] == "scheduled"
        }
    finally:
        workspace.close()
    assert roots == {str(row["handler"]) for row in scheduled if row["handler"] is not None}


# Hand-built job classes and chains, for the shapes the fixture does not hold.
_JOBS = "com/acme/jobs/"
JOB_BUILDER = "org/quartz/JobBuilder#"
_JOB_BUILDER_TYPE = "Lorg/quartz/JobBuilder;"
_EXECUTE = "(Lorg/quartz/JobExecutionContext;)V"
_QUARTZ_JOB_BEAN = "org/springframework/scheduling/quartz/QuartzJobBean#"


def _job_class(
    name: str,
    *,
    superclass: str | None = None,
    interfaces: tuple[str, ...] = (),
    declares: tuple[str, ...] = (),
) -> list:
    """A job class `com/acme/jobs/<name>`, with a body for each method in `declares`
    (each taking a `JobExecutionContext`)."""
    owner = f"{_JOBS}{name}#"
    facts: list = [
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + owner,
            construct_kind="class",
            superclass=superclass,
            interfaces=list(interfaces),
        )
    ]
    for method in declares:
        symbol = _MODULE + method_descriptor(owner, method, _EXECUTE)
        facts += [
            SymbolFact(
                document_id="doc_1",
                symbol=symbol,
                construct_kind="method",
                enclosing=_MODULE + owner,
            ),
            MethodReturnFact(document_id="doc_1", method=symbol, ordinal=0, value=None),
        ]
    return facts


def _job_chain(caller: str, job: str, *identity: str) -> list[CallSiteFact]:
    """`newJob(<job>.class)[.withIdentity(…identity)].build()` in `caller`, its result
    value 3."""
    sites = [
        _site(
            caller,
            0,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=1,
            arguments=(CallArgument(kind="class", symbol=f"{_JOBS}{job}#"),),
        )
    ]
    current = 1
    if identity:
        sites.append(
            _site(
                caller,
                1,
                JOB_BUILDER,
                "withIdentity",
                f"({'Ljava/lang/String;' * len(identity)}){_JOB_BUILDER_TYPE}",
                receiver=1,
                result=2,
                arguments=tuple(CallArgument(kind="string", value=part) for part in identity),
            )
        )
        current = 2
    sites.append(
        _site(
            caller, 2, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=current, result=3
        )
    )
    return sites


def _trigger_for_job(caller: str, *key: str) -> list[CallSiteFact]:
    """`newTrigger().forJob(…key).withSchedule(cronSchedule("0 0 * * * ?")).build()`."""
    builder = "Lorg/quartz/TriggerBuilder;"
    return [
        _site(caller, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1),
        _site(
            caller,
            1,
            TRIGGER_BUILDER,
            "forJob",
            f"({'Ljava/lang/String;' * len(key)}){builder}",
            receiver=1,
            result=2,
            arguments=tuple(CallArgument(kind="string", value=part) for part in key),
        ),
        _site(
            caller,
            2,
            CRON_BUILDER,
            "cronSchedule",
            "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
            result=3,
            arguments=(CallArgument(kind="string", value="0 0 * * * ?"),),
        ),
        _site(
            caller,
            3,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){builder}",
            receiver=2,
            result=4,
            arguments=(CallArgument(kind="unresolved", source=3),),
        ),
        _site(caller, 4, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=4, result=5),
    ]


@pytest.mark.pins("quartz.forJob-DEFAULT-group-only")
def test_forJob_by_name_alone_uses_the_default_group_only(tmp_path: Path):
    """`forJob("x")` is `JobKey("x", DEFAULT)` (Quartz's `Key`): it names the job written
    `withIdentity("x")`, and not the one written `withIdentity("x", "other")`, whose key is
    another."""
    job = ("org/quartz/Job#",)
    facts = [
        *_job_class("OtherJob", interfaces=job, declares=("execute",)),
        *_job_class("DefaultJob", interfaces=job, declares=("execute",)),
        *_job_chain(f"{_JOBS}Jobs#other().", "OtherJob", "x", "other"),
        *_job_chain(f"{_JOBS}Jobs#plain().", "DefaultJob", "x"),
        *_trigger_for_job(f"{_JOBS}Triggers#hourly().", "x"),
    ]
    [row] = _scheduled(tmp_path, facts)
    assert (_handler_of(row), row["resolution"]) == ("DefaultJob#execute", "resolved")


@pytest.mark.pins("quartz.different-BODIES-are-narrowed")
def test_a_ternary_job_class_with_two_bodies_is_a_row_each_narrowed(tmp_path: Path):
    """`newJob(c ? FastJob.class : SlowJob.class)`, each class with its own `execute`: one
    of the two runs and which is not known, so each body is a row, `narrowed` (§3c)."""
    job = ("org/quartz/Job#",)
    caller = f"{_JOBS}Jobs#either()."
    chain = _job_chain(caller, "FastJob", "x", "g")
    chain[0] = _site(
        caller,
        0,
        JOB_BUILDER,
        "newJob",
        f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
        result=1,
        arguments=(
            CallArgument(
                kind="merge",
                candidates=[
                    CallArgument(kind="class", symbol=f"{_JOBS}FastJob#"),
                    CallArgument(kind="class", symbol=f"{_JOBS}SlowJob#"),
                ],
            ),
        ),
    )
    facts = [
        *_job_class("FastJob", interfaces=job, declares=("execute",)),
        *_job_class("SlowJob", interfaces=job, declares=("execute",)),
        *chain,
        *_trigger_for_job(f"{_JOBS}Triggers#hourly().", "x", "g"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert [(_handler_of(row), row["resolution"]) for row in rows] == [
        ("FastJob#execute", "narrowed"),
        ("SlowJob#execute", "narrowed"),
    ]


def test_forJob_by_JobKey_reads_the_key_it_is_built_from(tmp_path: Path):
    """`forJob(JobKey.jobKey("x", "g"))`: the walk from the argument reaches the call that
    built the key (the catalog's `job_key`), whose name and group are the job's key."""
    job = ("org/quartz/Job#",)
    caller = f"{_JOBS}Triggers#hourly()."
    builder = "Lorg/quartz/TriggerBuilder;"
    sites = _trigger_for_job(caller, "x", "g")
    sites[1] = _site(
        caller,
        1,
        TRIGGER_BUILDER,
        "forJob",
        f"(Lorg/quartz/JobKey;){builder}",
        receiver=1,
        result=2,
        arguments=(CallArgument(kind="unresolved", source=9),),
    )
    key = _site(
        caller,
        0,
        "org/quartz/JobKey#",
        "jobKey",
        "(Ljava/lang/String;Ljava/lang/String;)Lorg/quartz/JobKey;",
        result=9,
        arguments=(CallArgument(kind="string", value="x"), CallArgument(kind="string", value="g")),
    )
    sites = [key, *(site.model_copy(update={"ordinal": site.ordinal + 1}) for site in sites)]
    facts = [
        *_job_class("KeyedJob", interfaces=job, declares=("execute",)),
        *_job_chain(f"{_JOBS}Jobs#keyed().", "KeyedJob", "x", "g"),
        *sites,
    ]
    [row] = _scheduled(tmp_path, facts)
    assert (_handler_of(row), row["resolution"]) == ("KeyedJob#execute", "resolved")


@pytest.mark.pins("quartz.several-PATHS-are-exact")
def test_classes_from_several_callers_are_a_row_each_resolved(tmp_path: Path):
    """`addJob(Class c)` holds `newJob(c)` and `scheduleJob(job, trigger)`, and `first()`
    and `second()` call it with `AJob.class` and `BJob.class`. Two callers are two paths,
    each exact (§3c's "several paths"): a row per class, each `resolved` — not `narrowed`,
    and not collapsed into one."""
    job = ("org/quartz/Job#",)
    add_jvm = "(Ljava/lang/Class;)V"
    add_job = _MODULE + method_descriptor(_TRIGGERS, "addJob", add_jvm)
    schedule_jvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)Ljava/util/Date;"

    def caller(name: str, job_class: str) -> list:
        symbol = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        return [
            _method_symbol(name, "()V"),
            _site(
                symbol,
                0,
                _TRIGGERS,
                "addJob",
                add_jvm,
                arguments=(CallArgument(kind="class", symbol=f"{_JOBS}{job_class}#"),),
            ),
        ]

    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=job, declares=("execute",)),
        *_job_class("BJob", interfaces=job, declares=("execute",)),
        _method_symbol("addJob", add_jvm),
        *_cron_trigger(add_job),
        _site(
            add_job,
            10,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=10,
            arguments=(CallArgument(kind="parameter", value=0),),
        ),
        _site(
            add_job, 11, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=10, result=11
        ),
        _site(
            add_job,
            12,
            "org/quartz/Scheduler#",
            "scheduleJob",
            schedule_jvm,
            receiver=20,
            result=12,
            arguments=(
                CallArgument(kind="unresolved", source=11),
                CallArgument(kind="unresolved", source=5),
            ),
        ),
        MethodReturnFact(document_id="doc_1", method=add_job, ordinal=0, value=None),
        *caller("first", "AJob"),
        *caller("second", "BJob"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert [(_handler_of(row), row["resolution"]) for row in rows] == [
        ("AJob#execute", "resolved"),
        ("BJob#execute", "resolved"),
    ]


def test_a_branched_job_class_with_a_placeholder_cron_is_partial(tmp_path: Path):
    """`newJob(c ? FastJob.class : SlowJob.class)`, two bodies, with a `${…}` cron: two
    gaps at once — which body runs, and the configured value — so neither `narrowed` nor
    `unresolved` says it alone: `partial` (§3a)."""
    job = ("org/quartz/Job#",)
    caller = f"{_JOBS}Jobs#either()."
    chain = _job_chain(caller, "FastJob", "x", "g")
    chain[0] = chain[0].model_copy(
        update={
            "arguments": [
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="class", symbol=f"{_JOBS}FastJob#"),
                        CallArgument(kind="class", symbol=f"{_JOBS}SlowJob#"),
                    ],
                )
            ]
        }
    )
    trigger = _trigger_for_job(f"{_JOBS}Triggers#hourly().", "x", "g")
    trigger[2] = trigger[2].model_copy(
        update={"arguments": [CallArgument(kind="string", value="${jobs.cron}")]}
    )
    facts = [
        *_job_class("FastJob", interfaces=job, declares=("execute",)),
        *_job_class("SlowJob", interfaces=job, declares=("execute",)),
        *chain,
        *trigger,
    ]
    rows = _scheduled(tmp_path, facts)
    assert [(_handler_of(row), row["expression"], row["resolution"]) for row in rows] == [
        ("FastJob#execute", "${jobs.cron}", "partial"),
        ("SlowJob#execute", "${jobs.cron}", "partial"),
    ]


@pytest.mark.pins("quartz.QUARTZJOBBEAN-runs-executeInternal")
def test_QuartzJobBean_runs_executeInternal(tmp_path: Path):
    """A job extending Spring's `QuartzJobBean` declares no `execute`: the JVM runs the
    one `QuartzJobBean` has, in a jar, which calls the subclass's `executeInternal` (the
    catalog's `supertype_dispatch`). That is the handler."""
    facts = [
        *_job_class("BeanJob", superclass=_QUARTZ_JOB_BEAN, declares=("executeInternal",)),
        *_job_chain(f"{_JOBS}Jobs#bean().", "BeanJob", "x", "g"),
        *_trigger_for_job(f"{_JOBS}Triggers#hourly().", "x", "g"),
    ]
    [row] = _scheduled(tmp_path, facts)
    assert (_handler_of(row), row["resolution"]) == ("BeanJob#executeInternal", "resolved")


@pytest.mark.pins("quartz.a-JAR-base-gives-NO-handler")
def test_another_jar_base_class_gives_no_handler(tmp_path: Path):
    """The same class on any OTHER jar base: what that base's `execute` does is not
    known, so the job's own `executeInternal` is not assumed to run. Handler NULL,
    `partial`."""
    facts = [
        *_job_class("VendorJob", superclass="com/vendor/BaseJob#", declares=("executeInternal",)),
        *_job_chain(f"{_JOBS}Jobs#vendor().", "VendorJob", "x", "g"),
        *_trigger_for_job(f"{_JOBS}Triggers#hourly().", "x", "g"),
    ]
    [row] = _scheduled(tmp_path, facts)
    assert (row["handler"], row["trigger"], row["resolution"]) == (None, "cron", "partial")


def test_a_trigger_reaching_two_consumers_is_one_entry(tmp_path: Path):
    """`trigger()` builds and returns one trigger, and `first()` and `second()` each hand
    it to `scheduleJob(newJob(AJob.class).build(), trigger())`: one `newTrigger()`, so one
    entry (ruling 3), its job found through both consumers alike."""
    trigger_jvm = "()Lorg/quartz/Trigger;"
    helper = _MODULE + method_descriptor(_TRIGGERS, "trigger", trigger_jvm)
    scheduler = "org/quartz/Scheduler#"
    schedule_jvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)Ljava/util/Date;"

    def consumer(name: str) -> list:
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        return [
            _method_symbol(name, "()V"),
            *_job_chain(caller, "AJob"),
            _site(caller, 3, _TRIGGERS, "trigger", trigger_jvm, result=4),
            _site(
                caller,
                4,
                scheduler,
                "scheduleJob",
                schedule_jvm,
                receiver=9,
                result=5,
                arguments=(
                    CallArgument(kind="unresolved", source=3),
                    CallArgument(kind="unresolved", source=4),
                ),
            ),
        ]

    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        _method_symbol("trigger", trigger_jvm),
        *_cron_trigger(helper),
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=5),
        ),
        *consumer("first"),
        *consumer("second"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert [(_handler_of(row), row["expression"], row["resolution"]) for row in rows] == [
        ("AJob#execute", "0 0 * * * ?", "resolved")
    ]


# --- the final review's fix wave (2026-10-29) ------------------------------------------------


def _add_job_facts(add_jvm: str, cron: CallArgument, calls: dict[str, tuple]) -> list:
    """`addJob(...)` holding `newTrigger().withSchedule(cronSchedule(<cron>)).build()`,
    `newJob(<parameter 0>).build()` and `scheduleJob(job, trigger)`, called from each
    method in `calls` with that call's arguments."""
    job = ("org/quartz/Job#",)
    add_job = _MODULE + method_descriptor(_TRIGGERS, "addJob", add_jvm)
    schedule_jvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)Ljava/util/Date;"
    trigger = _cron_trigger(add_job)
    trigger[1] = trigger[1].model_copy(update={"arguments": [cron]})
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=job, declares=("execute",)),
        *_job_class("BJob", interfaces=job, declares=("execute",)),
        _method_symbol("addJob", add_jvm),
        *trigger,
        _site(
            add_job,
            10,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=10,
            arguments=(CallArgument(kind="parameter", value=0),),
        ),
        _site(
            add_job, 11, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=10, result=11
        ),
        _site(
            add_job,
            12,
            "org/quartz/Scheduler#",
            "scheduleJob",
            schedule_jvm,
            receiver=20,
            result=12,
            arguments=(
                CallArgument(kind="unresolved", source=11),
                CallArgument(kind="unresolved", source=5),
            ),
        ),
        MethodReturnFact(document_id="doc_1", method=add_job, ordinal=0, value=None),
    ]
    for name, arguments in calls.items():
        symbol = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [
            _method_symbol(name, "()V"),
            _site(symbol, 0, _TRIGGERS, "addJob", add_jvm, arguments=arguments),
        ]
    return facts


@pytest.mark.pins("quartz.one-PATH-ties-the-cron-to-its-job")
def test_a_shared_helpers_cron_and_class_stay_on_their_own_path(tmp_path: Path):
    """The `QuartzManager.addJob(jobClass, cron)` helper: `first()` passes `(AJob.class,
    "0 0 1 * * ?")` and `second()` passes `(BJob.class, "0 0 2 * * ?")`. The cron and the
    class are read TOGETHER on each path, so each caller's cron stays with its own job:
    two rows, each `resolved` — never AJob at 2am or BJob at 1am (final review, Critical
    1: four `resolved` rows, two of them false)."""

    def call(job_class: str, cron: str) -> tuple:
        return (
            CallArgument(kind="class", symbol=f"{_JOBS}{job_class}#"),
            CallArgument(kind="string", value=cron),
        )

    facts = _add_job_facts(
        "(Ljava/lang/Class;Ljava/lang/String;)V",
        CallArgument(kind="parameter", value=1),
        {"first": call("AJob", "0 0 1 * * ?"), "second": call("BJob", "0 0 2 * * ?")},
    )
    rows = _scheduled(tmp_path, facts)
    assert [(_handler_of(row), row["expression"], row["resolution"]) for row in rows] == [
        ("AJob#execute", "0 0 1 * * ?", "resolved"),
        ("BJob#execute", "0 0 2 * * ?", "resolved"),
    ]


@pytest.mark.pins("quartz.a-row-is-RESOLVED-only-from-one-binding")
def test_a_trigger_returned_to_each_caller_keeps_that_callers_cron(tmp_path: Path):
    """`trigger(cron)` builds and returns a trigger; `first()` hands
    `scheduleJob(newJob(AJob.class).build(), trigger("0 0 1 * * ?"))` and `second()` the
    same with `BJob` and `"0 0 2 * * ?"`. The cron is read on the path the trigger took to
    each `scheduleJob` — back out of `trigger()` into the caller that paired it — so each
    caller's cron stays with its own job: two rows, each `resolved` (second fix wave,
    R19: read apart, every cron reached every job)."""
    trigger_jvm = "(Ljava/lang/String;)Lorg/quartz/Trigger;"
    helper = _MODULE + method_descriptor(_TRIGGERS, "trigger", trigger_jvm)
    schedule_jvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)Ljava/util/Date;"
    trigger = _cron_trigger(helper)
    trigger[1] = trigger[1].model_copy(
        update={"arguments": [CallArgument(kind="parameter", value=0)]}
    )

    def consumer(name: str, job_class: str, cron: str) -> list:
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        return [
            _method_symbol(name, "()V"),
            *_job_chain(caller, job_class),
            _site(
                caller,
                3,
                _TRIGGERS,
                "trigger",
                trigger_jvm,
                result=4,
                arguments=(CallArgument(kind="string", value=cron),),
            ),
            _site(
                caller,
                4,
                "org/quartz/Scheduler#",
                "scheduleJob",
                schedule_jvm,
                receiver=9,
                result=5,
                arguments=(
                    CallArgument(kind="unresolved", source=3),
                    CallArgument(kind="unresolved", source=4),
                ),
            ),
        ]

    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        *_job_class("BJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        _method_symbol("trigger", trigger_jvm),
        *trigger,
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=5),
        ),
        *consumer("first", "AJob", "0 0 1 * * ?"),
        *consumer("second", "BJob", "0 0 2 * * ?"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert sorted((_handler_of(row), row["expression"], row["resolution"]) for row in rows) == [
        ("AJob#execute", "0 0 1 * * ?", "resolved"),
        ("BJob#execute", "0 0 2 * * ?", "resolved"),
    ]


@pytest.mark.pins("quartz.no-withSchedule-is-the-DEFAULT-schedule")
def test_a_trigger_with_no_schedule_fires_once(tmp_path: Path):
    """`newTrigger().withIdentity("x", "g").forJob("x", "g").startNow().build()`, Quartz's
    own first example: no `withSchedule`, so `TriggerBuilder.build()` uses
    `SimpleScheduleBuilder.simpleSchedule()` (fire once; CP-55's Quartz 2.5.1 bytecode).
    The trigger is an entry like any other (§3a): `simple`, `simpleSchedule()`."""
    caller = f"{_JOBS}Triggers#once()."
    builder = "Lorg/quartz/TriggerBuilder;"
    trigger = [
        _site(caller, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1),
        _site(
            caller,
            1,
            TRIGGER_BUILDER,
            "withIdentity",
            f"(Ljava/lang/String;Ljava/lang/String;){builder}",
            receiver=1,
            result=2,
            arguments=(
                CallArgument(kind="string", value="x"),
                CallArgument(kind="string", value="g"),
            ),
        ),
        _site(
            caller,
            2,
            TRIGGER_BUILDER,
            "forJob",
            f"(Ljava/lang/String;Ljava/lang/String;){builder}",
            receiver=2,
            result=3,
            arguments=(
                CallArgument(kind="string", value="x"),
                CallArgument(kind="string", value="g"),
            ),
        ),
        _site(caller, 3, TRIGGER_BUILDER, "startNow", f"(){builder}", receiver=3, result=4),
        _site(caller, 4, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=4, result=5),
    ]
    facts = [
        *_job_class("OnceJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        *_job_chain(f"{_JOBS}Jobs#once().", "OnceJob", "x", "g"),
        *trigger,
    ]
    [row] = _scheduled(tmp_path, facts)
    assert (
        _handler_of(row),
        row["name"],
        row["trigger"],
        row["expression"],
        row["resolution"],
    ) == ("OnceJob#execute", "g.x", "simple", "simpleSchedule()", "resolved")


@pytest.mark.pins("quartz.a-call-ON-the-value-names-where-it-came-from")
def test_a_call_on_the_runtime_value_names_the_call_that_read_it(tmp_path: Path):
    """`cronSchedule(row.getCron().trim())`: `trim()` takes nothing and hands back its own
    receiver's type, so it is a call on the value, not where the value came from. The
    source named is `Row#getCron()`, the call that read it — never `String#trim()`."""
    caller = "com/acme/jobs/Triggers#hourly(Lcom/acme/jobs/Row;)."
    string = "()Ljava/lang/String;"
    sites = _cron_trigger(caller)
    sites[1] = sites[1].model_copy(
        update={"arguments": [CallArgument(kind="unresolved", source=8)]}
    )
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner="com/acme/jobs/Row#", name="getCron", descriptor=string),
            invoke_kind="virtual",
            ordinal=10,
            receiver_parameter=0,
            result=7,
        ),
        _site(caller, 11, "java/lang/String#", "trim", string, receiver=7, result=8),
        *sites,
    ]
    [row] = _scheduled(tmp_path, facts)
    assert (row["expression"], row["resolution"]) == (None, "partial")
    assert "Row#getCron(" in str(row["expression_source"]), row


@pytest.mark.pins("quartz.one-HANDLER-is-one-row-at-the-weaker-word")
def test_one_handler_found_exactly_and_through_a_branch_is_one_row(tmp_path: Path):
    """Two job chains share the key `g.x`: one is `newJob(AJob.class)`, the other
    `newJob(c ? AJob.class : BJob.class)`. `AJob#execute` is reached exactly on one path
    and as one of two on the other: one row for it, at the weaker word (`narrowed`), never
    a `resolved` row and a `narrowed` row for one body."""
    job = ("org/quartz/Job#",)
    branched = _job_chain(f"{_JOBS}Jobs#either().", "AJob", "x", "g")
    branched[0] = branched[0].model_copy(
        update={
            "arguments": [
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="class", symbol=f"{_JOBS}AJob#"),
                        CallArgument(kind="class", symbol=f"{_JOBS}BJob#"),
                    ],
                )
            ]
        }
    )
    facts = [
        *_job_class("AJob", interfaces=job, declares=("execute",)),
        *_job_class("BJob", interfaces=job, declares=("execute",)),
        *_job_chain(f"{_JOBS}Jobs#plain().", "AJob", "x", "g"),
        *branched,
        *_trigger_for_job(f"{_JOBS}Triggers#hourly().", "x", "g"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert [(_handler_of(row), row["resolution"]) for row in rows] == [
        ("AJob#execute", "narrowed"),
        ("BJob#execute", "narrowed"),
    ]


# --- the second fix wave (R19, 2026-10-29): a row is `resolved` from ONE binding ------------

_SCHEDULE_JVM = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)Ljava/util/Date;"


@pytest.mark.pins("quartz.a-row-is-RESOLVED-only-from-one-binding")
def test_one_helper_paired_in_two_shapes_publishes_no_false_pairing(tmp_path: Path):
    """`trigger(cron)` returns a trigger. `pair(Class k, String cron)` calls
    `scheduleJob(newJob(k).build(), trigger(cron))` and `p1`/`p2` call `pair(AJob, "c1")`,
    `pair(BJob, "c2")`; separately `third()` calls `scheduleJob(newJob(CJob).build(),
    trigger("c3"))`. Each pairing's cron is read on the path its trigger took: A@c1, B@c2,
    C@c3, and none of the six other cells (the reviewer's probe: seven `resolved` rows,
    four false)."""
    trigger_jvm = "(Ljava/lang/String;)Lorg/quartz/Trigger;"
    helper = _MODULE + method_descriptor(_TRIGGERS, "trigger", trigger_jvm)
    trigger = _cron_trigger(helper)
    trigger[1] = trigger[1].model_copy(
        update={"arguments": [CallArgument(kind="parameter", value=0)]}
    )
    pair_jvm = "(Ljava/lang/Class;Ljava/lang/String;)V"
    pair = _MODULE + method_descriptor(_TRIGGERS, "pair", pair_jvm)

    def scheduled(caller: str, job: CallArgument, cron: CallArgument) -> list:
        return [
            _site(
                caller,
                0,
                JOB_BUILDER,
                "newJob",
                f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
                result=1,
                arguments=(job,),
            ),
            _site(
                caller, 2, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=1, result=3
            ),
            _site(caller, 3, _TRIGGERS, "trigger", trigger_jvm, result=4, arguments=(cron,)),
            _site(
                caller,
                4,
                "org/quartz/Scheduler#",
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=9,
                result=5,
                arguments=(
                    CallArgument(kind="unresolved", source=3),
                    CallArgument(kind="unresolved", source=4),
                ),
            ),
        ]

    def calls_pair(name: str, job: str, cron: str) -> list:
        symbol = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        return [
            _method_symbol(name, "()V"),
            _site(
                symbol,
                0,
                _TRIGGERS,
                "pair",
                pair_jvm,
                arguments=(
                    CallArgument(kind="class", symbol=f"{_JOBS}{job}#"),
                    CallArgument(kind="string", value=cron),
                ),
            ),
        ]

    third = _MODULE + method_descriptor(_TRIGGERS, "third", "()V")
    job = ("org/quartz/Job#",)
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=job, declares=("execute",)),
        *_job_class("BJob", interfaces=job, declares=("execute",)),
        *_job_class("CJob", interfaces=job, declares=("execute",)),
        _method_symbol("trigger", trigger_jvm),
        *trigger,
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=5),
        ),
        _method_symbol("pair", pair_jvm),
        *scheduled(
            pair, CallArgument(kind="parameter", value=0), CallArgument(kind="parameter", value=1)
        ),
        MethodReturnFact(document_id="doc_1", method=pair, ordinal=0, value=None),
        *calls_pair("p1", "AJob", "c1"),
        *calls_pair("p2", "BJob", "c2"),
        _method_symbol("third", "()V"),
        *scheduled(
            third,
            CallArgument(kind="class", symbol=f"{_JOBS}CJob#"),
            CallArgument(kind="string", value="c3"),
        ),
    ]
    rows = _scheduled(tmp_path, facts)
    assert sorted((_handler_of(row), row["expression"], row["resolution"]) for row in rows) == [
        ("AJob#execute", "c1", "resolved"),
        ("BJob#execute", "c2", "resolved"),
        ("CJob#execute", "c3", "resolved"),
    ]


@pytest.mark.pins("quartz.a-NAME-is-read-on-its-schedules-path")
def test_a_helpers_name_stays_with_the_schedule_its_caller_handed_it(tmp_path: Path):
    """`trigger(String name, ScheduleBuilder sb)` builds `newTrigger().withIdentity(name)
    .withSchedule(sb).build()` and pairs it with `AJob`; `first()` passes `("n1",
    cronSchedule("c1"))` and `second()` `("n2", cronSchedule("c2"))`. The name is read on
    the path the schedule came by: `n1`@c1 and `n2`@c2, never `n1`@c2 (the reviewer's
    probe: four `resolved` rows, two false)."""
    builder = "Lorg/quartz/TriggerBuilder;"
    jvm = "(Ljava/lang/String;Lorg/quartz/ScheduleBuilder;)V"
    helper = _MODULE + method_descriptor(_TRIGGERS, "trigger", jvm)
    sites = [
        _site(helper, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1),
        _site(
            helper,
            1,
            TRIGGER_BUILDER,
            "withIdentity",
            f"(Ljava/lang/String;){builder}",
            receiver=1,
            result=2,
            arguments=(CallArgument(kind="parameter", value=0),),
        ),
        _site(
            helper,
            3,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){builder}",
            receiver=2,
            result=4,
            arguments=(CallArgument(kind="parameter", value=1),),
        ),
        _site(helper, 4, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=4, result=5),
        _site(
            helper,
            10,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=10,
            arguments=(CallArgument(kind="class", symbol=f"{_JOBS}AJob#"),),
        ),
        _site(helper, 11, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=10, result=11),
        _site(
            helper,
            12,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=20,
            result=12,
            arguments=(
                CallArgument(kind="unresolved", source=11),
                CallArgument(kind="unresolved", source=5),
            ),
        ),
        MethodReturnFact(document_id="doc_1", method=helper, ordinal=0, value=None),
    ]

    def caller(name: str, key: str, cron: str) -> list:
        symbol = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        return [
            _method_symbol(name, "()V"),
            _site(
                symbol,
                0,
                CRON_BUILDER,
                "cronSchedule",
                "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
                result=1,
                arguments=(CallArgument(kind="string", value=cron),),
            ),
            _site(
                symbol,
                1,
                _TRIGGERS,
                "trigger",
                jvm,
                arguments=(
                    CallArgument(kind="string", value=key),
                    CallArgument(kind="unresolved", source=1),
                ),
            ),
        ]

    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        _method_symbol("trigger", jvm),
        *sites,
        *caller("first", "n1", "c1"),
        *caller("second", "n2", "c2"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert sorted((row["name"], row["expression"], row["resolution"]) for row in rows) == [
        ("DEFAULT.n1", "c1", "resolved"),
        ("DEFAULT.n2", "c2", "resolved"),
    ]


@pytest.mark.pins("quartz.a-walked-back-trigger-reads-on-its-own-path")
def test_a_trigger_started_in_a_helper_keeps_each_callers_name(tmp_path: Path):
    """`base(String n){ return newTrigger().withIdentity(n); }`, and `first()` and `second()`
    each do `scheduleJob(newJob(AJob.class).build(), base("a" / "b").withSchedule(
    cronSchedule(c)).build())`. The root is in the helper and the `build()` in each caller,
    so the chain is walked back across the return (ruling 5). The name is read on the path
    that walk took into the helper: `a` for `first`, `b` for `second`, never both."""
    builder = "Lorg/quartz/TriggerBuilder;"
    base_jvm = f"(Ljava/lang/String;){builder}"
    helper = _MODULE + method_descriptor(_TRIGGERS, "base", base_jvm)
    sites = [
        _site(helper, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1),
        _site(
            helper,
            1,
            TRIGGER_BUILDER,
            "withIdentity",
            f"(Ljava/lang/String;){builder}",
            receiver=1,
            result=2,
            arguments=(CallArgument(kind="parameter", value=0),),
        ),
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=2),
        ),
    ]

    def caller(name: str, key: str) -> list:
        symbol = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        return [
            _method_symbol(name, "()V"),
            *_job_chain(symbol, "AJob"),
            _site(
                symbol,
                3,
                _TRIGGERS,
                "base",
                base_jvm,
                result=4,
                arguments=(CallArgument(kind="string", value=key),),
            ),
            _site(
                symbol,
                4,
                CRON_BUILDER,
                "cronSchedule",
                "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
                result=5,
                arguments=(CallArgument(kind="string", value="0 0 * * * ?"),),
            ),
            _site(
                symbol,
                5,
                TRIGGER_BUILDER,
                "withSchedule",
                f"(Lorg/quartz/ScheduleBuilder;){builder}",
                receiver=4,
                result=6,
                arguments=(CallArgument(kind="unresolved", source=5),),
            ),
            _site(
                symbol, 6, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=6, result=7
            ),
            _site(
                symbol,
                7,
                "org/quartz/Scheduler#",
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=20,
                result=8,
                arguments=(
                    CallArgument(kind="unresolved", source=3),
                    CallArgument(kind="unresolved", source=7),
                ),
            ),
        ]

    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        _method_symbol("base", base_jvm),
        *sites,
        *caller("first", "a"),
        *caller("second", "b"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert sorted((row["name"], row["resolution"]) for row in rows) == [
        ("DEFAULT.a", "resolved"),
        ("DEFAULT.b", "resolved"),
    ], rows


@pytest.mark.pins("quartz.an-UNTIED-name-is-NULL")
def test_a_pairing_no_path_ties_reads_each_part_alone_at_partial(tmp_path: Path):
    """`first()` and `second()` each call `scheduleJob(id(newJob(AJob.class).build()),
    id(trigger("n1" / "n2")))`, `id` handing back its argument. The job and the trigger
    each pass through `id` on a call of its own, which one path cannot hold, so nothing
    ties the pairing: each part is read alone and the row is `partial`. The name differs
    between the two callers and nothing ties it to the row, so it is NULL; the cron, the
    same on every path, is kept (never dropped for being untied)."""
    builder = "Lorg/quartz/TriggerBuilder;"
    trigger_jvm = "(Ljava/lang/String;)Lorg/quartz/Trigger;"
    helper = _MODULE + method_descriptor(_TRIGGERS, "trigger", trigger_jvm)
    id_jvm = "(Ljava/lang/Object;)Ljava/lang/Object;"
    identity = _MODULE + method_descriptor(_TRIGGERS, "id", id_jvm)
    trigger = _cron_trigger(helper, "n")
    trigger[1] = trigger[1].model_copy(
        update={
            "target": CallTarget(
                owner=TRIGGER_BUILDER,
                name="withIdentity",
                descriptor=f"(Ljava/lang/String;){builder}",
            ),
            "arguments": [CallArgument(kind="parameter", value=0)],
        }
    )

    def consumer(name: str, key: str) -> list:
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        return [
            _method_symbol(name, "()V"),
            *_job_chain(caller, "AJob"),
            _site(
                caller,
                3,
                _TRIGGERS,
                "id",
                id_jvm,
                result=6,
                arguments=(CallArgument(kind="unresolved", source=3),),
            ),
            _site(
                caller,
                4,
                _TRIGGERS,
                "trigger",
                trigger_jvm,
                result=4,
                arguments=(CallArgument(kind="string", value=key),),
            ),
            _site(
                caller,
                5,
                _TRIGGERS,
                "id",
                id_jvm,
                result=7,
                arguments=(CallArgument(kind="unresolved", source=4),),
            ),
            _site(
                caller,
                6,
                "org/quartz/Scheduler#",
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=9,
                result=8,
                arguments=(
                    CallArgument(kind="unresolved", source=6),
                    CallArgument(kind="unresolved", source=7),
                ),
            ),
        ]

    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        _method_symbol("trigger", trigger_jvm),
        *trigger,
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=5),
        ),
        _method_symbol("id", id_jvm),
        MethodReturnFact(
            document_id="doc_1",
            method=identity,
            ordinal=0,
            value=CallArgument(kind="parameter", value=0),
        ),
        *consumer("first", "n1"),
        *consumer("second", "n2"),
    ]
    rows = _scheduled(tmp_path, facts)
    assert [
        (_handler_of(row), row["name"], row["expression"], row["resolution"]) for row in rows
    ] == [("AJob#execute", None, "0 0 * * * ?", "partial")]
    # The name IS in the code — `n1` and `n2` — so its NULL is marked untied, not absent.
    assert [row["untied"] for row in rows] == [["name"]]


# --- the third fix wave (R20, 2026-10-29): the review's adversarial probes ------------------

_JOB = ("org/quartz/Job#",)


def _class(name: str) -> CallArgument:
    return CallArgument(kind="class", symbol=f"{_JOBS}{name}#")


def _string(value: str) -> CallArgument:
    return CallArgument(kind="string", value=value)


def _rows_of(rows: list[dict]) -> list[tuple]:
    return sorted(
        (str(row["name"]), str(_handler_of(row)), str(row["expression"]), row["resolution"])
        for row in rows
    )


def _cron_helper() -> tuple[str, list]:
    """`Trigger trigger(String cron)`, returning `newTrigger().withSchedule(cronSchedule(
    cron)).build()`."""
    jvm = "(Ljava/lang/String;)Lorg/quartz/Trigger;"
    helper = _MODULE + method_descriptor(_TRIGGERS, "trigger", jvm)
    trigger = _cron_trigger(helper)
    trigger[1] = trigger[1].model_copy(
        update={"arguments": [CallArgument(kind="parameter", value=0)]}
    )
    return jvm, [
        _method_symbol("trigger", jvm),
        *trigger,
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=5),
        ),
    ]


def _for_job_helper(parameter: str) -> tuple[str, list]:
    """`t(<parameter> job, String cron)` building `newTrigger().forJob(job)
    .withSchedule(cronSchedule(cron)).build()`."""
    builder = "Lorg/quartz/TriggerBuilder;"
    jvm = f"({parameter}Ljava/lang/String;)V"
    helper = _MODULE + method_descriptor(_TRIGGERS, "t", jvm)
    return jvm, [
        _method_symbol("t", jvm),
        _site(helper, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1),
        _site(
            helper,
            1,
            TRIGGER_BUILDER,
            "forJob",
            f"({parameter}){builder}",
            receiver=1,
            result=2,
            arguments=(CallArgument(kind="parameter", value=0),),
        ),
        _site(
            helper,
            2,
            CRON_BUILDER,
            "cronSchedule",
            "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
            result=3,
            arguments=(CallArgument(kind="parameter", value=1),),
        ),
        _site(
            helper,
            3,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){builder}",
            receiver=2,
            result=4,
            arguments=(CallArgument(kind="unresolved", source=3),),
        ),
        _site(helper, 4, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=4, result=5),
        MethodReturnFact(document_id="doc_1", method=helper, ordinal=0, value=None),
    ]


def _classes(*names: str) -> list:
    return [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *(
            fact
            for name in names
            for fact in _job_class(name, interfaces=_JOB, declares=("execute",))
        ),
    ]


def test_four_callers_of_one_helper_are_their_own_four_rows(tmp_path: Path):
    """P1: `addJob(jobClass, cron)` called `(A, c1)`, `(B, c2)`, `(C, c1)`, `(A, c2)`: the
    four rows the calls make, each `resolved`, and not B@c1 or C@c2."""
    facts = _add_job_facts(
        "(Ljava/lang/Class;Ljava/lang/String;)V",
        CallArgument(kind="parameter", value=1),
        {
            "a1": (_class("AJob"), _string("c1")),
            "b2": (_class("BJob"), _string("c2")),
            "c1x": (_class("CJob"), _string("c1")),
            "a2": (_class("AJob"), _string("c2")),
        },
    ) + _job_class("CJob", interfaces=_JOB, declares=("execute",))
    assert _rows_of(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved"),
        ("None", "AJob#execute", "c2", "resolved"),
        ("None", "BJob#execute", "c2", "resolved"),
        ("None", "CJob#execute", "c1", "resolved"),
    ]


def test_a_branched_class_keeps_its_callers_cron(tmp_path: Path):
    """P2: `addJob(c ? A : B, "c1")` and `addJob(C, "c2")`: A and B at c1, each `narrowed`;
    C at c2, `resolved`."""
    merge = CallArgument(kind="merge", candidates=[_class("AJob"), _class("BJob")])
    facts = _add_job_facts(
        "(Ljava/lang/Class;Ljava/lang/String;)V",
        CallArgument(kind="parameter", value=1),
        {"first": (merge, _string("c1")), "second": (_class("CJob"), _string("c2"))},
    ) + _job_class("CJob", interfaces=_JOB, declares=("execute",))
    assert _rows_of(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "narrowed"),
        ("None", "BJob#execute", "c1", "narrowed"),
        ("None", "CJob#execute", "c2", "resolved"),
    ]


def test_a_trigger_handed_to_a_scheduling_helper_keeps_its_cron(tmp_path: Path):
    """P3: `sched(Trigger t, Class k)` calls `scheduleJob(newJob(k).build(), t)`; `x()`
    calls `sched(trigger("c1"), AJob)` and `y()` `sched(trigger("c2"), BJob)`: A@c1, B@c2."""
    trigger_jvm, trigger = _cron_helper()
    sched_jvm = "(Lorg/quartz/Trigger;Ljava/lang/Class;)V"
    sched = _MODULE + method_descriptor(_TRIGGERS, "sched", sched_jvm)
    facts = [
        *_classes("AJob", "BJob"),
        *trigger,
        _method_symbol("sched", sched_jvm),
        _site(
            sched,
            0,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=1,
            arguments=(CallArgument(kind="parameter", value=1),),
        ),
        _site(sched, 1, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=1, result=2),
        _site(
            sched,
            2,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=9,
            result=3,
            arguments=(
                CallArgument(kind="unresolved", source=2),
                CallArgument(kind="parameter", value=0),
            ),
        ),
        MethodReturnFact(document_id="doc_1", method=sched, ordinal=0, value=None),
    ]
    for name, job, cron in (("x", "AJob", "c1"), ("y", "BJob", "c2")):
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [
            _method_symbol(name, "()V"),
            _site(
                caller, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string(cron),)
            ),
            _site(
                caller,
                1,
                _TRIGGERS,
                "sched",
                sched_jvm,
                arguments=(CallArgument(kind="unresolved", source=1), _class(job)),
            ),
        ]
    assert _rows_of(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved"),
        ("None", "BJob#execute", "c2", "resolved"),
    ]


def _one_trigger_two_calls(second: str, key: str | None = None) -> list:
    """P4's shape: `x()` schedules `trigger("c1")` with AJob; `y()` builds ONE trigger
    `trigger("c2")` and hands it to `scheduler.scheduleJob(newJob(BJob).build(), t)`, then
    to `scheduleJob(<second>, t)` — `newJob(CJob).build()`, or (`second="same"`) the same
    BJob detail again."""
    trigger_jvm, trigger = _cron_helper()
    facts = [*_classes("AJob", "BJob", "CJob"), *trigger]
    for name, jobs, cron in (("x", ["AJob"], "c1"), ("y", ["BJob", second], "c2")):
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [
            _method_symbol(name, "()V"),
            _site(
                caller, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string(cron),)
            ),
        ]
        for index, job in enumerate(jobs):
            at = 10 + 10 * index
            if job != "same":
                keyed = key is not None and name == "y"
                facts += [
                    _site(
                        caller,
                        at - 5 if keyed else at,
                        JOB_BUILDER,
                        "newJob",
                        f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
                        result=at - 5 if keyed else at,
                        arguments=(_class(job),),
                    ),
                    _site(
                        caller,
                        at + 1,
                        JOB_BUILDER,
                        "build",
                        "()Lorg/quartz/JobDetail;",
                        receiver=at,
                        result=at + 1,
                    ),
                ]
                if keyed:
                    # `newJob(X).withIdentity(key).build()`.
                    facts.append(
                        _site(
                            caller,
                            at - 4,
                            JOB_BUILDER,
                            "withIdentity",
                            f"(Ljava/lang/String;){_JOB_BUILDER_TYPE}",
                            receiver=at - 5,
                            result=at,
                            arguments=(_string(str(key)),),
                        )
                    )
            detail = 11 if job == "same" else at + 1
            facts.append(
                _site(
                    caller,
                    at + 2,
                    "org/quartz/Scheduler#",
                    "scheduleJob",
                    _SCHEDULE_JVM,
                    receiver=99,
                    result=at + 2,
                    arguments=(
                        CallArgument(kind="unresolved", source=detail),
                        CallArgument(kind="unresolved", source=1),
                    ),
                )
            )
    return facts


def _refused_rows(rows: list[dict]) -> list[tuple]:
    return sorted(
        (str(_handler_of(row)), str(row["expression"]), row["resolution"], str(row["refused"]))
        for row in rows
    )


@pytest.mark.pins("scheduled_chain.a-STATED-hand-off-keeps-the-trigger")
@pytest.mark.pins("scheduled_chain.a-call-the-framework-REFUSES-is-marked-refused")
def test_one_trigger_scheduled_with_two_jobs_is_a_row_each(tmp_path: Path):
    """P4: `x()` schedules `trigger("c1")` with AJob; `y()` schedules ONE trigger
    `trigger("c2")` with BJob and then with CJob: A@c1 and B@c2 resolved, and C@c2 resolved
    AND REFUSED.

    **Re-pinned by the user's rulings of 2026-11-02**: rule 7 ("predict the framework's
    behavior exactly, including its errors") and the refused column ("B: refused column";
    a refused row keeps the resolution it was read at). Measured, CP-55 rows 24, 27, 40-41
    (Quartz 2.5.1; 2.3.2 read by hand, the same): `StdScheduler` hands `scheduleJob(JobDetail,
    Trigger)` to `QuartzScheduler`, which binds a trigger that names no job to the job
    handed in (`setJobKey(job.getKey())`), throws "Trigger does not reference given job!"
    where it names another, and changes nothing else of the trigger: the cron stays `c2`.
    Two jobs built with no `withIdentity` never share a key (rows 30, 39). So the first call
    binds the trigger to BJob, and the second is refused: CJob never runs on `c2`, and the
    row says so rather than dropping it or calling the trigger unknown."""
    rows = _scheduled(tmp_path, _one_trigger_two_calls("CJob"))
    assert _refused_rows(rows) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "resolved", "trigger is already bound to BJob"),
    ]


def _placed(facts: list, caller: str, places: dict[int, tuple[int | None, bool]]) -> list:
    """`facts`, with `caller`'s sites at `places` given their position in its control flow
    (`dominator`, `on_every_exit`; D00 §5, spec 2026-11-02 rule 9)."""
    return [
        fact.model_copy(
            update={"dominator": places[fact.ordinal][0], "on_every_exit": places[fact.ordinal][1]}
        )
        if isinstance(fact, CallSiteFact) and fact.caller == caller and fact.ordinal in places
        else fact
        for fact in facts
    ]


@pytest.mark.pins("scheduled_chain.a-refusal-needs-the-binder-to-have-RUN-BEFORE-on-every-path")
def test_one_trigger_scheduled_on_two_branches_is_not_refused(tmp_path: Path):
    """Review 2's C3: `if (useB) scheduler.scheduleJob(newJob(BJob).build(), t); else
    scheduler.scheduleJob(newJob(CJob).build(), t);` — P4's two calls, now on two branches
    (spec 2026-11-02 rule 9). The window still holds BJob's call before CJob's, but it is not
    on CJob's `dominator` chain, so it did not run before it on every path: CJob runs on `c2`
    whenever `useB` is false. Its row is `partial` and unmarked, never refused, and so CJob
    stays a root."""
    y = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    branched = {
        0: (None, True),
        10: (0, False),
        11: (10, False),
        12: (11, False),
        20: (0, False),
        21: (20, False),
        22: (21, False),
    }
    roots: list[str] = []
    rows = _scheduled(tmp_path, _placed(_one_trigger_two_calls("CJob"), y, branched), roots=roots)
    assert any("/CJob#execute(" in root for root in roots), roots
    assert _refused_rows(rows) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "partial", "None"),
    ]


@pytest.mark.pins("scheduled_chain.the-JOB-handed-to-scheduleJob-is-STATED")
def test_one_trigger_scheduled_twice_with_the_same_job_is_one_row(tmp_path: Path):
    """The same BJob detail handed to `scheduleJob` twice with one trigger: ONE row, B@c2
    `resolved` [the user's ruling of 2026-11-02, "option B"]. The catalog states both
    arguments: the trigger is bound and otherwise unchanged, and the JOB is not changed by
    Quartz's own code at all — it reads its key and class, stores it and hands it to the
    registered `SchedulerListener`s (CP-55 rows 27, 32, 35, 49-73, Quartz 2.5.1 and 2.3.2) —
    and this module implements no listener. So the second call names the same job, which
    Quartz's binding check accepts (row 27, `JobKey.equals`), and the two calls are one row.

    **Not built:** every job store in the jar then refuses the second STORE of that key
    (`ObjectAlreadyExistsException`, rows 31-37, 43); which store a module runs is
    configuration, so the second call is not marked refused (the user, 2026-11-02)."""
    rows = _scheduled(tmp_path, _one_trigger_two_calls("same"))
    assert _refused_rows(rows) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
    ]


def _listener(does: bool) -> list:
    """`Listen implements SchedulerListener` with a `jobAdded(JobDetail job)` body that does
    nothing to `job`, or (`does`) calls `((JobDetailImpl) job).setJobClass(CJob.class)` on
    it."""
    owner = f"{_JOBS}Listen#"
    jvm = "(Lorg/quartz/JobDetail;)V"
    method = _MODULE + method_descriptor(owner, "jobAdded", jvm)
    facts: list = [
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + owner,
            construct_kind="class",
            interfaces=["org/quartz/SchedulerListener#"],
        ),
        SymbolFact(
            document_id="doc_1", symbol=method, construct_kind="method", enclosing=_MODULE + owner
        ),
        MethodReturnFact(document_id="doc_1", method=method, ordinal=0, value=None),
    ]
    if does:
        facts.append(
            CallSiteFact(
                document_id="doc_1",
                caller=method,
                target=CallTarget(
                    owner="org/quartz/impl/JobDetailImpl#",
                    name="setJobClass",
                    descriptor="(Ljava/lang/Class;)V",
                ),
                invoke_kind="virtual",
                ordinal=0,
                receiver_parameter=0,
                arguments=[_class("CJob")],
            )
        )
    return facts


@pytest.mark.pins("scheduled_chain.the-JOB-handed-to-scheduleJob-is-STATED")
def test_a_module_listener_that_does_nothing_to_the_job_leaves_it_stated(tmp_path: Path):
    """The module implements `SchedulerListener.jobAdded`, and Quartz hands it every job
    `scheduleJob` stores (CP-55 rows 49, 61). Its body is code the module has, read as a
    lambda's capture is (rule 2): this one does nothing to its parameter, so it cannot change
    the job, and the same job scheduled twice is still one row."""
    rows = _scheduled(tmp_path, [*_one_trigger_two_calls("same"), *_listener(does=False)])
    assert _refused_rows(rows) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
    ]


@pytest.mark.pins("scheduled_chain.a-module-LISTENER-is-read-as-a-capture")
def test_a_module_listener_that_touches_the_job_makes_it_unknown(tmp_path: Path):
    """The same listener calling `((JobDetailImpl) job).setJobClass(CJob.class)` — which
    changes the job outright: when it runs is not known and what it does cannot be placed, so the job after the first `scheduleJob` is unknown
    (`escapes`, rule 2): the second call's row names no job, `partial`, never guessed."""
    rows = _scheduled(tmp_path, [*_one_trigger_two_calls("same"), *_listener(does=True)])
    assert _refused_rows(rows) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
        ("None", "c2", "partial", "None"),
    ]


@pytest.mark.pins("scheduled_chain.a-job-whose-trigger-ESCAPES-keeps-its-row")
def test_a_job_whose_trigger_escapes_keeps_its_row(tmp_path: Path):
    """`t = trigger("c2"); Lib.touch(t); scheduler.scheduleJob(newJob(CJob).build(), t)`:
    `Lib.touch` is code this module does not have and no catalog states what it does, so the
    trigger CJob is scheduled with is unknown (rule 2). CJob keeps its row — trigger, name
    and cron unknown, `partial` — rather than disappearing (the user's ruling of 2026-11-02,
    rule 4's own row with an unknown part; `unread_triggers`)."""
    trigger_jvm, trigger = _cron_helper()
    caller = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    facts = [
        *_classes("CJob"),
        *trigger,
        _method_symbol("y", "()V"),
        _site(caller, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string("c2"),)),
        _touched(caller, 5, 1, "Lorg/quartz/Trigger;"),
        _site(
            caller,
            10,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=10,
            arguments=(_class("CJob"),),
        ),
        _site(caller, 11, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=10, result=11),
        _site(
            caller,
            12,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=99,
            result=12,
            arguments=(
                CallArgument(kind="unresolved", source=11),
                CallArgument(kind="unresolved", source=1),
            ),
        ),
    ]
    assert _refused_rows(_scheduled(tmp_path, facts)) == [
        ("CJob#execute", "None", "partial", "None"),
        ("None", "c2", "partial", "None"),
    ]


def _for_job_then_schedule(scheduled: str, key: str | None, readable: bool = True) -> list:
    """`m()` builds `newTrigger().forJob("x").withSchedule(cronSchedule("0 0 * * * ?"))
    .build()` — or, `readable=False`, `forJob(<a value the walk cannot read>)` — then hands it
    to `scheduler.scheduleJob(newJob(<scheduled>)[.withIdentity(key)].build(), t)`. `Jobs#x()`
    builds `newJob(XJob).withIdentity("x")`, the job `forJob("x")` names."""
    caller = _MODULE + method_descriptor(_TRIGGERS, "m", "()V")
    trigger = _trigger_for_job(caller, "x")
    if not readable:
        trigger[1] = trigger[1].model_copy(update={"arguments": [CallArgument(kind="unresolved")]})
    facts = [
        *_classes("XJob", scheduled),
        *_job_chain(f"{_JOBS}Jobs#x().", "XJob", "x"),
        _method_symbol("m", "()V"),
        *trigger,
        *[
            site.model_copy(update={"ordinal": site.ordinal + 10})
            for site in _job_chain(caller, scheduled, *((key,) if key else ()))
        ],
    ]
    # `_job_chain` numbers its values 1-3; moved to ordinals 10-12, they keep their values,
    # which do not collide with the trigger's 1-5 only where renumbered.
    facts = [
        fact.model_copy(
            update={
                "result": None if fact.result is None else fact.result + 20,
                "receiver": None if fact.receiver is None else fact.receiver + 20,
            }
        )
        if isinstance(fact, CallSiteFact) and fact.caller == caller and fact.ordinal >= 10
        else fact
        for fact in facts
    ]
    facts.append(
        _site(
            caller,
            20,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=99,
            result=40,
            arguments=(
                CallArgument(kind="unresolved", source=23),
                CallArgument(kind="unresolved", source=5),
            ),
        )
    )
    return facts


@pytest.mark.pins("scheduled_chain.the-FIRST-BIND-is-the-builders-forJob")
@pytest.mark.pins("scheduled_chain.a-forJob-row-takes-the-refusal-of-EVERY-storing-call")
def test_a_trigger_bound_by_forJob_refuses_another_job(tmp_path: Path):
    """`forJob("x")` binds the trigger to job `DEFAULT.x` when it is BUILT, so it is the
    first bind on every path; `scheduleJob(newJob(YJob).build(), t)` then names a job with
    another key, and Quartz throws "Trigger does not reference given job!" (CP-55 row 44,
    measured on exactly this shape). YJob's row is kept, marked refused.

    **And XJob's row takes the refusal too** (review 2, M1): the trigger is stored only by a
    call that stores it, and the one call that would is refused, so nothing is stored and
    XJob never runs on this trigger — refused, with why, and no root. Re-pinned from
    `XJob … resolved, not refused`."""
    rows = _scheduled(tmp_path, _for_job_then_schedule("YJob", None))
    assert _refused_rows(rows) == [
        (
            "XJob#execute",
            "0 0 * * * ?",
            "resolved",
            (
                "trigger is never stored: every call that schedules it is refused, as it is "
                "already bound to job DEFAULT.x"
            ),
        ),
        ("YJob#execute", "0 0 * * * ?", "resolved", "trigger is already bound to job DEFAULT.x"),
    ]


@pytest.mark.pins("scheduled_chain.a-call-the-reader-does-NOT-PAIR-may-store-the-trigger")
@pytest.mark.pins("chains.a-reader-that-PAIRS-every-send-takes-one-end")
def test_a_forJob_trigger_also_stored_by_a_call_the_reader_does_not_pair_keeps_its_row(
    tmp_path: Path,
):
    """The same `forJob("x")` trigger also handed to `scheduler.scheduleJob(t)` — the
    one-argument form, which stores a trigger that already names its job and which the
    reader does not pair. XJob may run through it, so XJob's row stands as it is; only the
    refused two-argument call's YJob row is marked."""
    facts = _for_job_then_schedule("YJob", None)
    caller = _MODULE + method_descriptor(_TRIGGERS, "m", "()V")
    facts.append(
        _site(
            caller,
            30,
            "org/quartz/Scheduler#",
            "scheduleJob",
            "(Lorg/quartz/Trigger;)Ljava/util/Date;",
            receiver=99,
            result=41,
            arguments=(CallArgument(kind="unresolved", source=5),),
        )
    )
    assert _refused_rows(_scheduled(tmp_path, facts)) == [
        ("XJob#execute", "0 0 * * * ?", "resolved", "None"),
        ("YJob#execute", "0 0 * * * ?", "resolved", "trigger is already bound to job DEFAULT.x"),
    ]


def _helper_schedules_twice() -> list:
    """Review 2's C1 probe: `sched(JobDetail j, Trigger t) { scheduler.scheduleJob(j, t); }`,
    and `y() { t = trigger("c2"); sched(newJob(BJob).build(), t); sched(newJob(CJob).build(),
    t); }` — P4 with its pairing call moved into a helper."""
    trigger_jvm, trigger = _cron_helper()
    sched_jvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)V"
    sched = _MODULE + method_descriptor(_TRIGGERS, "sched", sched_jvm)
    y = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    facts = [
        *_classes("BJob", "CJob"),
        *trigger,
        _method_symbol("sched", sched_jvm),
        _site(
            sched,
            0,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=9,
            result=1,
            arguments=(
                CallArgument(kind="parameter", value=0),
                CallArgument(kind="parameter", value=1),
            ),
        ),
        MethodReturnFact(document_id="doc_1", method=sched, ordinal=1, value=None),
        _method_symbol("y", "()V"),
        _site(y, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string("c2"),)),
    ]
    for index, job in enumerate(("BJob", "CJob")):
        at = 10 + 10 * index
        facts += [
            _site(
                y,
                at,
                JOB_BUILDER,
                "newJob",
                f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
                result=at,
                arguments=(_class(job),),
            ),
            _site(
                y,
                at + 1,
                JOB_BUILDER,
                "build",
                "()Lorg/quartz/JobDetail;",
                receiver=at,
                result=at + 1,
            ),
            _site(
                y,
                at + 2,
                _TRIGGERS,
                "sched",
                sched_jvm,
                arguments=(
                    CallArgument(kind="unresolved", source=at + 1),
                    CallArgument(kind="unresolved", source=1),
                ),
            ),
        ]
    return facts


@pytest.mark.pins("scheduled_chain.a-binder-is-read-in-the-FRAME-that-entered-it")
def test_a_helper_that_schedules_called_twice_refuses_the_second_job(tmp_path: Path):
    """Review 2, C1: each call of `sched` is its own execution. The first binds the trigger to
    BJob, read through the call that ENTERED `sched` (`y@12`), never through the second; so
    the second is refused exactly as P4 inline is (CP-55 rows 40-41)."""
    assert _refused_rows(_scheduled(tmp_path, _helper_schedules_twice())) == [
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "resolved", "trigger is already bound to BJob"),
    ]


@pytest.mark.pins("scheduled_chain.a-refusal-needs-the-binder-to-have-RUN-BEFORE-on-every-path")
@pytest.mark.pins("values.a-binder-INSIDE-a-helper-runs-before-only-on-every-exit")
def test_a_helper_that_schedules_on_one_branch_refuses_nothing(tmp_path: Path):
    """`sched(j, t) { if (ok) scheduler.scheduleJob(j, t); }`, called twice: the first call's
    `scheduleJob` is not `on_every_exit` in `sched`, so it did not bind the trigger before the
    second call on every path (rule 9, across a hand-off). The second job's row is `partial`
    and unmarked."""
    sched = _MODULE + method_descriptor(
        _TRIGGERS, "sched", "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)V"
    )
    rows = _scheduled(tmp_path, _placed(_helper_schedules_twice(), sched, {0: (None, False)}))
    assert _refused_rows(rows) == [
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "partial", "None"),
    ]


def _trigger_maker_schedules() -> tuple[str, list]:
    """`Trigger mk() { t = trigger("c2"); scheduler.scheduleJob(newJob(BJob).build(), t); return
    t; }`, and `y() { t = mk(); scheduler.scheduleJob(newJob(CJob).build(), t); }`: the first
    bind is inside a callee whose RETURN the trigger's path reads. Returns `mk`'s symbol."""
    trigger_jvm, trigger = _cron_helper()
    mk = _MODULE + method_descriptor(_TRIGGERS, "mk", "()Lorg/quartz/Trigger;")
    y = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    facts = [
        *_classes("BJob", "CJob"),
        *trigger,
        _method_symbol("mk", "()Lorg/quartz/Trigger;"),
        _site(mk, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string("c2"),)),
        MethodReturnFact(
            document_id="doc_1",
            method=mk,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=1),
        ),
        _method_symbol("y", "()V"),
        _site(y, 0, _TRIGGERS, "mk", "()Lorg/quartz/Trigger;", result=1),
    ]
    for caller, at, job in ((mk, 10, "BJob"), (y, 20, "CJob")):
        facts += [
            _site(
                caller,
                at,
                JOB_BUILDER,
                "newJob",
                f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
                result=at,
                arguments=(_class(job),),
            ),
            _site(
                caller,
                at + 1,
                JOB_BUILDER,
                "build",
                "()Lorg/quartz/JobDetail;",
                receiver=at,
                result=at + 1,
            ),
            _site(
                caller,
                at + 2,
                "org/quartz/Scheduler#",
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=99,
                result=at + 2,
                arguments=(
                    CallArgument(kind="unresolved", source=at + 1),
                    CallArgument(kind="unresolved", source=1),
                ),
            ),
        ]
    return mk, facts


@pytest.mark.pins("values.a-binder-in-a-RETURNED-callee-ran-before-through-its-call")
def test_a_bind_inside_a_callee_whose_return_is_read_runs_before_the_callers_call(tmp_path: Path):
    """The bind in `mk` is `on_every_exit` there, and `mk()` is on the second call's
    `dominator` chain, so it ran first on every path (rule 9, across a return): the second job
    is refused, as P4 inline is."""
    _, facts = _trigger_maker_schedules()
    assert _refused_rows(_scheduled(tmp_path, facts)) == [
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "resolved", "trigger is already bound to BJob"),
    ]


@pytest.mark.pins("scheduled_chain.a-refusal-needs-the-binder-to-have-RUN-BEFORE-on-every-path")
def test_a_bind_on_one_branch_of_a_returned_callee_refuses_nothing(tmp_path: Path):
    """The same, with `mk`'s `scheduleJob` on one branch: not `on_every_exit`, so whether it
    bound the trigger before `y`'s call is undecided — no refusal."""
    mk, facts = _trigger_maker_schedules()
    rows = _scheduled(tmp_path, _placed(facts, mk, {12: (11, False)}))
    assert _refused_rows(rows) == [
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "partial", "None"),
    ]


def _job_helper_twice() -> list:
    """Review 2's C2 probe: `JobDetail job(Class c) { return newJob(c).build(); }`, and `y()`
    hands one trigger to `scheduleJob(job(BJob.class), t)` then `scheduleJob(job(CJob.class),
    t)` — one `build()` site, two executions."""
    trigger_jvm, trigger = _cron_helper()
    job_jvm = "(Ljava/lang/Class;)Lorg/quartz/JobDetail;"
    job = _MODULE + method_descriptor(_TRIGGERS, "job", job_jvm)
    y = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    facts = [
        *_classes("BJob", "CJob"),
        *trigger,
        _method_symbol("job", job_jvm),
        _site(
            job,
            0,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=1,
            arguments=(CallArgument(kind="parameter", value=0),),
        ),
        _site(job, 1, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=1, result=2),
        MethodReturnFact(
            document_id="doc_1",
            method=job,
            ordinal=2,
            value=CallArgument(kind="unresolved", source=2),
        ),
        _method_symbol("y", "()V"),
        _site(y, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string("c2"),)),
    ]
    for index, cls in enumerate(("BJob", "CJob")):
        at = 10 + 10 * index
        facts += [
            _site(y, at, _TRIGGERS, "job", job_jvm, result=at, arguments=(_class(cls),)),
            _site(
                y,
                at + 1,
                "org/quartz/Scheduler#",
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=99,
                result=at + 1,
                arguments=(
                    CallArgument(kind="unresolved", source=at),
                    CallArgument(kind="unresolved", source=1),
                ),
            ),
        ]
    return facts


@pytest.mark.pins("scheduled_chain.ONE-BUILD-is-one-job-only-in-ONE-EXECUTION")
def test_one_build_site_reached_through_two_calls_is_two_jobs(tmp_path: Path):
    """Review 2, C2: `job(c)`'s one `build()` runs once per call, and each run names its job
    `Key.createUniqueName` (CP-55 rows 30, 39), so the two jobs' keys differ. "The same
    `build()`" is the same site in the same execution — here two — so the second call is
    refused."""
    assert _refused_rows(_scheduled(tmp_path, _job_helper_twice())) == [
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "resolved", "trigger is already bound to BJob"),
    ]


def _built_job(caller: str, at: int, cls: str) -> tuple[list, int]:
    """`newJob(<cls>.class).build()` at ordinals `at`, `at + 2`; its value is `at + 2`."""
    return [
        _site(
            caller,
            at,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=at,
            arguments=(_class(cls),),
        ),
        _site(
            caller,
            at + 2,
            JOB_BUILDER,
            "build",
            "()Lorg/quartz/JobDetail;",
            receiver=at,
            result=at + 2,
        ),
    ], at + 2


def _schedule_job(caller: str, ordinal: int, job: CallArgument, trigger: CallArgument):
    return _site(
        caller,
        ordinal,
        "org/quartz/Scheduler#",
        "scheduleJob",
        _SCHEDULE_JVM,
        receiver=99,
        result=ordinal,
        arguments=(job, trigger),
    )


def _outer_binds_first(inner: tuple[str, str]) -> list:
    """Review 2's re-review N1/N2 shape: `y(){ t = trigger("c2"); scheduleJob(newJob(BJob)
    .build(), t); h(t); }`, where `h(Trigger t)` makes two `scheduleJob` calls with `t`:
    `inner` names their jobs — `("CJob", "CJob")` is ONE `c = newJob(CJob).build()` handed to
    both, `("DJob", "CJob")` two jobs built in turn."""
    trigger_jvm, trigger = _cron_helper()
    y = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    h_jvm = "(Lorg/quartz/Trigger;)V"
    h = _MODULE + method_descriptor(_TRIGGERS, "h", h_jvm)
    facts = [
        *_classes("BJob", "CJob", "DJob"),
        *trigger,
        _method_symbol("y", "()V"),
        _site(y, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string("c2"),)),
        _method_symbol("h", h_jvm),
        MethodReturnFact(document_id="doc_1", method=h, ordinal=20, value=None),
    ]
    parameter = CallArgument(kind="parameter", value=0)
    if inner[0] == inner[1]:
        sites, c = _built_job(h, 0, inner[0])
        facts += [
            *sites,
            _schedule_job(h, 5, CallArgument(kind="unresolved", source=c), parameter),
            _schedule_job(h, 6, CallArgument(kind="unresolved", source=c), parameter),
        ]
    else:
        for at, cls in ((0, inner[0]), (10, inner[1])):
            sites, made = _built_job(h, at, cls)
            facts += [
                *sites,
                _schedule_job(h, at + 5, CallArgument(kind="unresolved", source=made), parameter),
            ]
    sites, b = _built_job(y, 10, "BJob")
    facts += [
        *sites,
        _schedule_job(
            y,
            15,
            CallArgument(kind="unresolved", source=b),
            CallArgument(kind="unresolved", source=1),
        ),
        _site(y, 16, _TRIGGERS, "h", h_jvm, arguments=(CallArgument(kind="unresolved", source=1),)),
    ]
    return facts


@pytest.mark.pins("scheduled_chain.the-FIRST-BINDER-is-first-in-RUN-order")
def test_a_call_in_the_outer_frame_binds_before_the_calls_of_a_helper(tmp_path: Path):
    """Re-review N1: `y` binds `t` to BJob, THEN calls `h(t)`, whose two calls schedule one
    CJob detail. The walk meets `h`'s frame first and `y`'s after, but `y`'s call RAN first:
    both of `h`'s calls name a job whose key is not BJob's, so both are refused (CP-55 rows
    40-41), and CJob has no row that runs."""
    assert _refused_rows(_scheduled(tmp_path, _outer_binds_first(("CJob", "CJob")))) == [
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "resolved", "trigger is already bound to BJob"),
    ]


@pytest.mark.pins("scheduled_chain.the-FIRST-BINDER-is-first-in-RUN-order")
def test_a_refusal_names_the_job_bound_first_in_run_order(tmp_path: Path):
    """Re-review N2: `h` schedules DJob then CJob after `y` bound BJob. Both are refused, and
    each names BJob — the job the trigger is truly bound to — never DJob, which `h`'s own
    first call only tried to bind."""
    assert _refused_rows(_scheduled(tmp_path, _outer_binds_first(("DJob", "CJob")))) == [
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "resolved", "trigger is already bound to BJob"),
        ("DJob#execute", "c2", "resolved", "trigger is already bound to BJob"),
    ]


@pytest.mark.pins("scheduled_chain.a-pairing-call-with-NO-PAIRING-is-undecided")
def test_a_forJob_row_whose_only_storing_call_is_unread_is_partial(tmp_path: Path):
    """Re-review N3: `forJob("x")`, then `Lib.touch(t)` (a jar may re-bind it), then the only
    storing call `scheduleJob(newJob(YJob).build(), t)`. Whether Quartz refuses that call is
    not known, so whether XJob ever runs on `t` is not known either: XJob is `partial`, not
    `resolved`, and not marked."""
    facts = _for_job_then_schedule("YJob", None)
    caller = _MODULE + method_descriptor(_TRIGGERS, "m", "()V")
    facts.append(_touched(caller, 15, 5, "Lorg/quartz/Trigger;"))
    assert _refused_rows(_scheduled(tmp_path, facts)) == [
        ("XJob#execute", "0 0 * * * ?", "partial", "None"),
        ("YJob#execute", "None", "partial", "None"),
    ]


@pytest.mark.pins("scheduled_chain.a-CYCLE-keeps-the-row-as-ESCAPES-does")
def test_a_trigger_through_a_recursive_helper_keeps_its_jobs_row(tmp_path: Path):
    """Review 2, M3: `rec(Trigger t) { rec(t); }` before `scheduleJob(newJob(CJob).build(),
    t)`: the window over the trigger ends `cycle` (rule 1). Like `escapes`, that is a path
    whose trigger is unknown, and rule 4 never drops its row: CJob keeps `CJob@None
    partial`."""
    trigger_jvm, trigger = _cron_helper()
    caller = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    rec_jvm = "(Lorg/quartz/Trigger;)V"
    rec = _MODULE + method_descriptor(_TRIGGERS, "rec", rec_jvm)
    facts = [
        *_classes("CJob"),
        *trigger,
        _method_symbol("y", "()V"),
        _site(caller, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string("c2"),)),
        _method_symbol("rec", rec_jvm),
        _site(
            rec, 0, _TRIGGERS, "rec", rec_jvm, arguments=(CallArgument(kind="parameter", value=0),)
        ),
        MethodReturnFact(document_id="doc_1", method=rec, ordinal=1, value=None),
        _site(
            caller,
            5,
            _TRIGGERS,
            "rec",
            rec_jvm,
            arguments=(CallArgument(kind="unresolved", source=1),),
        ),
        _site(
            caller,
            10,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=10,
            arguments=(_class("CJob"),),
        ),
        _site(caller, 11, JOB_BUILDER, "build", "()Lorg/quartz/JobDetail;", receiver=10, result=11),
        _site(
            caller,
            12,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=99,
            result=12,
            arguments=(
                CallArgument(kind="unresolved", source=11),
                CallArgument(kind="unresolved", source=1),
            ),
        ),
    ]
    assert _refused_rows(_scheduled(tmp_path, facts)) == [
        ("CJob#execute", "None", "partial", "None"),
        ("None", "c2", "partial", "None"),
    ]


@pytest.mark.pins("scheduled_chain.a-LISTENER-re-entered-is-a-CYCLE")
def test_a_listener_that_schedules_the_job_it_is_handed_does_not_recurse(tmp_path: Path):
    """Review 2, M2: a module `jobAdded(JobDetail job) { scheduler.scheduleJob(job, trigger); }`
    hands the job back to the call that handed it in. Reading that body again while it is
    being read is a repeat (rule 1's `cycle`), never an unbounded recursion; the body does
    something to the job, so the job after the first call is unknown, as for any listener
    that does (rule 2)."""
    facts = _one_trigger_two_calls("same") + _listener(does=False)
    owner = f"{_JOBS}Listen#"
    method = _MODULE + method_descriptor(owner, "jobAdded", "(Lorg/quartz/JobDetail;)V")
    facts.append(
        CallSiteFact(
            document_id="doc_1",
            caller=method,
            target=CallTarget(
                owner="org/quartz/Scheduler#", name="scheduleJob", descriptor=_SCHEDULE_JVM
            ),
            invoke_kind="interface",
            ordinal=0,
            receiver_field="com/acme/X#s.",
            arguments=[CallArgument(kind="parameter", value=0), CallArgument(kind="unresolved")],
        )
    )
    assert _refused_rows(_scheduled(tmp_path, facts)) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
        ("None", "c2", "partial", "None"),
    ]


@pytest.mark.pins("scheduled_chain.ONE-JOBKEY-is-one-job-to-the-refusal")
def test_a_trigger_bound_by_forJob_accepts_the_job_it_names(tmp_path: Path):
    """The same trigger handed to `scheduleJob(newJob(XJob).withIdentity("x").build(), t)`:
    the job's key IS the one `forJob("x")` bound, so Quartz's check passes and nothing is
    refused — XJob on `0 0 * * * ?`, one row, `resolved`."""
    rows = _scheduled(tmp_path, _for_job_then_schedule("XJob", "x"))
    assert _refused_rows(rows) == [("XJob#execute", "0 0 * * * ?", "resolved", "None")]


@pytest.mark.pins("scheduled_chain.an-UNREAD-first-bind-decides-nothing")
def test_a_forJob_key_the_walk_cannot_read_decides_nothing(tmp_path: Path):
    """`forJob(<unreadable>)`: the trigger IS bound when it is built, but to which job is not
    known, so whether `scheduleJob(newJob(YJob).build(), t)` is refused is not decided —
    never guessed either way. YJob's row is kept, not marked, and no surer than `partial`."""
    rows = _scheduled(tmp_path, _for_job_then_schedule("YJob", None, readable=False))
    assert _refused_rows(rows) == [("YJob#execute", "0 0 * * * ?", "partial", "None")]


@pytest.mark.pins("scheduled_chain.ONE-JOBKEY-is-one-job-to-the-refusal")
def test_a_second_job_with_the_trigger_jobs_key_is_not_refused(tmp_path: Path):
    """BJob and CJob both built `withIdentity("j")`: Quartz compares the trigger's job KEY
    with the job's (CP-55 row 27, `JobKey.equals`), and the keys are equal, so its check
    does not refuse the second call and no row is marked refused. (The store's refusal of a
    second job under one key, rows 31-37, is stated in the probe and not built: which store
    a module runs is configuration.) Pins that the comparison is by key, never by class."""
    rows = _scheduled(tmp_path, _one_trigger_two_calls("CJob", key="j"))
    assert _refused_rows(rows) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "c2", "resolved", "None"),
    ]


@pytest.mark.pins("values.a-hand-off-to-code-we-do-NOT-have-escapes")
def test_a_call_whose_effect_no_catalog_states_stays_unknown(tmp_path: Path):
    """Rule 2 beside rule 7: with the catalogs' `hand_off_effects` taken away, the first
    `scheduleJob` is a hand-off into a jar this module does not have, so the trigger the
    second call is handed is unknown — `C` with no cron, `partial` — and nothing is marked
    refused, since nothing states what the call does."""
    catalog = replace(_quartz(_catalogs()), hand_off_effects=())
    rows = _scheduled(tmp_path, _one_trigger_two_calls("CJob"), catalog)
    assert _refused_rows(rows) == [
        ("AJob#execute", "c1", "resolved", "None"),
        ("BJob#execute", "c2", "resolved", "None"),
        ("CJob#execute", "None", "partial", "None"),
    ]


@pytest.mark.pins("quartz.a-KEYED-job-is-paired-on-its-keys-path")
def test_a_JobKey_handed_through_a_helper_keeps_its_callers_cron(tmp_path: Path):
    """P5: `t(JobKey k, String cron)` builds `newTrigger().forJob(k).withSchedule(
    cronSchedule(cron)).build()`; `k1()` calls `t(jobKey("a"), "c1")` and `k2()`
    `t(jobKey("b"), "c2")`, with jobs keyed `a`→AJob and `b`→BJob. The key is paired on the
    path the walk took to the `jobKey` call: A@c1 and B@c2 (R20: all four cells
    `resolved`)."""
    jvm, helper = _for_job_helper("Lorg/quartz/JobKey;")
    facts = [
        *_classes("AJob", "BJob"),
        *_job_chain(f"{_JOBS}Jobs#a().", "AJob", "a"),
        *_job_chain(f"{_JOBS}Jobs#b().", "BJob", "b"),
        *helper,
    ]
    for name, key, cron in (("k1", "a", "c1"), ("k2", "b", "c2")):
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [
            _method_symbol(name, "()V"),
            _site(
                caller,
                0,
                "org/quartz/JobKey#",
                "jobKey",
                "(Ljava/lang/String;)Lorg/quartz/JobKey;",
                result=1,
                arguments=(_string(key),),
            ),
            _site(
                caller,
                1,
                _TRIGGERS,
                "t",
                jvm,
                arguments=(CallArgument(kind="unresolved", source=1), _string(cron)),
            ),
        ]
    assert _rows_of(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved"),
        ("None", "BJob#execute", "c2", "resolved"),
    ]


def test_a_JobDetail_handed_through_a_helper_keeps_its_callers_cron(tmp_path: Path):
    """P6: the same with `forJob(JobDetail)`, the callers passing `newJob(X).build()`."""
    jvm, helper = _for_job_helper("Lorg/quartz/JobDetail;")
    facts = [*_classes("AJob", "BJob"), *helper]
    for name, job, cron in (("k1", "AJob", "c1"), ("k2", "BJob", "c2")):
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [
            _method_symbol(name, "()V"),
            *_job_chain(caller, job),
            _site(
                caller,
                3,
                _TRIGGERS,
                "t",
                jvm,
                arguments=(CallArgument(kind="unresolved", source=3), _string(cron)),
            ),
        ]
    assert _rows_of(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved"),
        ("None", "BJob#execute", "c2", "resolved"),
    ]


def _touched(caller: str, ordinal: int, source: int, type_: str) -> CallSiteFact:
    """`Lib.touch(value)`: the value handed to a method in a jar this module does not have,
    which the walk answers `escapes` (spec 2026-11-02 rule 2)."""
    return _site(
        caller,
        ordinal,
        "com/other/Lib#",
        "touch",
        f"({type_})V",
        arguments=(CallArgument(kind="unresolved", source=source),),
    )


@pytest.mark.pins("scheduled_chain.a-JOB-that-ESCAPES-keeps-its-row")
def test_a_job_handed_where_the_walk_cannot_follow_keeps_its_row(tmp_path: Path):
    """P6 with `k2()` handing its built job to `Lib.touch(job)` before `t(job, "c2")`: what
    the jar does to the job is not known (rule 2), so that path names no job. Its row stays,
    with no handler, beside k1's `AJob @ c1` (the user's ruling of 2026-11-02, rule 4's own row
    with an unknown part; `built_jobs`)."""
    jvm, helper = _for_job_helper("Lorg/quartz/JobDetail;")
    facts = [*_classes("AJob", "BJob"), *helper]
    for name, job, cron, touched in (("k1", "AJob", "c1", False), ("k2", "BJob", "c2", True)):
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [_method_symbol(name, "()V"), *_job_chain(caller, job)]
        if touched:
            facts.append(_touched(caller, 3, 3, "Lorg/quartz/JobDetail;"))
        facts.append(
            _site(
                caller,
                4,
                _TRIGGERS,
                "t",
                jvm,
                arguments=(CallArgument(kind="unresolved", source=3), _string(cron)),
            )
        )
    assert _rows_of(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved"),
        ("None", "None", "c2", "partial"),
    ]


@pytest.mark.pins("scheduled_chain.a-KEY-that-ESCAPES-keeps-its-row")
def test_a_job_key_handed_where_the_walk_cannot_follow_keeps_its_row(tmp_path: Path):
    """P5 with `k2()` handing its `jobKey("b")` to `Lib.touch(key)` before `t(key, "c2")`:
    the key on that path is not known, so its row stays naming no job (`built_keys`)."""
    jvm, helper = _for_job_helper("Lorg/quartz/JobKey;")
    facts = [
        *_classes("AJob", "BJob"),
        *_job_chain(f"{_JOBS}Jobs#a().", "AJob", "a"),
        *_job_chain(f"{_JOBS}Jobs#b().", "BJob", "b"),
        *helper,
    ]
    for name, key, cron, touched in (("k1", "a", "c1", False), ("k2", "b", "c2", True)):
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [
            _method_symbol(name, "()V"),
            _site(
                caller,
                0,
                "org/quartz/JobKey#",
                "jobKey",
                "(Ljava/lang/String;)Lorg/quartz/JobKey;",
                result=1,
                arguments=(_string(key),),
            ),
        ]
        if touched:
            facts.append(_touched(caller, 1, 1, "Lorg/quartz/JobKey;"))
        facts.append(
            _site(
                caller,
                2,
                _TRIGGERS,
                "t",
                jvm,
                arguments=(CallArgument(kind="unresolved", source=1), _string(cron)),
            )
        )
    assert _rows_of(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved"),
        ("None", "None", "c2", "partial"),
    ]


@pytest.mark.pins("scheduled_chain.a-SCHEDULE-that-ESCAPES-keeps-its-row")
def test_a_schedule_handed_where_the_walk_cannot_follow_keeps_its_row(tmp_path: Path):
    """`withSchedule(pick())`, where `pick()` returns `cronSchedule("c1")` on one return and,
    on the other, `cronSchedule("c2")` after handing it to `Lib.touch(b)`. The second path's
    schedule is not known: its own row, kind `cron` (what `pick` is declared to return) and
    no expression, beside `c1` — never dropped because another path read a chain
    (`schedules`)."""
    cron_type = "Lorg/quartz/CronScheduleBuilder;"
    pick_jvm = f"(){cron_type}"
    pick = _MODULE + method_descriptor(_TRIGGERS, "pick", pick_jvm)
    caller = _MODULE + method_descriptor(_TRIGGERS, "hourly", "()Lorg/quartz/Trigger;")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        _method_symbol("pick", pick_jvm),
        _method_symbol("hourly", "()Lorg/quartz/Trigger;"),
        *(
            _site(
                pick,
                ordinal,
                CRON_BUILDER,
                "cronSchedule",
                f"(Ljava/lang/String;){cron_type}",
                result=ordinal + 1,
                arguments=(_string(cron),),
            )
            for ordinal, cron in ((0, "c1"), (1, "c2"))
        ),
        _touched(pick, 2, 2, cron_type),
        *(
            MethodReturnFact(
                document_id="doc_1",
                method=pick,
                ordinal=ordinal,
                value=CallArgument(kind="unresolved", source=ordinal + 1),
            )
            for ordinal in (0, 1)
        ),
        *_scheduled_with(
            caller, [_site(caller, 1, _TRIGGERS, "pick", pick_jvm, result=2)], schedule_source=2
        ),
    ]
    rows = _scheduled(tmp_path, facts)
    assert sorted((row["trigger"], str(row["expression"]), row["resolution"]) for row in rows) == [
        ("cron", "None", "partial"),
        ("cron", "c1", "partial"),
    ]


@pytest.mark.pins("quartz.an-UNTIED-part-is-kept-only-where-every-path-agrees")
@pytest.mark.pins("quartz.an-UNTIED-part-is-NAMED")
def test_an_untied_cron_that_differs_between_paths_is_null(tmp_path: Path):
    """P8: `x()` calls `scheduleJob(id(newJob(AJob).build()), id(trigger("c1")))` and `y()`
    the same with BJob and `"c2"`. No one path holds a pairing (`id` twice), and the cron
    differs between paths, so no row can say which cron its job runs on: one `partial` row
    per job, cron NULL, `expression_source` naming the helper whose parameter it is — never
    A@c2 or B@c1, pairings no execution builds (R20)."""
    trigger_jvm, trigger = _cron_helper()
    id_jvm = "(Ljava/lang/Object;)Ljava/lang/Object;"
    identity = _MODULE + method_descriptor(_TRIGGERS, "id", id_jvm)
    facts = [
        *_classes("AJob", "BJob"),
        *trigger,
        _method_symbol("id", id_jvm),
        MethodReturnFact(
            document_id="doc_1",
            method=identity,
            ordinal=0,
            value=CallArgument(kind="parameter", value=0),
        ),
    ]
    for name, job, cron in (("x", "AJob", "c1"), ("y", "BJob", "c2")):
        caller = _MODULE + method_descriptor(_TRIGGERS, name, "()V")
        facts += [
            _method_symbol(name, "()V"),
            *_job_chain(caller, job),
            _site(
                caller,
                3,
                _TRIGGERS,
                "id",
                id_jvm,
                result=6,
                arguments=(CallArgument(kind="unresolved", source=3),),
            ),
            _site(
                caller, 4, _TRIGGERS, "trigger", trigger_jvm, result=4, arguments=(_string(cron),)
            ),
            _site(
                caller,
                5,
                _TRIGGERS,
                "id",
                id_jvm,
                result=7,
                arguments=(CallArgument(kind="unresolved", source=4),),
            ),
            _site(
                caller,
                6,
                "org/quartz/Scheduler#",
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=9,
                result=8,
                arguments=(
                    CallArgument(kind="unresolved", source=6),
                    CallArgument(kind="unresolved", source=7),
                ),
            ),
        ]
    rows = _scheduled(tmp_path, facts)
    assert _rows_of(rows) == [
        ("None", "AJob#execute", "None", "partial"),
        ("None", "BJob#execute", "None", "partial"),
    ]
    assert all("Triggers#trigger(" in str(row["expression_source"]) for row in rows), rows
    # `c1` and `c2` are in the code: the cron is untied, the job each row names is not.
    assert [row["untied"] for row in rows] == [["expression"], ["expression"]]


# --- the fourth fix wave (R21, 2026-10-29): the review's fourth probes ---------------------
# Ported from the reviewer's `test_adv4.py`, named by its probe ids; each expected value is
# the probe's truth.


def _q_rows(rows: list[dict]) -> list[tuple]:
    return sorted(
        (
            str(row["name"]),
            str(_handler_of(row)),
            str(row["expression"]),
            row["resolution"],
            str(row["expression_source"]).split("/")[-1].split("(")[0],
        )
        for row in rows
    )


_Q_JOB = ("org/quartz/Job#",)
_Q_B = "Lorg/quartz/TriggerBuilder;"
_Q_S = "Ljava/lang/String;"
_Q_KEY = "org/quartz/JobKey#"
_Q_KEY_T = "Lorg/quartz/JobKey;"
_Q_SCHED = "org/quartz/Scheduler#"


def _q_cls(name):
    return CallArgument(kind="class", symbol=f"{_JOBS}{name}#")


def _q_s(v):
    return CallArgument(kind="string", value=v)


def _q_u(n):
    return CallArgument(kind="unresolved", source=n)


def _q_p(n):
    return CallArgument(kind="parameter", value=n)


def _q_m(name, jvm="()V"):
    return _MODULE + method_descriptor(_TRIGGERS, name, jvm)


def _q_trig(caller, base, cron, forjob=None, forjob_desc=None):
    """newTrigger()[.forJob(x)].withSchedule(cronSchedule(cron)).build(); result base+5."""
    sites = [_site(caller, base, TRIGGER_BUILDER, "newTrigger", f"(){_Q_B}", result=base + 1)]
    cur = base + 1
    if forjob is not None:
        sites.append(
            _site(
                caller,
                base + 1,
                TRIGGER_BUILDER,
                "forJob",
                f"({forjob_desc}){_Q_B}",
                receiver=cur,
                result=base + 2,
                arguments=(forjob,),
            )
        )
        cur = base + 2
    sites += [
        _site(
            caller,
            base + 2,
            CRON_BUILDER,
            "cronSchedule",
            "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
            result=base + 3,
            arguments=(cron,),
        ),
        _site(
            caller,
            base + 3,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){_Q_B}",
            receiver=cur,
            result=base + 4,
            arguments=(_q_u(base + 3),),
        ),
        _site(
            caller,
            base + 4,
            TRIGGER_BUILDER,
            "build",
            "()Lorg/quartz/Trigger;",
            receiver=base + 4,
            result=base + 5,
        ),
    ]
    return sites


def _q_job(caller, base, klass, identity=None):
    """newJob(klass)[.withIdentity(identity)].build(); result base+3."""
    sites = [
        _site(
            caller,
            base,
            JOB_BUILDER,
            "newJob",
            f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
            result=base + 1,
            arguments=(klass,),
        )
    ]
    cur = base + 1
    if identity is not None:
        sites.append(
            _site(
                caller,
                base + 1,
                JOB_BUILDER,
                "withIdentity",
                f"({_Q_S}){_JOB_BUILDER_TYPE}",
                receiver=cur,
                result=base + 2,
                arguments=(identity,),
            )
        )
        cur = base + 2
    sites.append(
        _site(
            caller,
            base + 2,
            JOB_BUILDER,
            "build",
            "()Lorg/quartz/JobDetail;",
            receiver=cur,
            result=base + 3,
        )
    )
    return sites


def _q_base_facts(*jobs):
    f = [SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class")]
    for j in jobs:
        f += _job_class(j, interfaces=_Q_JOB, declares=("execute",))
    return f


def _q_keyed_job(name, klass, key):
    sym = _q_m(name)
    return [
        _method_symbol(name, "()V"),
        *_q_job(sym, 0, _q_cls(klass), _q_s(key)),
        MethodReturnFact(document_id="doc_1", method=sym, ordinal=0, value=None),
    ]


def _q_t_keyhelper():
    """t(JobKey k, String cron){ newTrigger().forJob(k).withSchedule(cronSchedule(cron)).build() } returns trigger."""
    jvm = f"({_Q_KEY_T}{_Q_S})Lorg/quartz/Trigger;"
    t = _q_m("t", jvm)
    return (
        jvm,
        t,
        [
            _method_symbol("t", jvm),
            *_q_trig(t, 0, _q_p(1), _q_p(0), _Q_KEY_T),
            MethodReturnFact(document_id="doc_1", method=t, ordinal=0, value=_q_u(5)),
        ],
    )


def _q_id_shape(jobs_and_crons, job_helper=False):
    tjvm = f"({_Q_S})Lorg/quartz/Trigger;"
    t = _q_m("trigger", tjvm)
    id_jvm = "(Ljava/lang/Object;)Ljava/lang/Object;"
    ident = _q_m("id", id_jvm)
    jjvm = "(Ljava/lang/Class;)Lorg/quartz/JobDetail;"
    jh = _q_m("mk", jjvm)
    facts = _q_base_facts("AJob", "BJob", "CJob") + [
        _method_symbol("trigger", tjvm),
        *_q_trig(t, 0, _q_p(0)),
        MethodReturnFact(document_id="doc_1", method=t, ordinal=0, value=_q_u(5)),
        _method_symbol("id", id_jvm),
        MethodReturnFact(document_id="doc_1", method=ident, ordinal=0, value=_q_p(0)),
        _method_symbol("mk", jjvm),
        *_q_job(jh, 0, _q_p(0)),
        MethodReturnFact(document_id="doc_1", method=jh, ordinal=0, value=_q_u(3)),
    ]
    for i, (j, cron) in enumerate(jobs_and_crons):
        name = f"x{i}"
        sym = _q_m(name)
        if job_helper:
            jsites = [_site(sym, 0, _TRIGGERS, "mk", jjvm, result=3, arguments=(_q_cls(j),))]
        else:
            jsites = _q_job(sym, 0, _q_cls(j))
        facts += [
            _method_symbol(name, "()V"),
            *jsites,
            _site(sym, 3, _TRIGGERS, "id", id_jvm, result=6, arguments=(_q_u(3),)),
            _site(sym, 4, _TRIGGERS, "trigger", tjvm, result=4, arguments=(_q_s(cron),)),
            _site(sym, 5, _TRIGGERS, "id", id_jvm, result=7, arguments=(_q_u(4),)),
            _site(
                sym,
                6,
                _Q_SCHED,
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=9,
                result=8,
                arguments=(_q_u(6), _q_u(7)),
            ),
        ]
    return facts


@pytest.mark.pins("quartz.paths-through-DIFFERENT-callers-pair-nothing")
def test_probe_q1_distinct_triggers_through_a_scheduling_helper(tmp_path):
    """sched(JobDetail j, Trigger t){ scheduleJob(j,t) }
    x(){ sched(newJob(A).build(), <trigger c1 built in x>) }  y(){ same B, c2 }. Truth A@c1, B@c2."""
    sjvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)V"
    sched = _q_m("sched", sjvm)
    facts = _q_base_facts("AJob", "BJob") + [
        _method_symbol("sched", sjvm),
        _site(
            sched,
            0,
            _Q_SCHED,
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=99,
            result=1,
            arguments=(_q_p(0), _q_p(1)),
        ),
        MethodReturnFact(document_id="doc_1", method=sched, ordinal=0, value=None),
    ]
    for name, j, cron in (("x", "AJob", "c1"), ("y", "BJob", "c2")):
        sym = _q_m(name)
        facts += [
            _method_symbol(name, "()V"),
            *_q_job(sym, 0, _q_cls(j)),
            *_q_trig(sym, 10, _q_s(cron)),
            _site(sym, 20, _TRIGGERS, "sched", sjvm, arguments=(_q_u(3), _q_u(15))),
        ]
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved", "None"),
        ("None", "BJob#execute", "c2", "resolved", "None"),
    ]


def test_probe_q1b_one_trigger_helper_jobs_per_caller_through_sched(tmp_path):
    """trigger(String c) helper; sched(JobDetail j, Trigger t); x(){ sched(newJob(A), trigger("c1")) }
    y(){ sched(newJob(B), trigger("c2")) }. Truth A@c1, B@c2."""
    sjvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)V"
    tjvm = "(Ljava/lang/String;)Lorg/quartz/Trigger;"
    sched, t = _q_m("sched", sjvm), _q_m("trigger", tjvm)
    facts = _q_base_facts("AJob", "BJob") + [
        _method_symbol("sched", sjvm),
        _site(
            sched,
            0,
            _Q_SCHED,
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=99,
            result=1,
            arguments=(_q_p(0), _q_p(1)),
        ),
        MethodReturnFact(document_id="doc_1", method=sched, ordinal=0, value=None),
        _method_symbol("trigger", tjvm),
        *_q_trig(t, 0, _q_p(0)),
        MethodReturnFact(document_id="doc_1", method=t, ordinal=0, value=_q_u(5)),
    ]
    for name, j, cron in (("x", "AJob", "c1"), ("y", "BJob", "c2")):
        sym = _q_m(name)
        facts += [
            _method_symbol(name, "()V"),
            *_q_job(sym, 0, _q_cls(j)),
            _site(sym, 10, _TRIGGERS, "trigger", tjvm, result=11, arguments=(_q_s(cron),)),
            _site(sym, 20, _TRIGGERS, "sched", sjvm, arguments=(_q_u(3), _q_u(11))),
        ]
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved", "None"),
        ("None", "BJob#execute", "c2", "resolved", "None"),
    ]


def test_probe_q2_key_built_by_a_helper_taking_the_name(tmp_path):
    """key(String n){ return jobKey(n) }; k1(){ t(key("a"),"c1") } k2(){ t(key("b"),"c2") }. Truth A@c1, B@c2."""
    jvm, _, tf = _q_t_keyhelper()
    kjvm = f"({_Q_S}){_Q_KEY_T}"
    key = _q_m("key", kjvm)
    facts = (
        _q_base_facts("AJob", "BJob")
        + _q_keyed_job("ja", "AJob", "a")
        + _q_keyed_job("jb", "BJob", "b")
        + tf
        + [
            _method_symbol("key", kjvm),
            _site(key, 0, _Q_KEY, "jobKey", f"({_Q_S}){_Q_KEY_T}", result=1, arguments=(_q_p(0),)),
            MethodReturnFact(document_id="doc_1", method=key, ordinal=0, value=_q_u(1)),
        ]
    )
    for name, k, cron in (("k1", "a", "c1"), ("k2", "b", "c2")):
        sym = _q_m(name)
        facts += [
            _method_symbol(name, "()V"),
            _site(sym, 0, _TRIGGERS, "key", kjvm, result=1, arguments=(_q_s(k),)),
            _site(sym, 1, _TRIGGERS, "t", jvm, result=2, arguments=(_q_u(1), _q_s(cron))),
        ]
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved", "None"),
        ("None", "BJob#execute", "c2", "resolved", "None"),
    ]


def test_probe_q4_branched_cron_path_tied_class(tmp_path):
    """addJob(Class, String cron); a(){ addJob(A, cond?"c1":"c2") } b(){ addJob(B, "c3") }."""
    merge = CallArgument(kind="merge", candidates=[_q_s("c1"), _q_s("c2")])
    facts = _add_job_facts(
        "(Ljava/lang/Class;Ljava/lang/String;)V",
        _q_p(1),
        {"a": (_q_cls("AJob"), merge), "b": (_q_cls("BJob"), _q_s("c3"))},
    )
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "narrowed", "None"),
        ("None", "AJob#execute", "c2", "narrowed", "None"),
        ("None", "BJob#execute", "c3", "resolved", "None"),
    ]


def test_probe_q4b_branched_class_and_branched_cron_one_caller(tmp_path):
    """a(){ addJob(cond?A:B, cond2?"c1":"c2") } b(){ addJob(C, "c3") }."""
    mc = CallArgument(kind="merge", candidates=[_q_cls("AJob"), _q_cls("BJob")])
    ms = CallArgument(kind="merge", candidates=[_q_s("c1"), _q_s("c2")])
    facts = _add_job_facts(
        "(Ljava/lang/Class;Ljava/lang/String;)V",
        _q_p(1),
        {"a": (mc, ms), "b": (_q_cls("CJob"), _q_s("c3"))},
    )
    facts += _job_class("CJob", interfaces=_Q_JOB, declares=("execute",))
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "narrowed", "None"),
        ("None", "AJob#execute", "c2", "narrowed", "None"),
        ("None", "BJob#execute", "c1", "narrowed", "None"),
        ("None", "BJob#execute", "c2", "narrowed", "None"),
        ("None", "CJob#execute", "c3", "resolved", "None"),
    ]


def test_probe_q5_one_trigger_helper_keyed_from_one_caller_detail_from_another(tmp_path):
    """t(JobKey k, String cron) returns a trigger with forJob(k).
    k1(){ t(jobKey("a"), "c1") }   (keyed; job a = AJob elsewhere)
    k2(){ scheduleJob(newJob(B).withIdentity("b").build(), t(jobKey("b"), "c2")) }
    Truth: A@c1, B@c2."""
    jvm, _, tf = _q_t_keyhelper()
    facts = _q_base_facts("AJob", "BJob") + _q_keyed_job("ja", "AJob", "a") + tf
    k1, k2 = _q_m("k1"), _q_m("k2")
    facts += [
        _method_symbol("k1", "()V"),
        _site(k1, 0, _Q_KEY, "jobKey", f"({_Q_S}){_Q_KEY_T}", result=1, arguments=(_q_s("a"),)),
        _site(k1, 1, _TRIGGERS, "t", jvm, result=2, arguments=(_q_u(1), _q_s("c1"))),
    ]
    facts += [
        _method_symbol("k2", "()V"),
        *_q_job(k2, 10, _q_cls("BJob"), _q_s("b")),
        _site(k2, 0, _Q_KEY, "jobKey", f"({_Q_S}){_Q_KEY_T}", result=1, arguments=(_q_s("b"),)),
        _site(k2, 1, _TRIGGERS, "t", jvm, result=2, arguments=(_q_u(1), _q_s("c2"))),
        _site(
            k2,
            2,
            _Q_SCHED,
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=99,
            result=30,
            arguments=(_q_u(13), _q_u(2)),
        ),
    ]
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved", "None"),
        ("None", "BJob#execute", "c2", "resolved", "None"),
    ]


def test_probe_q5b_pairing_helper_detail_and_key_mixed(tmp_path):
    """sched(JobDetail j, Trigger t){ scheduleJob(j, t) } with t from t(JobKey,cron):
    k1(){ sched(newJob(A).withIdentity("a").build(), t(jobKey("a"), "c1")) }
    k2(){ sched(newJob(B).withIdentity("b").build(), t(jobKey("b"), "c2")) }. Truth A@c1, B@c2."""
    jvm, _, tf = _q_t_keyhelper()
    sjvm = "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)V"
    sched = _q_m("sched", sjvm)
    facts = (
        _q_base_facts("AJob", "BJob")
        + tf
        + [
            _method_symbol("sched", sjvm),
            _site(
                sched,
                0,
                _Q_SCHED,
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=99,
                result=1,
                arguments=(_q_p(0), _q_p(1)),
            ),
            MethodReturnFact(document_id="doc_1", method=sched, ordinal=0, value=None),
        ]
    )
    for name, j, k, cron in (("k1", "AJob", "a", "c1"), ("k2", "BJob", "b", "c2")):
        sym = _q_m(name)
        facts += [
            _method_symbol(name, "()V"),
            *_q_job(sym, 10, _q_cls(j), _q_s(k)),
            _site(sym, 0, _Q_KEY, "jobKey", f"({_Q_S}){_Q_KEY_T}", result=1, arguments=(_q_s(k),)),
            _site(sym, 1, _TRIGGERS, "t", jvm, result=2, arguments=(_q_u(1), _q_s(cron))),
            _site(sym, 2, _TRIGGERS, "sched", sjvm, arguments=(_q_u(13), _q_u(2))),
        ]
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved", "None"),
        ("None", "BJob#execute", "c2", "resolved", "None"),
    ]


def test_probe_q6_untied_paths_agree_on_cron_disagree_on_job(tmp_path):
    rows = _scheduled(tmp_path, _q_id_shape([("AJob", "c1"), ("BJob", "c1")]))
    assert _q_rows(rows) == [
        ("None", "AJob#execute", "c1", "partial", "None"),
        ("None", "BJob#execute", "c1", "partial", "None"),
    ]
    # Every part agrees, and a trigger with no `withIdentity` has no name in the code: nothing
    # is untied.
    assert [row["untied"] for row in rows] == [None, None]


def test_probe_q6b_untied_job_helper_agree_cron(tmp_path):
    rows = _scheduled(tmp_path, _q_id_shape([("AJob", "c1"), ("BJob", "c1")], job_helper=True))
    assert _q_rows(rows) == [("None", "None", "c1", "partial", "None")]
    assert [row["untied"] for row in rows] == [["handler"]]


@pytest.mark.pins("quartz.an-UNTIED-part-is-NAMED")
def test_probe_q6c_untied_job_helper_differ_both(tmp_path):
    rows = _scheduled(tmp_path, _q_id_shape([("AJob", "c1"), ("BJob", "c2")], job_helper=True))
    assert _q_rows(rows) == [("None", "None", "None", "partial", "Triggers#trigger")]
    assert [row["untied"] for row in rows] == [["handler", "expression"]]


def test_probe_q6d_untied_three_callers_partial_agreement(tmp_path):
    rows = _scheduled(tmp_path, _q_id_shape([("AJob", "c1"), ("BJob", "c2"), ("CJob", "c1")]))
    assert [row["untied"] for row in rows] == [["expression"]] * 3
    assert _q_rows(rows) == [
        ("None", "AJob#execute", "None", "partial", "Triggers#trigger"),
        ("None", "BJob#execute", "None", "partial", "Triggers#trigger"),
        ("None", "CJob#execute", "None", "partial", "Triggers#trigger"),
    ]


def test_probe_q11_keyed_through_id_on_two_calls(tmp_path):
    """k1(){ t(id(jobKey("a")), id("c1")) }  k2(){ t(id(jobKey("b")), id("c2")) }. Truth A@c1, B@c2;
    acceptable: those, or partial with NULL parts. Never A@c2/B@c1."""
    jvm, _, tf = _q_t_keyhelper()
    id_jvm = "(Ljava/lang/Object;)Ljava/lang/Object;"
    ident = _q_m("id", id_jvm)
    facts = (
        _q_base_facts("AJob", "BJob")
        + _q_keyed_job("ja", "AJob", "a")
        + _q_keyed_job("jb", "BJob", "b")
        + tf
        + [
            _method_symbol("id", id_jvm),
            MethodReturnFact(document_id="doc_1", method=ident, ordinal=0, value=_q_p(0)),
        ]
    )
    for name, k, cron in (("k1", "a", "c1"), ("k2", "b", "c2")):
        sym = _q_m(name)
        facts += [
            _method_symbol(name, "()V"),
            _site(sym, 0, _Q_KEY, "jobKey", f"({_Q_S}){_Q_KEY_T}", result=1, arguments=(_q_s(k),)),
            _site(sym, 1, _TRIGGERS, "id", id_jvm, result=2, arguments=(_q_u(1),)),
            _site(sym, 2, _TRIGGERS, "id", id_jvm, result=3, arguments=(_q_s(cron),)),
            _site(sym, 3, _TRIGGERS, "t", jvm, result=4, arguments=(_q_u(2), _q_u(3))),
        ]
    assert _q_rows(_scheduled(tmp_path, facts)) == [
        ("None", "AJob#execute", "c1", "resolved", "None"),
        ("None", "BJob#execute", "c2", "resolved", "None"),
    ]


def _scheduled_on_many_branches(count: int) -> list:
    """`y(){ t = trigger("c2"); if (f1) scheduleJob(newJob(AJob).build(), t); … if (fN) …;
    scheduleJob(newJob(CJob).build(), t); }` — each earlier call a stated hand-off of the trigger
    on its own branch, so the last call's trigger window splits `count` times; its own job is
    built after them, so the job is read whatever the trigger window does."""
    trigger_jvm, trigger = _cron_helper()
    y = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    facts = [
        *_classes("AJob", "CJob"),
        *trigger,
        _method_symbol("y", "()V"),
        _site(y, 0, _TRIGGERS, "trigger", trigger_jvm, result=1, arguments=(_string("c2"),)),
    ]
    places: dict[int, tuple[int | None, bool]] = {0: (None, True)}

    def scheduled(at: int, job: str) -> list:
        return [
            _site(
                y,
                at,
                JOB_BUILDER,
                "newJob",
                f"(Ljava/lang/Class;){_JOB_BUILDER_TYPE}",
                result=at,
                arguments=(_class(job),),
            ),
            _site(
                y,
                at + 1,
                JOB_BUILDER,
                "build",
                "()Lorg/quartz/JobDetail;",
                receiver=at,
                result=at + 1,
            ),
            _site(
                y,
                at + 2,
                "org/quartz/Scheduler#",
                "scheduleJob",
                _SCHEDULE_JVM,
                receiver=99,
                result=at + 2,
                arguments=(
                    CallArgument(kind="unresolved", source=at + 1),
                    CallArgument(kind="unresolved", source=1),
                ),
            ),
        ]

    for branch in range(count):
        at = 10 + 3 * branch
        facts += scheduled(at, "AJob")
        places.update({at: (0, False), at + 1: (at, False), at + 2: (at + 1, False)})
    facts += scheduled(40, "CJob")
    places.update({40: (0, True), 41: (40, True), 42: (41, True)})
    return _placed(facts, y, places)


@pytest.mark.pins("scheduled_chain.a-CAPPED-walk-keeps-its-row")
def test_a_walk_past_the_path_cap_keeps_the_last_calls_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Review 3 re-review, m-A: a walk past the path cap answers `non_enumerable`. Like `escapes`
    and `cycle`, that is a part not read on the path, never a reason to drop a row. With the cap
    lowered to one path, the last call's trigger window (two branched calls before it) passes
    it: its job is still read, so CJob keeps its row, the trigger unknown, `partial`."""
    monkeypatch.setattr(terms, "PATH_CAP", 1)
    rows = _scheduled(tmp_path, _scheduled_on_many_branches(2))
    assert ("CJob#execute", "None", "partial", "None") in _refused_rows(rows), _refused_rows(rows)


def _trigger_helper_on_branches() -> list:
    """`base(){ tb = newTrigger(); if (x) tb.withIdentity("a"); if (y) tb.startNow(); return tb;
    }` and `y(){ scheduleJob(newJob(AJob).build(), base().withSchedule(cronSchedule(c)).build());
    }`: the trigger's root is in the helper, so the chain is walked back across its return
    (ruling 5), and the helper's two branched calls make that path `partial` (rule 9)."""
    builder = "Lorg/quartz/TriggerBuilder;"
    base_jvm = f"(){builder}"
    helper = _MODULE + method_descriptor(_TRIGGERS, "base", base_jvm)
    y = _MODULE + method_descriptor(_TRIGGERS, "y", "()V")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _TRIGGERS, construct_kind="class"),
        *_job_class("AJob", interfaces=("org/quartz/Job#",), declares=("execute",)),
        _method_symbol("base", base_jvm),
        _site(helper, 0, TRIGGER_BUILDER, "newTrigger", f"(){builder}", result=1),
        _site(
            helper,
            1,
            TRIGGER_BUILDER,
            "withIdentity",
            f"(Ljava/lang/String;){builder}",
            receiver=1,
            result=2,
            arguments=(CallArgument(kind="string", value="a"),),
        ),
        _site(helper, 2, TRIGGER_BUILDER, "startNow", f"(){builder}", receiver=1, result=3),
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=1),
        ),
        _method_symbol("y", "()V"),
        *_job_chain(y, "AJob"),
        _site(y, 3, _TRIGGERS, "base", base_jvm, result=4),
        _site(
            y,
            4,
            CRON_BUILDER,
            "cronSchedule",
            "(Ljava/lang/String;)Lorg/quartz/CronScheduleBuilder;",
            result=5,
            arguments=(CallArgument(kind="string", value="0 0 * * * ?"),),
        ),
        _site(
            y,
            5,
            TRIGGER_BUILDER,
            "withSchedule",
            f"(Lorg/quartz/ScheduleBuilder;){builder}",
            receiver=4,
            result=6,
            arguments=(CallArgument(kind="unresolved", source=5),),
        ),
        _site(y, 6, TRIGGER_BUILDER, "build", "()Lorg/quartz/Trigger;", receiver=6, result=7),
        _site(
            y,
            7,
            "org/quartz/Scheduler#",
            "scheduleJob",
            _SCHEDULE_JVM,
            receiver=20,
            result=8,
            arguments=(
                CallArgument(kind="unresolved", source=3),
                CallArgument(kind="unresolved", source=7),
            ),
        ),
    ]
    return _placed(facts, helper, {0: (None, True), 1: (0, False), 2: (0, False)})


@pytest.mark.pins("scheduled_chain.a-trigger-walked-back-on-a-PARTIAL-path-keeps-its-row")
def test_a_trigger_walked_back_on_a_partial_path_keeps_its_row_partial(tmp_path: Path):
    """Review 3 re-review, M-B, for the Quartz reader: the trigger walked back into a helper
    with two branched calls is read on a `partial` path. Its row is kept — rule 4, never
    dropped — and is no surer than `partial`."""
    rows = _scheduled(tmp_path, _trigger_helper_on_branches())
    assert {(str(_handler_of(row)), row["resolution"]) for row in rows} == {
        ("AJob#execute", "partial")
    }, rows
