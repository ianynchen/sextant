"""What a `scheduled_chain` catalog says, read into one record
(`engines/scheduled_chain/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.scheduled_chain.model import (
    RESOLVED,
    JobRules,
    KeyBuilder,
    LiteralExpression,
    Method,
    Pairing,
    Schedule,
)
from sextant.application.resolve.engines.scheduled_chain.words import (
    ScheduledChainWords,
    words_of,
)
from sextant.application.resolve.shapes.call_facts import FieldSources
from sextant.application.resolve.shapes.chain_entries import (
    NO_CHAIN,
    JoinFilter,
    Root,
    Step,
    Terminals,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_CRON = "org/quartz/CronScheduleBuilder#"
_SIMPLE = "org/quartz/SimpleScheduleBuilder#"
_CALENDAR = "org/quartz/CalendarIntervalScheduleBuilder#"
_DAILY = "org/quartz/DailyTimeIntervalScheduleBuilder#"
_TRIGGER = "org/quartz/TriggerBuilder#"
_JOB = "org/quartz/JobBuilder#"
_SCHEDULER = "org/quartz/Scheduler#"

# Each builder call that returns the builder it is called on, and the builders that have it.
_SETTERS = (
    ("inTimeZone", _CRON, _CALENDAR),
    ("withMisfireHandlingInstructionIgnoreMisfires", _CRON, _SIMPLE, _CALENDAR, _DAILY),
    ("withMisfireHandlingInstructionDoNothing", _CRON, _CALENDAR, _DAILY),
    ("withMisfireHandlingInstructionFireAndProceed", _CRON, _CALENDAR, _DAILY),
    ("withMisfireHandlingInstructionFireNow", _SIMPLE),
    ("withMisfireHandlingInstructionNextWithExistingCount", _SIMPLE),
    ("withMisfireHandlingInstructionNextWithRemainingCount", _SIMPLE),
    ("withMisfireHandlingInstructionNowWithExistingCount", _SIMPLE),
    ("withMisfireHandlingInstructionNowWithRemainingCount", _SIMPLE),
    ("withIntervalInMilliseconds", _SIMPLE),
    ("withIntervalInSeconds", _SIMPLE, _CALENDAR, _DAILY),
    ("withIntervalInMinutes", _SIMPLE, _CALENDAR, _DAILY),
    ("withIntervalInHours", _SIMPLE, _CALENDAR, _DAILY),
    ("withIntervalInDays", _CALENDAR),
    ("withIntervalInWeeks", _CALENDAR),
    ("withIntervalInMonths", _CALENDAR),
    ("withIntervalInYears", _CALENDAR),
    ("withInterval", _CALENDAR, _DAILY),
    ("withRepeatCount", _SIMPLE, _DAILY),
    ("repeatForever", _SIMPLE),
    ("preserveHourOfDayAcrossDaylightSavings", _CALENDAR),
    ("skipDayIfHourDoesNotExist", _CALENDAR),
    ("onDaysOfTheWeek", _DAILY),
    ("onMondayThroughFriday", _DAILY),
    ("onSaturdayAndSunday", _DAILY),
    ("onEveryDay", _DAILY),
    ("startingDailyAt", _DAILY),
    ("endingDailyAt", _DAILY),
    ("endingDailyAfterCount", _DAILY),
)


@pytest.fixture(scope="module")
def quartz() -> Catalog:
    return next(one for one in YamlCatalogSource(catalogs_dir()).load() if one.id == "quartz")


def _says(catalog: Catalog, **words: Any) -> Catalog:
    """`catalog` with each word of `words` in its `matches`, or without it where it is `...`."""
    matches = {**catalog.matches, **words}
    return replace(catalog, matches={k: v for k, v in matches.items() if v is not ...})


def _root(owner: str, method: str) -> Root:
    return Root(
        owners=(owner,),
        method=method,
        descriptor=None,
        captures={},
        direction=None,
        compose=None,
        method_annotation=None,
        continue_via=None,
    )


def _step(method: str, *owners: str, takes: str | None = None, **captures: str) -> Step:
    return Step(
        method=method,
        owners=owners,
        descriptor=None if takes is None else f"({takes})Lorg/quartz/TriggerBuilder;",
        receiver_arg=None,
        captures=captures,
        repeats=(),
        collects=None,
        when=None,
        poisons=(),
        continue_via=None,
        returns_receiver=True,
    )


def test_a_catalog_is_one_record(quartz: Catalog):
    """The trigger chain, whose `build()` is joined to the calls that pair its trigger and whose
    steps end with the `for_job` overloads, and the job chain, which ends at the same `build()`."""
    string = "Ljava/lang/String;"
    context = "Lorg/quartz/JobExecutionContext;"
    assert words_of(quartz) == ScheduledChainWords(
        chain=replace(
            NO_CHAIN,
            roots=(_root(_TRIGGER, "newTrigger"),),
            steps=(
                _step("withIdentity", _TRIGGER, name="arg0", group="arg1"),
                _step("withSchedule", _TRIGGER, schedule="arg0"),
                *(_step(*setter) for setter in _SETTERS),
                _step("forJob", _TRIGGER, takes="Lorg/quartz/JobDetail;", job_detail="arg0"),
                _step("forJob", _TRIGGER, takes=string * 2, job_name="arg0", job_group="arg1"),
                _step("forJob", _TRIGGER, takes=string, job_name="arg0"),
                _step("forJob", _TRIGGER, takes="Lorg/quartz/JobKey;", job_key="arg0"),
            ),
            terminals=Terminals(
                names=frozenset({"build"}),
                bare=("build",),
                via_argument={"build": JoinFilter((_SCHEDULER,), ("scheduleJob", "scheduleJobs"))},
                returns_receiver=(),
            ),
        ),
        job_chain=replace(
            NO_CHAIN,
            roots=(_root(_JOB, "newJob"),),
            steps=(_step("withIdentity", _JOB, name="arg0", group="arg1"),),
            terminals=Terminals(
                names=frozenset({"build"}), bare=("build",), via_argument={}, returns_receiver=()
            ),
        ),
        job_rules=JobRules(
            class_arg=0,
            key_builders=(
                KeyBuilder(("org/quartz/JobKey#",), "jobKey", name=0, group=1),
                KeyBuilder(("org/quartz/JobKey#",), "<init>", name=0, group=1),
            ),
            pairing=(
                Pairing(
                    (_SCHEDULER,),
                    "scheduleJob",
                    "(Lorg/quartz/JobDetail;Lorg/quartz/Trigger;)Ljava/util/Date;",
                    job=0,
                    trigger=1,
                ),
                Pairing(
                    (_SCHEDULER,),
                    "scheduleJob",
                    "(Lorg/quartz/JobDetail;Ljava/util/Set;Z)V",
                    job=0,
                    trigger=1,
                ),
                Pairing((_SCHEDULER,), "scheduleJobs", "(Ljava/util/Map;Z)V", job=0, trigger=0),
            ),
            entry=Method("execute", f"({context})V"),
            templates={
                "org/springframework/scheduling/quartz/QuartzJobBean#": Method(
                    "executeInternal", f"({context})V"
                )
            },
        ),
        kinds={
            _CRON: "cron",
            _SIMPLE: "simple",
            _CALENDAR: "calendarInterval",
            _DAILY: "dailyTimeInterval",
        },
        literal_expression=LiteralExpression(
            owners=(_CRON,),
            method="cronSchedule",
            descriptor=f"({string})Lorg/quartz/CronScheduleBuilder;",
            arg=0,
        ),
        default_group="DEFAULT",
        default_schedule=Schedule("simple", "simpleSchedule()", RESOLVED),
        field_sources=FieldSources(
            value_annotation="org/springframework/beans/factory/annotation/Value#",
            properties_annotation=(
                "org/springframework/boot/context/properties/ConfigurationProperties#"
            ),
            prefix_from="prefix",
            getter_prefixes=("get", "is"),
        ),
    )


def test_a_literal_expression_of_any_overload_has_no_descriptor(quartz: Catalog):
    literal = quartz.matches["literal_expression"]
    absent = {key: value for key, value in literal.items() if key != "descriptor"}
    for same in (absent, {**absent, "descriptor": None}):
        words = words_of(_says(quartz, literal_expression=same))
        assert words is not None and words.literal_expression.descriptor is None


def test_a_key_built_with_no_group_has_none(quartz: Catalog):
    words = words_of(
        _says(quartz, job_key=[{"owner": ["a.B", "c.D"], "method": "of", "name": "arg1"}])
    )

    assert words is not None
    assert words.job_rules.key_builders == (KeyBuilder(("a/B#", "c/D#"), "of", name=1, group=None),)


@pytest.mark.parametrize(
    ("word", "broken", "refused"),
    [
        ("kinds", {}, "`kinds` must be a non-empty mapping"),
        ("literal_expression", {"owner": "a.B", "method": "of"}, "`literal_expression` must be"),
        ("default_group", "", "`default_group` must name"),
        ("default_schedule", {"owner": "a.B", "method": "of"}, "its owner one of `kinds`"),
        ("job_root", {"owner": "a.B", "method": "of"}, "`job_root` must be"),
        ("job_identity_step", [], "`job_identity_step` must be one chain step"),
        ("for_job", {}, "`for_job` a list"),
        ("job_key", [{"owner": "a.B", "method": "of"}], "a `job_key` entry must be"),
        ("pairing", [], "`pairing` must be a non-empty list"),
        ("entry_method", "execute", "`entry_method` must be"),
        ("supertype_dispatch", [{"supertype": ["a.B"]}], "must be one dotted type name"),
        ("field_sources", {}, "field_sources"),
    ],
)
def test_a_broken_word_is_refused(quartz: Catalog, word: str, broken: object, refused: str):
    with pytest.raises(CatalogError, match=refused):
        words_of(_says(quartz, **{word: broken}))


def test_field_sources_with_no_value_is_an_absent_one(quartz: Catalog):
    for absent in (None, ...):
        words = words_of(_says(quartz, field_sources=absent))
        assert words is not None and words.field_sources is None


def test_a_catalog_no_engine_runs_says_nothing_here(quartz: Catalog):
    """A catalog of in-process dispatch may hold a chain, and it holds no job."""
    dispatched = replace(quartz, dispatch={"key": "type", "match": "first", "mechanism": "m"})

    assert words_of(_says(dispatched, kinds=..., job_root=...)) is None
