# How a value is read: the scenarios Sextant handles

This is the reference for every language reader. Before a new reader (or a new framework) adds
a rule for a code shape, find the shape here. If it is here, the reader uses the same answer
and the same mechanism. If it is not here, it is a case to **bring to the user with a count
from real projects** (GUIDELINES §8.9); it is not a case to solve locally.

**How to use this file (mandatory, GUIDELINES §8.9):** before a design question goes to the
user, and before any new word, fact or rule is proposed, find the ROLE of the code shape here
— first in "Find it by role", then in the tables — and quote the row. For a framework in a
new language, first name the Java or Kotlin construct that has the same role. A question or a
proposal that does not quote the row it checked, or say "searched: no row", is not ready.

## Find it by role

| The code does this | Look at |
|---|---|
| A value comes through a helper, a return, a field, a branch | "Helpers", "Branches", "Fields, builders, callables, inheritance" |
| A list or array of values, held in a name or written in place | "Lists and arrays" |
| A route gets its prefix from a mount | "Mounts and prefixes" |
| A handler gives the request to another handler | "Which handler answers" (`shapes/pass_through.py`, catalog word `passes_on`) |
| A marker on the handler (an annotation, a decorator) states the method | "Role → existing catalog word(s)": `annotations[].method`, `method_from` |
| A class handles requests by the names of its methods | "Role → existing catalog word(s)": `dispatch`, `bypassed_by`; an override that calls its parent keeps the rows |
| One registration of a class gives routes at several paths from a rule table (`router.register('users', V)`: `users/` and `users/<pk>/`; the role of a Spring Data REST repository) | `dispatch[].item`, `item_segment`, `path_suffix`; a decorator that makes a method a route of its own (`@action`): `member_routes` with `method_from`, `path_from`, `item_from` (approved 2026-11-29). A registration on an object of a project class that defines a method gives `partial` rows. `tests/application/test_django_rest_framework.py` |
| A registration names a class and the path is built from it (`admin.site.register(Check, ChecksAdmin)`: `api/check/`; the role of a Spring Data REST repository, whose path is its entity's name) | `captures.url.class_path` with `case`, `class_label` (`nested_class`, `supertype` + `package_field` + `field`, `package_before`); a `dispatch` entry with `path`, no `method`, or no `name`; `handler.absent` names the class of a handler that is not written (approved 2026-11-30). A class of the program that defines a method that builds the routes (`get_urls`) gives `partial` rows: `changed_by` (approved 2026-12-01). `tests/application/test_django_admin.py` |
| A library name holds the one object the routes are registered on (`django.contrib.admin.site`; the role of a Spring bean the framework builds) | `router_object: {name, type}` (approved 2026-11-30): a call on the name is a call on the type, a registration on no object is made on it, a mount argument that reads it mounts it. Where the program writes the name, the rows are `partial`. `tests/application/test_django_admin.py` |
| A route names no method | `verbless_serves: any`; `all_methods` |
| A value is behind a call (`URI.create(x)`, `include(x)`, `X.as_view()`) | value-model forms `returns`, `returns_receiver`, `result_returns`, `result_calls`, `returns_new` (the call returns a new object of a stated type); `url_via`, `channel_via`, `identified_by` |
| Something a deployment decides | rule 8, "not evaluated" |
| A module that holds the settings of one deployment (a profile file on the JVM, `application-prod.yml`; a Django settings module) | config-model `sources`: a file pattern with `{-profile}`, or `{from_module_holding: root_setting}` (each module that holds the root setting is an environment named by the module; one `resolved_config` row per name it holds, the value read by the walk, through `from .base import *`; with `key_names: upper_case` on the source, per upper-case name only, Django's own rule, ruled 2026-11-26). A settings module another settings module builds on is no environment unless code starts a process with it, a read of a key `profiles.active_keys` names with the module as its default (`os.environ.setdefault("DJANGO_SETTINGS_MODULE", "app.settings")`; the role of `spring.profiles.active`; ruled 2026-11-26, D3; `::test_a_settings_module_another_builds_on_is_no_environment`). The module the pytest settings name with that key, where it builds on another settings module, is test settings: no environment and no builder (the role of `src/test/resources/application-test.yml`, which is never read; ruled 2026-11-26; `::test_settings_only_the_tests_select_are_no_environment`). `tests/application/test_django_settings.py::test_each_module_holding_the_root_setting_is_an_environment`, `::test_a_settings_module_holds_what_a_star_import_gives_it`, `::test_a_star_import_gives_a_name_its_source_imports_and_writes_again` (a name the star's source imports and then writes again, zulip's `computed_settings`: the taker's name reads the source's own name, with every write of it), `::test_only_an_upper_case_name_is_a_key` |
| A setting written only under a test (`if USE_S3: KEY = env(...)`) | the `resolved_config` row keeps its value and has `config_existence` rows, the test "not evaluated" (ruled 2026-11-27; the role of `endpoint_existence`; a `@ConditionalOnProperty` bean on the JVM). A test the code fixes is decided: true, no condition; false, no value. `tests/application/test_django_settings.py::test_a_setting_written_only_under_a_test_states_the_test` |
| A star import in an arm of an `if` (`if PRODUCTION: from .prod_settings import *` / `else: from .dev_settings import *`, zulip's `configured_settings`) | each variable the star gives the module is a write of the module's name under the arm's test (`field_write.guards`), so the rows above answer: a name the arm alone gives exists under the test, "not evaluated"; a name a star with no test gives too has no one value. Of two stars in one arm the last that gives the name wins. A module that takes the name from this one by a star reads this module's own name. Read in the arms of a top-level `if` alone; a star in an `elif`, a nested `if`, a `try` or a `with` is not read, and a source file that is absent gives nothing. Measured on zulip 2026-11-29: 16 keys that stated the `default_settings` value alone now say "2 values", 6 keys only `dev_settings` gives have a row with the condition. `tests/application/test_django_settings.py::test_a_star_import_under_a_test_is_a_write_under_that_test` (Python only) |
| A config value with a part not read, or an environment read whose default is no literal | a `partial` row: `<not read>/login/`, `${KEY:-<default>}`; a default that is `None`, a written list or another read is stated, `${KEY:-None}`, `${KEY:-["*"]}`, `${A:-${B:-5}}` (ruled 2026-11-27; the walk's expression stays `${KEY}`, so no address takes such a default for a text). `::test_a_value_with_a_part_not_read_is_partial_and_names_the_hole`, `::test_a_default_that_is_no_literal_is_stated_with_the_key` |
| A test on a value the code fixes (a parameter each caller passes a literal for, a name written once) | "Branches": decided per path |
| Code that is not there | reasons `external`, `escapes`. A library that a project uses IS there. |

Sextant reads code. It does not run it. Each answer below is what the engine says today, with
the test that proves it. A row marked † cites a test whose name and docstring were read, not
its full body. Surveyed on `main` at 75d0018d (2026-11-23).

Short names: `values.py` = `src/sextant/application/resolve/values.py`;
`TV` = `tests/application/test_values.py`; `TM` = `tests/application/test_mounts.py`;
`FR` = `tests/application/test_fastapi_routes.py`; `FP` = `tests/application/test_fastapi_prefixes.py`.

## The answer vocabulary

A value answers as `literal`, `expression` (a template with holes), `absent` (the code states
there is no value), or `unresolved` with exactly one of six reasons (`values.py:172-184`):

| Reason | Meaning |
|---|---|
| `external` | the producer is in code that was not scanned |
| `not_readable` | the producer was scanned and nothing names its value |
| `non_enumerable` | the members of a set cannot be listed (also every cap) |
| `escapes` | the value was handed to code that can change it, and that code was not read |
| `no_writer` | no reported write of the field was found |
| `cycle` | the walk returned to a position on its own path |

Two marks on an answer: `inexact` (a URL publishes at `partial`; a channel is refused) and
`narrowed` (one of several known values).

## The ten rules

1. **The unit is the path, not the position.** A helper called twice gives one binding per
   caller, and all slots of one binding agree on the caller. Never the cross product.
   One bound: a path that enters one helper on two calls (`f(1)(f(2)(v))`) holds the first
   call alone, so a value read through that helper on that path is `not_readable`, for every
   reader (the walk's guard, `resolve_positions_on_paths`; ruled 2026-11-25; the exact
   answer is OI-558).
   `values.py:16-28`; `TV:1953`; mounts `TM:223`; Python `FP:313`.
2. **Follow the value through all code we have**: parameters to callers, returns to callees,
   fields to their writes, a hand-off into module code. Unknown starts only where code is
   absent (`external`).
3. **Enumerable is exact.** Members that are written constants give one path each. A set that
   cannot be listed gives ONE `unresolved`, stated, never dropped and never guessed.
4. **No model of a library method's semantics.** Nothing knows what `substring`, `trim` or
   `format` does. `x` merged with `f(x)` answers the root `x`, `inexact` (`values.py:4137-4150`;
   `TV:3346`). The declared exceptions are data: `identified_by` entries in
   `catalogs/value-models/` (which argument of a producing call carries the value).
5. **A call on a branch is not a call on every path.** One branch call gives two exact rows;
   two or more make every row `partial` (`values.py:3505-3535`; `TV:6364`, `TV:6382`).
6. **A field is read per object and per write** (`TV:4428`, `TV:4441`).
7. **A value handed to code we do not have `escapes`.** An immutable value (a string) is never
   a hand-off (`TV:5562`, `TV:5599`). In Python too (ruled 2026-11-26): a parameter written
   `str`, `bytes`, `int`, `float` or `bool`
   (`tests/application/test_environment_reads.py::test_a_text_parameter_joined_into_another_text_is_still_read`).
   A parameter with no written type is OI-497.
8. **What a deployment can change is "not evaluated"**: the row exists and its condition is
   stated (`tests/application/test_bean_conditions.py:2826`†; Python
   `tests/application/test_fastapi_conditions.py:59`). A test on a value the code fixes is
   not something a deployment can change: it is decided (ruled 2026-11-25, row in "Branches").
9. **Framework behaviour is mirrored, measured by a probe** (a refused mount gives no row).
10. **Caps answer `non_enumerable`**: 256 paths in one window, 25,000 computes per root, depth
    80 (`values.py:349-371`; `TV:6558`; `tests/application/test_walk_cost.py:170`, `:237`).

## Scenarios

### Constants and text

| Scenario | Answer | Evidence |
|---|---|---|
| Literal at the call site | `literal` | `TV:3042` |
| Class reference, enum constant | `literal`, kind `symbol`, never text | `TV:3042`, `TV:2846` |
| Field written from a constant | the constant | `tests/e2e/test_kafka_delivered.py:95` (Java); `FR:291` (Python) |
| Static field | one value for every reader | `TV:3825` |
| Concat, every part a literal | ONE joined `literal` | `TV:2981` |
| Concat, one part unknown | `expression` with the hole kept | `TV:3009`; Python prefix hole `<prefix>/x` at `partial`, `FP:410` |
| Concat hole with several callers | one answer per caller | `TV:4702`, `TV:4725`; `FP:313` |
| Concat over a name with several writes (`prefix = ''`, `if T: prefix = p`, `path(f'{prefix}x/', v)`; Java `hostname + "pets/visits"` with a setter) | one row per value the joined text has, as a parameter's callers give (rule 3; ruled 2026-11-28, OI-499; before, the whole literal was taken alone and the other value was dropped). Each inbound row is served where the write it was read through runs (`Path.written_under`, the record of a verb list). A leading piece of a SERVED path that was not read is the prefix hole `<prefix>`, never `<host>`: `/<prefix>x/` at `partial`. A value that is one branch of several (`narrowed`) is read as before | `tests/application/test_django_includes.py::test_a_route_text_joined_from_a_name_with_two_writes_is_one_row_for_each`; pins `py-healthchecks`, `petclinic-api-gateway` |
| `${KEY}` placeholder, environment read | `expression` `${KEY}`; a key that is not a literal is `non_enumerable`. The calls are catalog data (`environment_reads`): `os.getenv`, `os.environ[...]`, `os.environ.get`, `os.environ.setdefault` (a read with a default), and `environs` (`env("KEY", default)`, `env.str`, `.bool`, `.int`, `.float`, `.list`, `.json` on `Env` and `FileAwareEnv`, ruled 2026-11-26; `FileAwareEnv`'s second source, the file `KEY_FILE` names, is not stated, OI-578; a read inside `env.prefixed(p)` is OI-582) | `TV:4714`†; `tests/application/test_environment_reads.py:44`; `tests/application/test_django_settings.py::test_a_read_through_environs_is_the_key_expression` (Python only) |
| A read of a setting on the framework's settings object (`settings.API_HOST` on `django.conf.settings`; the role of `@Value("${k}")` and of a pydantic settings field) | `expression` `${API_HOST}`: the configuration key of that name (value-model `key_reads`, ruled 2026-11-25). No settings module's literal is the answer: the deployment selects the module. Each module's value is a `resolved_config` row of its environment. A route path built from a key and a text (`path(settings.API_PREFIX + 'u/', v)`, an environment read too) is `unresolved` today, the text lost (OI-571) | `tests/application/test_django_settings.py::test_a_read_of_a_django_setting_is_its_key` (Python only) |
| `"/<org>{}".format(x)` on a literal | a template, read as a concat: `expression` with `x` as its part (ruled 2026-11-23). By name too (`"{a}".format(a=x)`). A conversion or format spec the reader does not model (`{0!r}`, `{:>8}`) leaves the value unread, as before. So does a text that holds `{}` (`'{{}}/{}'.format(x)`, an f-string too): the template's holes are `{}` (OI-519) | `tests/ingress/extract/python/test_calls.py::test_format_on_a_literal_is_its_template`, `::test_format_the_reader_does_not_model_is_unread`, `::test_a_template_whose_text_holds_braces_that_are_no_hole` (Python only) |
| Any other transforming call used as the value (`old_url.lstrip("/")`) | rule 4: no model of the library method; `x` merged with `f(x)` answers the root `x`, `inexact` | `tests/application/test_values.py::test_a_merge_of_a_parameter_and_a_call_on_it_resolves_to_every_caller_inexactly` |

### Helpers

| Scenario | Answer | Evidence |
|---|---|---|
| Value passed as a parameter, one caller | the caller's value | `TV:1970`; `FR:510` |
| Several callers | one binding per caller (rule 1) | `TV:1953`; `FP:313` |
| Deep chain of helpers | followed as deep as the code goes (caps: rule 10) | `TV:3053` |
| No caller in the module | `external` | `TV:2511` |
| Recursion | `cycle` | `TV:2965` |
| Parameter left to its default | Python: the default value (`tests/application/test_values_defaults.py:43`). Kotlin bridge: a reason, never the pushed mask (`TV:3110`) | both |
| Helper returns the value | the value | `TV:2040` |
| Several returns | one path per return. A return under a test decided false on the path is not taken (Python, `method_return.guards`, ruled 2026-11-25; row "A test on a value the code fixes" in "Branches") | `TV:1981`; `tests/application/test_django_verbs.py::test_a_return_under_a_test_not_decided_stays_one_path_per_return` |
| Helper changes the value, then returns it | `escapes` for a plain value | `TV:2025` |
| Factory sets a part on one branch, then returns | two exact rows | `TV:6464` |
| Helper builds, mounts and returns a router; called twice | each route under its own caller's prefix | `TM:223`; `FP:313`, `:429` |
| A mount call inside a helper | each caller's route takes that caller's mount path | `TM:439` |
| A helper's router mounted by one caller only | both ways are served (rule 3) | `TM:389` |
| A registration in a helper that takes the path and the handler as parameters (`def add(view, url): api.add_resource(view, url)`, two callers) | one row for each caller, the path and the handler read on that caller's call (M-1, as a prefix is; `fluent.py::_callers_of_url`). Before 2026-11-29 each caller's path was paired with every caller's handler: a class view gave a `resolved` row with another caller's class | `tests/application/test_flask_restful.py::test_a_helper_that_registers_reads_the_url_and_the_class_on_the_same_call`; `tests/application/test_flask_routes.py::test_a_helper_that_registers_reads_the_url_and_the_function_on_the_same_call` |

### Branches

| Scenario | Answer | Evidence |
|---|---|---|
| Two literals on two branches | both, each `narrowed` | `TV:3361` |
| A literal and a non-literal | ONE `non_enumerable` | `TV:3444` |
| `x` or `f(x)` | the root `x`, `inexact` | `TV:3346` |
| A registration under a test a deployment decides | row exists, condition "not evaluated"; each call of a helper takes its own test. A write to a name under a test carries the same record as a call (`field_write.guards`, ruled 2026-11-25): a value read through that write is read on a path that names it (`Path.written_under`). A verb read through such a write (`if T: VERBS += MORE`, `methods=VERBS`) gives its row that condition, never a `resolved` row with none. A value read through a `return` under a test not decided (`if w: return ['get', 'post']`) is named on the path the same way and gives its row the condition (`::test_a_value_read_through_a_return_under_a_test_carries_the_test`); a value in both arms carries both tests (OI-564) | `tests/application/test_fastapi_conditions.py:59`, `:260`, `::test_a_verb_added_to_a_held_list_under_a_test_carries_the_test`; `tests/ingress/extract/python/test_guards.py::test_a_field_write_carries_the_tests_it_runs_under` (Python only; the JVM writes no test record, OI-552) |
| A name written with no test, then again under a test in the same method (`prefix = ''`, `if T: prefix = p`) | the value of the plain write is read where the test goes the other way: its path names "`T` is false" as a write under a test is named (`Path.written_under`), so a row read through it has that condition, "not evaluated" (ruled 2026-11-27; healthchecks, 177 routes). The facts give a method's writes no order: the plain write is taken to come first. A write under a test that reads the name itself (`x += [...]`) replaces nothing; a test decided false replaces nothing; a write under two tests gives no condition; where both arms of one test write the name again, the plain write is read on no path. Whether a configuration key is written is not changed (`Path.writes_under`) | `tests/application/test_django_includes.py::test_a_plain_write_a_write_under_a_test_replaces_takes_the_opposite_test`; `tests/application/test_django_settings.py::test_a_setting_written_only_under_a_test_states_the_test` (Python only) |
| A test on a value the code fixes (`def create_app(database)`: `if database: ...`, callers pass `True` and `False`; `DEV = False`, `if DEV: urlpatterns += ...`) | decided (ruled 2026-11-25, R2), per path: where the test is one name (`if x:`), `not x`, `x is None` or `x is not None` (`guards[].value`, `when`), and the walk gives the name exactly ONE written literal on the path (each caller is its own path, rule 1). The truth is the language's: `None`, `False`, `0`, `""`, an empty written list are false; a function or a class is true. Decided true: no condition from that test on that path. Decided false: the call, the write or the `return` gives nothing on that path. NOT decided, "not evaluated" as before: a name an environment read, a configuration key, a settings field or `${...}` gives; a name with several values on one path (two writes, a branch, a loop variable; an addition to a held list is a write, `api = []`, `api.append(v)`, `if api:`, and the count is of every write of the name, whatever element of it the row reads); a member of a list; an object built from a class; a value read through a write under a test; every other form (`==`, `in`, `isinstance`, `and`, `or`). A parameter is read as the method was entered with it; an empty list in a parameter decides nothing. A module name written `None` is not decided (its write reads `not_readable`). The test of a WRITE is decided within cost bounds (OI-563): for a name read on the shared upward path, where a caller or a write gives the tested value a literal one step away. A value that comes from a write a star import of its module can replace (`DOCS = False`, `from .local_config import *`; a star source not read; a star in a `try`) decides nothing, however far it travels to the test: through a parameter (`create_app(config.DOCS)`), a local name, a second module name, a return (ruled 2026-11-25, R10; the scan fact `field_write.replaceable`, read by the decide step alone, so a plain read of the value is not changed, OI-565). A name star imports alone give is decided on the last star that gives it, unless a star of the module is not read or the source's own value can be replaced. The arm a constant test or `TYPE_CHECKING` never runs is decided false by the same rule (OI-562) | `tests/application/test_fastapi_conditions.py::test_a_test_on_a_value_each_caller_fixes_is_decided_per_caller`, `::test_a_registration_under_a_test_decided_false_on_every_path_gives_no_row`, `::test_a_test_on_a_value_not_fixed_stays_not_evaluated`, `::test_a_star_import_that_binds_the_tested_name_decides_nothing`, `::test_a_star_import_of_a_module_not_read_decides_nothing`, `::test_a_star_import_that_does_not_bind_the_tested_name_leaves_it_decided`, `::test_a_value_a_star_import_can_replace_decides_nothing_at_any_depth`, `::test_a_value_no_star_import_can_replace_is_decided_at_any_depth`, `::test_a_name_star_imports_alone_give_is_decided_on_the_last_that_gives_it`, `::test_a_plain_read_of_a_value_a_star_import_can_replace_is_not_changed`; `tests/ingress/extract/python/test_calls.py::test_a_write_of_a_name_a_star_import_can_replace_says_so`; `tests/application/test_django_includes.py::test_a_list_added_under_a_test_the_code_fixes_is_decided`, `::test_a_test_on_a_list_written_more_than_once_is_not_decided`, `::test_a_test_on_an_empty_list_never_written_again_is_decided`; `tests/ingress/extract/python/test_guards.py::test_a_test_of_one_value_states_the_value_and_when_it_is_true` (Python only; Java is OI-553) |
| A test on a setting (`if settings.DEBUG: urlpatterns += ...` on `django.conf.settings`; the role of `@ConditionalOnProperty`) | the row exists, its condition is kind `property` on the key `DEBUG`, and each environment's value (each settings module's) is the evidence. Decided PER ENVIRONMENT (ruled 2026-11-25, R3, the approved note), the way a `@Profile` condition is decided in its own environment: where the test has one of the forms of a decided test (`x`, `not x`, `x is None`, `x is not None`), the environment's settings module gives the key exactly one written literal, and no door is in its chain. True in one environment and false in another is the normal case. A door: an environment read; a write a star import can replace (`field_write.replaceable`, R10) anywhere in the chain of settings modules the key is read through; a module that runs a text as its own code (`exec(code)`, the same mark on every name it writes); a value that is not one literal (a list, two writes). Then "not evaluated" as before (rule 8; ruling 2026-10-23), and the evidence of a key the module writes with no one value is the detail of its `resolved_config` row ("sets no readable value: `APPS` has 2 values in this module (a list, or a write under a test): not one value"), never "a placeholder this module does not fill". A key the settings module writes after its last star import (`from .base import *`, then `DEBUG = False`) is decided on that write: what runs last binds the name (ruled 2026-11-26). A key written before a star import that binds it too is not decided, and the star's value is not read as the key's (OI-565). No row is removed and none is copied per environment | `tests/application/test_django_settings.py::test_a_test_on_a_setting_is_decided_per_environment`, `::test_a_test_on_a_setting_is_decided_in_the_forms_of_a_decided_test`, `::test_a_test_on_a_setting_with_a_door_in_its_chain_is_not_evaluated`, `::test_a_setting_a_star_import_alone_gives_is_decided_on_its_source`, `::test_a_setting_written_after_the_star_import_is_decided_on_its_own_write`, `::test_a_setting_written_with_no_one_value_says_why_in_the_evidence`; `tests/egress/test_render_conditions.py::test_a_test_decided_in_an_environment_states_where_the_row_exists` (Python only) |
| The routes of a root (`ROOT_URLCONF = 'app.urls'`) | each row reached through the root has the condition "`ROOT_URLCONF` is `app.urls`", kind `property`, with what each environment sets as evidence (ruled 2026-11-25, R3). It is decided per environment (ruled 2026-11-26) by the rule of a test on a setting (the row above): true where that settings module writes this root as its one text, false where it writes another, "not evaluated" where a door is in the chain (a star import of a file not read after the write, `exec`, two writes). Measured: bookwyrm `bookwyrm.settings` 827 true and 1 false, `celerywyrm.settings` the reverse; healthchecks (`from .local_settings import *`) and weblate `settings_docker` (`exec`) not decided. Two settings modules naming one root give one condition | `tests/application/test_django_settings.py::test_the_routes_of_a_root_exist_where_the_root_setting_names_it`, `::test_a_root_a_star_import_can_replace_is_not_decided`, `::test_two_settings_modules_naming_one_root_give_one_condition` |

### Lists and arrays

| Scenario | Answer | Evidence |
|---|---|---|
| Every element a written constant | one path per element | `TV:1990` |
| Empty list, explicit null | `absent` | `TV:2946` |
| A list inside a list (`[('en', 'English'), ('de', 'German')]`) | one path per member of each inner list: the inner list is its own aggregate, so its members' steps are not the outer list's (before 2026-11-26 a member at another index than its list's was dropped) | `tests/application/test_django_settings.py::test_a_list_setting_is_one_key_for_each_member` |
| A setting written as a list (a Django settings module; the role of a YAML list under a key, `yaml_config.py::_flatten`) | one `resolved_config` key per member, `K[0]`, `K[1]`, a member that is a list `K[0][1]` (ruled 2026-11-25, Q4 part 2; `Path.members`). An addition the scanner folds into the list (`K += [...]`) gives keys too. Where a member is not read, the read members are keys and `K` has ONE row with that member's reason (the row "One member has no name" below). A list a write under a test changes keeps one row for `K` with its reason, and no member key. So does a list whose every write adds to the name itself (`K = K + [...]` on a list a star import gives): the added members are at no known place. Another settings module that holds the name gets no "not set" row for a member it does not have. The evidence of a test on `K` says "`K` is a list, one key for each member" | `tests/application/test_django_settings.py::test_a_list_setting_is_one_key_for_each_member`, `::test_a_setting_written_with_no_one_value_says_why_in_the_evidence` (Python only) |
| One member has no name | the readable members plus ONE trailing `not_readable` | `TV:2000` |
| The array was not read at all | ONE `non_enumerable` | `TV:2049` |
| Varargs, `List.of("a","b")` | one array argument; one row per element | `TV:2767`, `TV:2746` |
| A star parameter (`def cors(*methods)`, called `cors("GET", "POST")`; the role of a JVM varargs array, "Varargs" above) | the tuple of the positional arguments no parameter takes, in written order, one path for each, as a written tuple is read (ruled 2026-12-01, decision 3 of the method test); no argument left over is the empty tuple, `absent`. A keyword is not one of them. Where the call writes a `*` argument, the parameter is `not_readable`, as before. A `**kwargs` parameter stays not supported (ruled 2026-11-23) | `tests/application/test_values_defaults.py::test_a_star_parameter_is_the_positional_arguments_no_parameter_takes`, `::test_a_star_parameter_a_star_argument_may_fill_is_not_read` (Python only) |
| Unpacked argument (`*rest`, `**options`) | the parameter it may fill is `not_readable`, not the default | `tests/application/test_values_defaults.py:93` (Python only) |
| **A list held in a module name, used later** (`VERBS = ['get']`, `methods=VERBS`) | Ruled 2026-11-23, built (plan 2026-11-23-python-django-redesign Tasks 2–6): the list answers with its members, one path each, as an array written in place does. A name written as another list (`Y = X`) is followed. The members of one written list do not count against `PATH_CAP`, by its own name or another; the alternative writes of a name read through another name do (OI-517). A list whose exact values are not known keeps a reason (rows below) | `tests/application/test_values.py::test_a_list_held_in_a_field_answers_with_its_members`, `::test_a_name_for_another_list_is_followed`, `::test_the_members_of_one_held_list_do_not_count_against_the_path_cap`, `::test_a_second_name_for_a_long_list_reads_every_member`, `::test_the_alternatives_a_second_name_reads_count_against_the_path_cap`; `tests/application/test_fastapi_routes.py::test_a_verb_list_held_in_a_module_name_is_read` (Python only) |
| A copy of a list (`B = list(A)`, `[*A]`) | the scanner writes `[*A]` with the members `A` holds at that line: a member added to `A` later is not in the copy. A name written under a test or in a loop has no one value from there on, so a later copy stays a read of the name (every write of it). An unpacked `*x` whose value is reached through no list or tuple element (`list(S)`, `S = 'get'`) is `not_readable`: its members are characters no fact names |  `tests/ingress/extract/python/test_calls.py::test_list_of_a_value_is_the_list_of_its_members`, `::test_a_copy_of_a_module_list_holds_the_elements_at_its_line`, `::test_a_name_written_under_a_test_or_in_a_loop_keeps_its_read`; `tests/application/test_fastapi_routes.py::test_a_verb_list_held_in_a_module_name_is_read` |
| An addition to a held list (`x.append(v)`, `x.extend(vs)`, `x += other.attr`, `x = f() + b`) | written as the list `[*x, v]`, `[*x, *vs]`: known, not a reason. Only on a name this file writes as a list; `count += 1` stays a number | `tests/ingress/extract/python/test_calls.py::test_append_and_extend_on_a_module_list_are_writes`, `::test_a_sum_onto_a_list_name_is_a_list` |
| Any other call on a held list (`remove`, `pop`, `clear`, `insert`, `sort`, `reverse`), an element store `x[i] = v` or delete `del x[i]` | `escapes` for the list: it is not exactly known. The scanner writes an element store and delete as the calls the language makes, `__setitem__` and `__delitem__`, an element inside a tuple target too (`x[0], b = v`, `del (x[0], b)`). Limit: a store two levels down (`x[0][1] = v`) shows no call on `x` (OI-515). A read the language makes (`__iter__`, `__getitem__`, `in`, `len`) keeps the members | `tests/application/test_values.py::test_a_call_on_a_held_list_that_is_not_a_write_makes_it_not_known`, `::test_a_read_the_language_makes_on_a_held_list_keeps_its_members`; `tests/ingress/extract/python/test_calls.py::test_an_element_store_and_delete_are_the_calls_the_language_makes`, `::test_an_element_inside_a_tuple_target_is_stored_or_deleted` |
| A held list passed whole as an argument (`keep(VERBS)`) | still read (ruled 2026-11-23): the walk tracks no hand-over of a field, in Python as in Java. Where the body it is handed to is read and makes a call on the parameter it fills that is not a read (`def keep(v): v.append(x)`), there or in a body it hands that parameter on to, the list is `escapes`, as a call made on it by name (OI-510) | `tests/application/test_values.py::test_a_held_list_handed_to_a_call_is_still_read`; `tests/application/test_fastapi_routes.py::test_a_verb_list_held_in_a_module_name_is_read` |
| A held list changed through a second name (`VERBS = BASE`, `VERBS.remove(v)`) | not known by either name (`escapes`): it is one list (OI-516) | `tests/application/test_values.py::test_a_list_changed_through_a_second_name_is_not_known_by_that_name`, `::test_a_list_changed_through_a_second_name_is_not_known_by_its_first`; `tests/application/test_fastapi_routes.py::test_a_verb_list_held_in_a_module_name_is_read` |

### Loops

| Scenario | Answer | Evidence |
|---|---|---|
| A value built in a loop | `not_readable`; the facts carry no "this was a loop" claim | rule at `values.py:4337-4341`; **no test** |
| A setter after the use, in the same loop | two rows: unset `resolved`, set `partial` | `TV:6581` |
| A comprehension | recorded as a loop (flow only) | `tests/ingress/extract/python/test_flow.py:303` |

### Fields, builders, callables, inheritance

| Scenario | Answer | Evidence |
|---|---|---|
| Field assigned from a constructor parameter, class built twice | one row per construction | `tests/e2e/test_kafka_delivered.py:61` |
| A field read on the method's own object (`self.token_url`, `this.url`) where subclasses build it with other values or override the method | rule 6: only the writes made on an object that runs the reading method: its class and each subclass that does not override it (every subclass where some `super().m()` calls a method of that name). A parameter write is followed up the `special` calls on the same object (`super().__init__(...)`, a JVM `super(...)`) to the construction, whose class must be one of them; any other call is not told apart and stays: a JVM receiver with no value id is not proven to be `this` (two producers, `r = c != null ? c : new Row()`), nor is a Python `self.set(...)`. Where every construction the walk reads builds another class's object (a class held in a registry and called, redash's runners), the value is `external` (OI-222's answer); where every write is on another class's objects, `no_writer`; never no answer, which drops the call (`::test_a_field_of_an_object_no_read_call_builds_is_from_outside_and_keeps_the_row`, `::test_a_field_only_another_class_writes_has_no_writer_on_this_object`). Before 2026-12-03 every subclass's value was read in every override (Home Assistant `lyric`, `toon`: 8 wrong `resolved` rows each) | `tests/application/test_python_outbound.py::test_a_field_read_on_self_takes_only_the_writes_made_on_that_object` |
| A class attribute read on the method's own object (`class Base: url = '...'`, `self.url` in `go`; `class B(Base): url = '...'`) | Python's rule (ruled 2026-12-03): each object reads the first class in its own class's lookup order whose body writes the name, so a method gives one row per class that runs it, each that class's value, never another class's. A constructor that runs on the object and writes `self.url` under no test (itself or through `super().__init__` under no test) shadows every class attribute. Before, every method took every class's value. Python only (a JVM static field is one value for every reader). Two class attributes read in one row are each read this way, not yet held to one class (the cross product of two classes' values can pair) | `tests/application/test_python_outbound.py::test_a_class_attribute_read_on_self_is_the_one_its_objects_class_looks_up` |
| The owner of a call on a field assigned from a typed parameter (`self.publisher = publisher`, `publisher: PublisherClient`), from `a or b`, or on what a method with a written return gives (`-> PublisherClient`, also under a decorator written `(f: F) -> F`, also a lazy getter on an object from outside) | the written type is the type (ruled 2026-12-02; the role of a Java field's declared type): it replaces each open path, caller or no caller; `a or b` holds each side's type, a `None` side left out. Only the type reader (receiver binding) reads it; a value is read as before. `M04-resolver.md`, the R40 paragraph | `tests/application/test_python_pubsub.py::test_a_field_written_from_a_typed_parameter_holds_the_written_type`, `::test_a_field_written_from_a_typed_parameter_or_a_construction_holds_both`, `::test_a_project_getter_on_a_typed_field_gives_its_written_return`, `::test_a_getter_on_a_parameter_typed_under_type_checking_gives_its_written_return`, `::test_a_getter_wrapped_by_a_decorator_that_keeps_its_type_gives_its_written_return` (Python only) |
| Constructor that nothing calls | `external` | `TV:2218` |
| Field read on an object from outside | `external`; never another object's value | `TV:3792` |
| Builder handed to a helper in the module | the helper's calls join the chain | `TV:5522` |
| Builder handed to code we do not have | `escapes` | `TV:5562` |
| Chain started in a helper, sent by the caller | one row, the caller's | `tests/application/test_call_engines.py:7102` |
| Lambda body reads a captured value | the captured value | `TV:2247` |
| A Python nested function or `lambda` reads a name of its enclosing function | the captured value, as for a Java lambda. The scanner writes the capture (a `dynamic` site `types/FunctionType#<init>`, `captures: N`); in a Python body the captured values sit after the written parameters (ruled 2026-11-23). A function handed to a call and one only returned (`return w`) are captured alike, where they are made. A name written again after the `def`, or written by a loop the `def` is in (each pass writes it again, OI-535), is captured `unresolved`. A name a function nested deeper holds itself (its parameter, a function it defines) is no capture of the functions around it (OI-536) | `tests/ingress/extract/python/test_calls.py::test_a_nested_function_captures_the_outer_names_it_reads_after_its_parameters`, `::test_a_name_written_again_after_the_def_is_captured_unread`, `::test_a_name_a_loop_writes_is_captured_unread_by_a_def_in_the_loop`, `::test_a_name_a_deeper_function_holds_itself_is_no_capture_of_the_middle`; `tests/application/test_values.py::test_a_python_body_reads_its_captured_value_where_the_function_was_made`; `tests/application/test_receiver_binding.py::test_the_wrappers_call_of_its_argument_reaches_the_decorated_function` |
| A wrapper that hands the request on (`@wraps(f) def inner(request, *a, **k): return f(request, *a, **k)`) | stands for the function it wraps: the handler is `f`, never `inner`. Where the captured function is not read, the answer is a reason, never the wrapper. The call's result must go into what the body returns, as it is or inside it (`return JsonResponse(f(request))` is `f`). What is called may be what a call on the captured function gives (`return log(f)(request)`): what runs is read through that call, and a reason where the call is not read. A call whose result is only tested (`if test(request):`) or not used (`logger(request)`) is no hand-over, and a body with no hand-over is itself what runs. One wrapper entered again on one path by another call of it (`@guard('a') @guard('b')`, `log(log(view))`) is read once per call: only the same position under the same innermost call is `cycle` (OI-537). Each module wrapper the request runs through is a `roots` row at the route's address, `inbound_endpoint`, as a recipe the framework runs first is, so its own calls are on the route's trace (OI-534) | `tests/application/test_receiver_binding.py::test_a_decorator_whose_wrapper_calls_what_it_captured_runs_the_wrapped_function`; `tests/application/test_values.py::test_a_wrapper_that_hands_its_unpacked_arguments_on_stands_for_the_wrapped`, `::test_a_wrapper_whose_captured_function_is_not_read_never_names_the_wrapper`, `::test_a_wrapper_that_wraps_what_its_captured_function_gives_stands_for_it`, `::test_a_wrapper_whose_return_takes_two_captured_functions_results_stands_for_both`, `::test_a_captured_function_whose_result_is_not_used_is_no_hand_over`, `::test_a_wrapper_that_calls_what_a_call_on_its_captured_function_gives_stands_for_it`, `::test_a_wrapper_that_calls_what_an_unread_call_on_its_captured_function_gives_is_a_reason`, `::test_one_wrapper_entered_twice_on_one_path_stands_for_the_view`, `::test_one_decorator_factory_applied_twice_stands_for_the_view`, `::test_a_recursive_wrapper_is_a_cycle`; `tests/application/test_django_verbs.py::test_one_decorator_factory_applied_twice_to_one_view_names_the_view`, `::test_a_module_wrapper_the_view_runs_through_is_a_root_at_the_address` |
| A project wrapper that hands the request on for some methods only (`def wrapper(request, ...): if request.method != "POST": return ...; return func(request, ...)`, zulip `require_post`; the role of the library's `require_POST`, written by hand) | read from the wrapper's own test (approved 2026-12-01, decision 2 of the method test, option A): every call in the wrapper that hands its request on runs under a test of the request's method against written texts (`guards[].compares`, `member`; the read's `compared_with`). One row for each method the test lets through, the handler the view, `resolved`; and one any-method row whose handler is the wrapper, `partial`: the wrapper answers the other methods itself, and what it answers is not read (a 405, or `OPTIONS` with 204). The test may compare with a value the walk reads as written texts on the path to the view (`request.method in methods`, `methods` the star parameter of `cors("GET", "POST")`; `compared_to`, decision 3, 2026-12-01): each view gets its own decorator call's methods. A test that only removes a method (`== "OPTIONS"`), a test of two parts, a compared value not read as texts, two such wrappers on one path, another wrapper on the path that may refuse a method in a way not read (it reads the method outside a test on its hand-over, or shows no hand-over), or handler paths that differ: one any-method row, `partial`, as before. A wrapper that hands the request on under no test of the method refuses none (healthchecks `authorize`) and stops nothing. A library decorator the catalog's `annotations` name on the path (`require_POST`) decides alone, and this rule is not applied. Not read (OI-588): a test whose refusing arm raises, `elif` arms that hand on under different methods, a wrapper put on a class view with `method_decorator` | `tests/application/test_django_verbs.py::test_a_wrapper_that_hands_the_request_on_for_some_methods_gives_a_row_for_each`, `::test_a_wrapper_that_hands_on_in_the_arm_of_its_test_gives_a_row_for_each_method`, `::test_a_wrapper_whose_test_names_no_method_it_lets_through_is_one_partial_row`, `::test_a_wrapper_that_compares_the_method_with_its_decorators_arguments`, `::test_a_wrapper_under_one_that_refuses_no_method_still_narrows`, `::test_a_wrapper_that_compares_with_a_value_not_read_is_one_partial_row`; `tests/ingress/extract/python/test_guards.py::test_a_test_that_compares_a_read_with_texts_names_the_read` (Python only) |
| A method decorator applied inside a project decorator or held in a name (`return csrf_exempt(require_POST(f))`, `get_or_post = require_http_methods([...])`) | read on the path the value walk takes to the view: each stated call the walk passes is on the path (`Path.passed`), and the `annotations` among them narrow the row; a list argument they take (`require_http_methods(ms)` in `only(ms)`) is read on that same path, so each view gets its own call's list. A path that passed such a call under two calls of the helper holding the list holds the first alone (`Path.entered_twice`): the list is not read (the walk's guard, rule 1, the same for every reader of a value on that path), one row naming no method, `unresolved`. Paths that allow different methods make every row `partial` | `tests/application/test_django_verbs.py::test_a_project_decorator_that_applies_require_post_narrows`, `::test_a_held_require_http_methods_decorator_narrows`, `::test_require_post_on_one_branch_of_a_project_decorator_is_partial`, `::test_one_project_decorator_factory_on_two_views_narrows_each_by_its_own_list`, `::test_one_project_decorator_factory_applied_twice_reads_no_method`; `tests/application/test_values.py::test_a_value_read_through_a_helper_the_path_entered_on_two_calls_is_not_read` |
| A decorator made in one method and applied in another (`d = user_passes_test(t)` in a helper, `d(view)` in its caller) | the call that made the decorator is looked up in the value models: the result is the argument it is applied to | `tests/application/test_values.py::test_a_decorator_a_library_made_in_a_helper_and_applied_in_its_caller_is_its_argument` |
| A library class's method body (`class MyView(LoginRequiredMixin, View)`) | read where a module class extends the library class (every class in the lookup order, a nested one (`lib.Outer.Inner`) too (OI-545); ruled 2026-11-23, option B), as a module method is: `super().dispatch(...)` in a library `dispatch` is the `special` call. Rows that come from those bodies are not the module's: the borrowed-rows rule drops them, unless the module opts into that library (`extract_libraries`): then the body is in the library's own document too and its rows are published (ruled 2026-11-25, R9; `tests/application/test_python_outbound.py::test_an_opted_in_librarys_outbound_call_is_published`). A library class no module class extends stays unread: its verbs give `partial` rows, and a class of no verb method gives its unread `dispatch`'s any-method row, `partial` (OI-549) | `tests/ingress/extract/python/test_libraries.py::test_a_library_class_in_a_lookup_order_has_its_method_bodies_read`, `::test_a_nested_library_class_in_a_lookup_order_has_its_method_bodies_read`; `tests/application/test_django_class_views.py::test_a_library_dispatch_that_calls_its_parent_on_one_branch_keeps_the_verbs`, `::test_a_library_class_no_module_class_extends_keeps_its_dispatch_unread`, `::test_an_unread_library_dispatch_on_a_class_of_no_verbs_is_its_any_method_row`; `tests/application/test_python_outbound.py::test_a_session_subclass_publishes_only_the_modules_own_calls` |
| A class view below a base not read (`class V(Mixin, TemplateView)`, `Mixin` not read; `V.as_view()`) | `as_view` is read through the one stated type among the read ancestors, `inexact`. Past the type not read, the read types' own C3 order (that type taken as having no parents) gives the verb methods: one row per verb, its handler the method (`TemplateView.get`), every row `partial` since the type not read may define them. Where no read type gives a verb, one any-method row naming no handler, `partial` (OI-541) | `tests/application/test_django_class_views.py::test_a_class_whose_base_is_not_read_is_partial`, `::test_a_verb_of_a_library_base_past_a_base_not_read_is_partial`, `::test_no_member_found_past_a_base_not_read_names_no_method` (Python only) |
| A handler that is an object of a class below the catalog's `supertype` whose class defines no `__call__` (`register_view(CalendarListView(c))`, Home Assistant; `add_resource(Notes(), '/n', endpoint='n')`, Flask-RESTful; the role of a servlet object registered in code, `ServletRegistrationBean(new MyServlet(), "/x")`) | answers as its class: one row per method function (2026-12-02, no new word). Measured: Home Assistant makes an object from a class itself; Flask-RESTful calls the `classmethod` `as_view` on it; a Django view object is not callable and its `as_view` refuses an object, and aiohttp cannot make one, so no program that runs registers one there | `tests/application/test_homeassistant_views.py::test_a_view_object_is_its_class`; `tests/application/test_flask_restful.py::test_a_resource_object_is_one_row_for_each_method_function_of_its_class` |
| A path held in a field of the registered class (`class V(HomeAssistantView): url = "/api/"`; the role of `@WebServlet(urlPatterns = ...)` on a servlet) | `class_path: "{field:url}"` (2026-12-02): the value walk reads the field of the first class in the lookup order that writes it, one path per value; a list of templates gives one more path per member of a list field (`extra_urls`) | `tests/application/test_homeassistant_views.py` |
| A handler that is an object (`path('rss', Feed())`) | a call of an object runs its class's `__call__`, the first in the class's lookup order (a library base's whose body was read too): that method is the handler. Where the order meets a type not read first, no handler, `partial` (OI-539) | `tests/application/test_django_class_views.py::test_a_view_object_names_its_class_call_method`, `::test_a_view_object_of_a_library_class_names_the_librarys_call_method`, `::test_a_view_object_below_a_base_not_read_names_no_handler` (Python only) |
| Handler as a method reference with two implementations | one `narrowed` row each | `tests/application/test_pass_through.py:971`† |
| A decorator written in the module that returns its function | walked into; handler `resolved` | `FR:438` (Python only) |
| A library wrapper a value model states (`functools.wraps`) | `result_returns` / `result_calls` in `value-models/python-wrappers.yml` | model file |
| A decorator usable bare or with arguments (`def lr(function=None, x=1)`: `if function: return actual(function)`; `return actual`) | the view alone, both uses (ruled 2026-11-25, R5). Project copy: which `return` runs is decided on the path (`method_return.guards`, the row "A test on a value the code fixes"): with `@lr` the parameter holds the view, a function, true; with `@lr(x=2)` or `@lr()` it holds its default `None`, false. `actual` as a `def` or a `lambda`. Library copy (`login_required`, `staff_member_required`): the value-model entry states both forms of argument 0, `result_calls` where the call writes it and `result_returns` where it does not (D02 §1f). A test not decided keeps one path per return | `tests/application/test_django_verbs.py::test_a_decorator_usable_bare_or_with_arguments_names_the_view`, `::test_a_decorator_that_hands_back_a_bare_function_on_one_path_names_both`, `::test_a_stated_decorator_called_without_the_view_hands_the_view_on`; `tests/application/test_entry_point_roots.py::test_the_loader_reads_the_two_uses_of_one_argument`; `tests/ingress/extract/python/test_guards.py::test_a_return_carries_the_tests_it_runs_under` (Python only) |
| A library decorator no model states | row `partial`, handler NULL, question `handler_pass_through` | `FR:602` |
| Inherited mappings | each concrete class's rows, each with its own prefix | `tests/e2e/test_rest_inbound_delivered.py:2059`† |

### Mounts and prefixes

| Scenario | Answer | Evidence |
|---|---|---|
| Mount with a string prefix | the router's routes serve under it | `TM:290`; `FP:45`; `tests/application/test_flask_prefixes.py:29` |
| Nested mounts | prefixes compose, outermost first | `TM:315`; `FP:83` |
| **A mount of a router the module does not build** (a library's router) | **adds nothing: no prefix, no row, no question** | `TM:270`; `FP:266` |
| A mount where the argument is the parent and the receiver is the router (`Api(blueprint)`, `api.init_app(app)`; the role of `parent.mount(child)` written from the child) | `mount[].parent_arg` (approved 2026-11-29): the receiver, or the object a constructor call makes, serves below the prefixes of the argument's router, with its own held prefix. A call that writes no such argument mounts nothing | `tests/application/test_flask_restful.py::test_an_api_on_a_blueprint_is_under_the_prefix_the_blueprint_is_registered_at`, `::test_an_api_put_on_an_app_later_keeps_its_prefix` |
| A router whose default prefix comes from another argument (`Namespace('tags')` is at `/tags`) | `router_holds[].prefix_default` (approved 2026-11-29): texts and arguments joined, used where the `prefix_arg` is not written; an argument not read gives the hole. `strip_trailing` on the hold removes the trailing character | `tests/application/test_flask_restx.py::test_a_namespace_is_at_the_first_path_written_for_it_or_at_its_name`, `::test_a_namespace_whose_name_is_not_read_is_behind_the_hole` |
| A call that makes a router and mounts it on its receiver (`ns = api.namespace('tags')`) | `mount[].router_arg: result` (approved 2026-11-29); the call's result type is read from the library function's body where it states none (`libraries.py::_built_class`) | `tests/application/test_flask_restx.py::test_a_namespace_the_api_makes_is_on_that_api_at_its_name`; `tests/ingress/extract/python/test_libraries.py::test_a_library_function_with_no_return_type_returns_the_class_it_builds` |
| A library call that returns a new object, on a receiver whose type another file decides (`from app.ext import api`, `ns = api.namespace('tags')`; the role of a factory method's declared return type on the JVM) | value-model form `returns_new: pkg.Type` (approved 2026-11-30): the result is an object of that type, as a construction answers, so a call on it has its owner. On a subclass of the stated owner too | `tests/application/test_flask_restx.py::test_a_namespace_made_on_an_api_of_another_file_is_on_that_api`; `tests/application/test_entry_point_roots.py::test_the_loader_reads_the_type_of_the_new_object_a_call_returns` |
| A router that serves nothing until it is mounted, and no mount read reaches it (a namespace added in a loop) | `router_holds[].served_only_mounted` (approved 2026-11-29): behind the hole `<prefix>` at `partial`, `mount_prefix`, as a Django list no root reaches; never at its own prefix | `tests/application/test_flask_restx.py::test_a_namespace_or_an_api_no_read_call_puts_anywhere_is_behind_the_hole`; `tests/application/test_flask_restful.py::test_an_api_no_read_call_puts_anywhere_is_behind_the_hole` |
| A mount call on another file's variable (`from app.notes import api`, `api.init_app(app)`) | matched by the owner the receiver binding gave the call, as a chain's root is (`fluent.py::_bound_owners`); before 2026-11-29 such a mount was not seen | `tests/application/test_flask_restful.py::test_an_api_built_in_one_file_and_put_on_the_app_in_another_is_on_that_app` |
| A router object a list holds or a list's mount takes (`urlpatterns = router.urls`; `path('api/', include(router.urls))`, a Django REST Framework router) | placed by the list tree, as a registration made on nothing is: below every prefix on the way from the root; an object no list a root reaches holds is behind `<prefix>` at `partial` (2026-11-30, `MountReader._placed`). `router.urls` is the router by a value model (`returns_receiver` on the property; a property with no written return type is written as a call, on a project subclass of the library class too) | `tests/application/test_django_rest_framework.py::test_the_layouts_a_router_is_put_below_a_list_by`, `::test_a_router_no_list_holds_is_behind_the_hole` |
| A registration made on nothing whose result is an object a mount takes (`app.add_routes([web.get('/x', h)])`, aiohttp; the role of a Django `path()` in a list an `include` takes) | the call is the maker of that object (value-model `returns_new` of a `router_type`), and the route is served where the object is mounted: on the application `add_routes` is called on, below each `add_subapp` prefix of it. The list may be written in place or held in a name. A mount with a `router_arg` and no prefix serves the router at its own paths on the receiver (2026-12-02) | `tests/application/test_aiohttp_server.py::test_a_route_definition_handed_to_add_routes_is_one_row`, `::test_a_sub_application_serves_its_routes_below_its_prefix`, `::test_a_sub_application_built_in_a_helper_is_below_each_callers_prefix` |
| A property that gives the router of an object (`app.router.add_get(...)`, aiohttp) | value-model `returns_receiver` on the property: a route added on it is a route of the application, as `router.urls` is the router | `tests/application/test_aiohttp_server.py::test_a_sub_application_serves_its_routes_below_its_prefix` |
| A router that is never mounted | served at its own prefix (unless its hold says `served_only_mounted`) | `FP:249`; `TM:270` docstring |
| A router mounted twice | one row per mount | `FP:231` |
| A router handed in as a parameter and mounted here | one object; served under the mount only | `TM:485` |
| A prefix that cannot be read | the named hole `<prefix>/x` at `partial`, question `mount_prefix`; never the empty prefix | `FP:410`; Java `TM:552`† |
| A mount the framework refuses | no row, or the refusal is recorded (rule 9) | `TM:449`, `TM:528`; `FP:161` |
| A router factory in another file; a router subclass | the prefix is held | `FP:125`, `FP:335`; `TM:562`† |
| A call that returns its receiver | the same router | `TM:462` |
| A registration made on nothing (Django `path()` in a list) | joined top-down: from each root (the module a written `ROOT_URLCONF` names, catalog word `root_setting`) and through each mount (`path(p, include(x))`), the members of the lists are read by the value walk, each under its mount's prefix. A list that no root and no readable mount reaches is published behind the hole `<prefix>/x` at `partial` with `mount_prefix`, never at the root; a repository with no written root has no `resolved` row; a call into code that is not read that takes a route list (as an argument, unpacked `*x` too) and whose result is read as a route list (`i18n_patterns(*x) + urls`) is a mount whose prefix is not read: the lists it takes are behind the hole `<prefix>/x` at `partial`, with `mount_prefix` naming the call, also where a root reaches them another way (ruled 2026-11-24, OI-550). A call, mount or module already open on the read's path is not entered again (the walk's `cycle`): `urlpatterns = f(urlpatterns)` keeps the earlier write's rows, and a module that includes itself gives its own rows only (OI-530). A mount written under a test gives its routes that condition; so does a list added under a test (`if T: urlpatterns += dev.urlpatterns`, `urlpatterns = urlpatterns + other`) and a root written under a test (`if T: ROOT_URLCONF = 'b'`): the routes are at their real address, "not evaluated", read from the test record of the write (`field_write.guards`, ruled 2026-11-25, OI-508, OI-509) | `tests/application/test_django_includes.py::test_the_root_is_the_module_root_urlconf_names`, `::test_a_list_no_mount_and_no_root_reaches_is_the_hole`, `::test_a_repository_with_no_root_urlconf_has_no_resolved_row`, `::test_a_library_call_that_takes_the_list_is_a_mount_whose_prefix_is_not_read`, `::test_a_call_already_open_on_the_read_is_not_entered_again`, `::test_a_module_that_includes_itself_is_read_once`, `::test_a_mount_written_under_a_test_gives_its_routes_the_condition`, `::test_a_list_added_under_a_test_gives_its_routes_the_condition`, `::test_a_list_added_under_a_test_in_a_mounted_module_keeps_the_mount_and_the_test`, `::test_a_root_setting_written_under_a_test_gives_its_routes_the_condition` (Python only) |
| A mount of a library's URL module (`include("django_scim.urls")`) | adds nothing, as a mount of a router the module does not build | `tests/application/test_django_includes.py::test_a_mount_of_a_library_module_adds_nothing` |

### More rows of the same rules

| Scenario | Answer | Evidence |
|---|---|---|
| A field written from a constant the walk has no literal kind for | `not_readable`; the site is kept | `TV:2304` |
| Concat with no part filled | `expression`, the template verbatim | `TV:2972` |
| Compiler-inserted `String.valueOf(obj)` in a concat | passed through only for an identity that yields an authority (`value-models/jdk.yml`, `preserves: authority`) | `TV:2555` |
| One position reached two ways | two bindings, two paths | `TV:3062` |
| Return through an interface with two implementations | listed as a branch, neither picked | `tests/application/test_return_flow.py:145` |
| Return through a call whose dispatch nothing names | `not_readable` (not `external`) | `TV:2057` |
| One branch read twice (`p + "/x/" + p`) | `(/a,/a)` and `(/b,/b)`, never crosswise | `TV:3395` |
| A value below the top level of an argument handed out | `escapes` | `TV:5780` |
| An object built again each time round a loop | unset row exact; set row `partial` | `TV:6625` |
| For-each over a Kotlin channel | a receive (dispatch, not a value) | `tests/application/test_dispatch_kotlin_channels.py:94`† |
| No reported write of a field | `no_writer` | `TV:2206` |
| A setter on an object of unknown origin | the value is kept, `inexact`, beside the exact one | `TV:4506` |
| A field written from a call's result | the walk crosses to the call; a library factory is `external` | `TV:2325` |
| An undeclared call ON the value before its use | `escapes` | `TV:2072` |
| Declared configuring calls, calls that return their receiver | they join the value's chain in order | `TV:2162` |
| A hand-off with two callees | two paths, one chain each | `TV:5611` |
| A symbol answer past a hand-off (identity is not content) | survives `escapes` / `cycle` | `TV:2090`† |
| A send helper that sets the address itself | row `partial` | `tests/application/test_call_engines.py:9259` |
| A value stored in a field inside the body, or captured by a lambda that acts | `escapes` | `TV:5592` |
| A producer the identity table names (`URI.create(..)`) | the producer's own argument is the value | `TV:2598`, `TV:2618` |
| A handler object whose class is not scanned | `external`; scanned with no handler: `not_readable` | `tests/application/test_pass_through.py:564`† |
| A lambda as the VALUE of an argument | `not_readable` | `TV:2937` |
| A bound method reference | the target's parameter is `external`, never the captured receiver | `TV:2295` |
| A wrapper (Java) that calls what it wraps through an interface a lambda implements | `escapes`; through an interface no lambda implements: walked into | `TV:5801` |
| `next()` on a received context (Vert.x) | passes the request on | `tests/application/test_pass_through.py:662`† |
| A handler declared as a module type | runs every override below it | `tests/application/test_pass_through.py:472`† |
| A router built in a base class, routes added in an override, mounted by a third method | served under the mount | `TM:177` |
| A parameter the container fills (DI recipe) | the recipe's return; a recipe in unscanned code is `external` | `tests/application/test_fastapi_depends.py:90` |

### Dispatch (existing, not a value walk)

| Scenario | Answer | Evidence |
|---|---|---|
| Dispatcher keyed by message class (Akka) | a send reaches the first matching registration | `tests/application/test_dispatch_registrations.py:187`† |
| Dispatcher keyed by object (a queue) | linked when it is one object | `tests/application/test_dispatch_objects.py:92`† |

## Which handler answers

When a framework hands a request to a handler and that handler gives the request it received
to another handler, the row belongs to the handler that answers
(`src/sextant/application/resolve/shapes/pass_through.py`). There are three outcomes, each
about one handler:

- it **passes on**: the request it received is handed to the next handler, in its own body,
  in a module method it calls, or in a lambda that captured it;
- it **answers**: its body is read and nothing above is reached;
- it is **not readable here**: the request is handed to code that is not read, or stored
  where the walk cannot follow it. The row is `partial`.

Tests, in `tests/application/test_pass_through.py`:
`test_a_next_on_the_received_context_passes_on`,
`test_a_context_handed_to_another_handler_passes_on_with_it`,
`test_a_context_handed_to_a_body_outside_the_module_is_unreadable`. Vert.x states the call
with the catalog word `passes_on`. A Django view that calls another view with its `request`
has the same role (ruled 2026-11-23).

**"Any method"** (ruled 2026-11-23, built in plan 2026-11-23-python-django-redesign Task 7a).
A row that serves every method (`verbless_serves: any`) says the endpoint answers every
method. It is `resolved` only when nothing in the code doubts it. It is `partial`, method not
read, when the handler or a wrapper the path ran through reads the request's method (a
`request_reads` entry of kind `method`, only `django.yml` declares one), in its own body or in
module code it hands the request to; when it hands the request to another view; or when its
body was not read. A request handed only to a library function (`render(request, ...)`) is
no doubt. A read of the method that is only compared with written texts
(`request.method == "POST"`, `!=`, `in ("GET", "HEAD")`, `not in`; the scan fact
`call_site.compared_with`) is no doubt either (ruled 2026-12-01, option A): the test picks
what the view does, the view runs for every method, and the row says that, as a Spring
handler of no method that tests `request.getMethod()` has `resolved` rows. A view that
answers 405 by hand is `resolved` for any method by the same rule. The read stays a doubt
in a wrapper the path ran through, in its own body or in a helper it hands the request to
(the test may decide whether the view runs at all), in a body that hands the request to a
value it calls, and where the method goes anywhere else
(`HANDLERS[request.method]`, `request.method.lower()`, a comparison with a name). Example:
`def v(request): return HANDLERS[request.method](request)` gives one row, method NULL,
`partial`. The row's question `not_read` (ruled 2026-11-25, R4) names the column
`method`, the reason and the code: `not_readable` at the call that reads the method (or at
the registration, where the row names no handler), `external` at a library handler whose
body was not read. One question per wire identity. Tests:
`tests/application/test_django_verbs.py::test_a_view_that_reads_request_method_files_a_not_read_question`,
`::test_a_helper_that_reads_the_method_is_the_code_the_question_names`,
`tests/application/test_django_class_views.py::test_an_unread_library_dispatch_files_a_not_read_question`,
`tests/application/test_django_verbs.py::test_a_view_that_reads_request_method_is_partial`,
`::test_a_view_that_only_compares_the_method_with_a_text_is_resolved`,
`::test_a_wrapper_that_compares_the_method_before_it_hands_the_request_on_is_partial`,
`::test_a_view_that_hands_its_request_to_a_helper_that_reads_the_method_is_partial`,
`::test_a_view_that_calls_another_view_with_its_request_is_partial`,
`::test_a_view_that_hands_its_request_only_to_a_library_function_is_resolved`,
`::test_a_wrapper_that_reads_no_method_keeps_the_row_resolved`.

## Catalog-level roles (survey of 2026-11-23)

Every row names the existing word and one catalog line. The survey read the catalogs and the
format document; a test named here is a name match unless a table above cites it.

### Role → existing catalog word(s)

| role | word(s) | style | example |
|---|---|---|---|
| method fixed by the registration call | `captures.http_method: GET` | fluent | `src/sextant/catalogs/flask.yml:44-45` |
| method fixed by the rule | `verb: GET` | combinator | `src/sextant/catalogs/ktor-routing.yml:313` |
| method fixed by the annotation type | `annotations[].method: [GET]` | annotation_driven | `src/sextant/catalogs/spring-mvc.yml:163` |
| method from an attribute of the annotation | `method_from` | annotation_driven | `src/sextant/catalogs/spring-mvc.yml:116`; `src/sextant/catalogs/quarkus-reactive-routes.yml` `method_from: methods` |
| method from a keyword/list argument | `http_method: { keyword, absent, case }` | fluent | `src/sextant/catalogs/flask.yml:43` |
| method from one argument (enum/field) | `http_method: argN` + `verb_values.fields` | fluent | `src/sextant/catalogs/vertx-web.yml:111-112, 66-97` |
| method from one argument | `verb_arg` + `verb_values.{fields,getters}` | combinator | `src/sextant/catalogs/ktor-routing.yml:255, 282-300` |
| method added by a later chained call | step `captures.http_method` + `repeats` | fluent | `src/sextant/catalogs/vertx-web.yml:173-174` |
| method set for a whole nested block | prefix rule with `verb_arg` | combinator | `src/sextant/catalogs/ktor-routing.yml:254-255` |
| method = handler's method name | `dispatch: [{name, parameters, method}]` | supertype_dispatch | `src/sextant/catalogs/jakarta-servlet.yml:123-144` |
| no method -> closed list, one row each | `all_methods: [...]` | annotation_driven, combinator | `src/sextant/catalogs/spring-mvc.yml:157`, `src/sextant/catalogs/ktor-routing.yml:237` |
| no method -> ONE row "any" | `verbless_serves: any` (column `method_kind`) | fluent, annotation_driven | `src/sextant/catalogs/vertx-web.yml:51`, `src/sextant/catalogs/quarkus-reactive-routes.yml:56` |
| no method at all, never fanned out | `verb: none` (+ `registered_verb`) | combinator | `src/sextant/catalogs/ktor-routing.yml:334-335` |
| empty method list is an error | (engine) `refused_registration` / `no_methods` | fluent | `src/sextant/application/resolve/engines/fluent.py:1324-1326` |
| no path -> every path | `pathless_serves` | fluent | `src/sextant/catalogs/vertx-web.yml:55` |
| route text is a regex | `url_is: pattern` / `pattern_from` (column `path_kind`) | fluent / annotation_driven | `src/sextant/catalogs/vertx-web.yml:114`, `src/sextant/catalogs/quarkus-reactive-routes.yml:62` |
| framework refuses a path with no `/` | `refuses_unrooted_path` | fluent | `src/sextant/catalogs/vertx-web.yml:61` |
| handler = argument | `handler: argN`/`{arg, keyword}`; `handler_arg` | fluent; combinator | `src/sextant/catalogs/flask.yml:56`; `src/sextant/catalogs/ktor-routing.yml:313` |
| handler = decorated function | step `{ method: __call__, captures: { handler: arg0 } }` + value-model `result_returns` | fluent | `src/sextant/catalogs/flask.yml:61`, `src/sextant/catalogs/value-models/flask.yml:15` |
| route with no handler | `handler: none` | combinator | `src/sextant/catalogs/spring-cloud-gateway.yml:152` |
| handler object -> which method runs | `handler_methods` | fluent | `src/sextant/catalogs/vertx-web.yml:347` |
| middleware passes on | `passes_on`, `framework_handlers` | fluent | `src/sextant/catalogs/vertx-web.yml:311-314, 338` |
| chain call that reads nothing | `continuations[].pass_through: true`; capture-less step with `returns_receiver: true` | combinator; fluent | `src/sextant/catalogs/spring-cloud-gateway.yml:172`; `src/sextant/catalogs/vertx-web.yml:233` |
| class handler: entry point replaced | `bypassed_by` | supertype_dispatch | `src/sextant/catalogs/jakarta-servlet.yml:182-186` |
| class handler: inherited mapped methods | `mapping.inherit_unoverridden` | annotation_driven | `src/sextant/catalogs/spring-mvc.yml:102` |
| prefix on the class | `prefix_annotation` + `prefix_from` + `path_separator` | annotation_driven | `src/sextant/catalogs/spring-mvc.yml:106,110,158` |
| constant prefix | `path_prefix` | annotation_driven | `src/sextant/catalogs/spring-actuator.yml:89` |
| prefix by a nesting block | `vocabulary.prefixes[]` (`path_arg`, `body_arg`/`subtree_arg`) | combinator | `src/sextant/catalogs/ktor-routing.yml:250-251` |
| prefix by mounting a router object | `router_type` + `mount[]` (`router_arg`, `prefix_arg` \| `prefix_from: receiver_path`) | fluent | `src/sextant/catalogs/vertx-web.yml:288-301`, `src/sextant/catalogs/flask.yml:99-105` |
| mount written from the child: the argument is the parent | `mount[].parent_arg` (no `router_arg`) | fluent | `src/sextant/catalogs/flask-restful.yml` |
| the call makes the router and mounts it on its receiver | `mount[].router_arg: result` | fluent | `src/sextant/catalogs/flask-restx.yml` |
| default held prefix from another argument; a router served only where mounted | `router_holds[].prefix_default`, `strip_trailing`; `served_only_mounted` | fluent | `src/sextant/catalogs/flask-restx.yml` |
| prefix held by the router's constructor | `router_holds[]` | fluent | `src/sextant/catalogs/fastapi.yml:136-140`, `src/sextant/catalogs/flask.yml:83-85` |
| mount prefix replaces the held one | `prefix_replaces_own: true` | fluent | `src/sextant/catalogs/flask.yml:102` |
| how prefix + path join | `path_join: leading_slash \| concatenate \| single_slash`; `path_separator` | fluent/combinator; annotation_driven | `src/sextant/catalogs/fastapi.yml:156`, `src/sextant/catalogs/flask.yml:78`, `src/sextant/catalogs/ktor-routing.yml:186`, `src/sextant/catalogs/spring-mvc.yml:110` |
| mount on a host | `host_arg`; step `collects: {kind: host,...}` | fluent | `src/sextant/catalogs/fastapi.yml:154-155`; `src/sextant/catalogs/vertx-web.yml:189-190` |
| framework refuses a mount/prefix | `refuses: [...]` | fluent | `src/sextant/catalogs/fastapi.yml:144` |
| same object across statements | `returns_receiver: true` | fluent step, value model | `src/sextant/catalogs/vertx-web.yml:174` |
| value behind a producer call | `url_via`, `channel_via`, value-model `identified_by` | fluent, single_call | `src/sextant/catalogs/vertx-webclient.yml:118` |
| value behind a DI bean | `bean_via` | fluent | `src/sextant/catalogs/spring-integration-amqp.yml:114` |
| receiver made by a call | `request_reads[].via` | all inbound | `src/sextant/catalogs/flask.yml:129` |
| chain result consumed as an argument | `terminal_via_argument`; `via_argument_of` + `continue` | fluent | `src/sextant/catalogs/okhttp.yml:92`; `src/sextant/catalogs/spring-integration-amqp.yml:126` |
| annotation on the method that BUILDS the chain | `method_annotation: {annotation, arg, into}` | fluent root | `src/sextant/catalogs/spring-integration-amqp.yml:120-121` |
| request parameter marker | `request_params[]` (annotation or marker call) | annotation_driven, fluent | `src/sextant/catalogs/spring-mvc.yml:73-96`, `src/sextant/catalogs/fastapi.yml:181-208` |
| request read in the body | `request_reads[]` | all inbound | `src/sextant/catalogs/jakarta-servlet.yml:91-93` |
| request read in the body, on a request parameter with no written class (`def view(request): request.GET.get('q')`; the role of `req.getParameter("q")`) | `request_reads[]` with `via`: the producing read (`GET`, `headers`, `COOKIES`, DRF `query_params`; `POST` with kind `form`, a field of a form body, approved 2026-11-30) is matched on a parameter whose class the facts do not name, as the `kind: method` read is (2026-11-30), and only on a route the entry's own catalog derived. The scanner writes the read as a call and the next call has it as its receiver. `tests/application/test_django_requests.py` | all inbound | `src/sextant/catalogs/django.yml`, `django-rest-framework.yml` |
| route demands a header/param | `request_requirement`, `request_requirement_attrs` | combinator, annotation_driven | `src/sextant/catalogs/ktor-routing.yml:258-259`, `src/sextant/catalogs/spring-mvc.yml:149` |
| two handlers on one address is an error | `mapping.duplicate: conflict` | annotation_driven | `src/sextant/catalogs/spring-mvc.yml:127` |
| route disabled / removed | `serves` capture, `poisons` | fluent | `src/sextant/catalogs/vertx-web.yml:194-199` |
| automatic HEAD/OPTIONS | NO word; stated boundary, not published | all | C |
| router named by a string / module / class | `mount[].router_named: {variable}` (approved 2026-11-22); the root module by `root_setting` (approved 2026-11-23) | fluent | `src/sextant/catalogs/django.yml` (D02 §2 `fluent`) |
| decorator/annotation on the handler changes a fluent route | `matches.annotations` (`fqn`, `method`, `method_from`), the `annotation_driven` words, read by the fluent engine (ruled 2026-11-23) | fluent | `src/sextant/catalogs/django.yml` (D02 §2 `fluent`) |

### Words that have the same role under different names

1. `url_is: pattern` (fluent) = `pattern_from: [attr]` (annotation_driven). Evidence: D02 `:2475` "(`annotation_driven` spells the same marker `pattern_from`, an attribute list; the column is `path_kind`.)"; `src/sextant/catalogs/quarkus-reactive-routes.yml:57-62` "Same row Vert.x Web's `getWithRegex` derives."
2. `verbless_serves: any` in `matches` (fluent) = `mapping.verbless_serves: any` (annotation_driven): the SAME word, one validator (`src/sextant/application/resolve/shapes/inbound_routes.py:93-106`: "the word `fluent` and `annotation_driven` catalogs share"). The combinator style has no equal; it has `all_methods` (fan-out) and `verb: none`.
3. `all_methods` under `mapping` (annotation_driven, `src/sextant/catalogs/spring-mvc.yml:157`) = top-level `matches.all_methods` (combinator, `src/sextant/catalogs/ktor-routing.yml:237`, `src/sextant/catalogs/spring-cloud-gateway.yml:124`): same name, same role, different place and different readers (`sql:628` vs `src/sextant/application/resolve/engines/combinator.py:620`).
4. `captures.http_method: <LITERAL>` (fluent) = `verb: <LITERAL>` (combinator) = `annotations[].method: [..]` (annotation_driven) = `dispatch[].method` (supertype_dispatch). Four names for "this entry pre-sets the method".
5. `captures.http_method: argN` (fluent) = `verb_arg: N` (combinator) = `method_from: <attr>` (annotation_driven): "read the method from a position". Value tables: `verb_values` is shared by fluent (`src/sextant/application/resolve/engines/fluent.py:3902`, top of `matches`) and combinator (`src/sextant/application/resolve/engines/combinator.py:618-619`, under `vocabulary`): same word, two places.
6. `captures.handler: argN` (fluent) = `handler_arg: N` (combinator). `handler: none` (combinator) has no fluent twin (fluent: no `handler` capture / every handler passes on -> no row).
7. `captures.url: argN` (fluent) = `path_arg: N` / `path: ""` (combinator) = `path_from` / `path_from_siblings` (annotation_driven) = `address: {annotation, args}` (supertype_dispatch).
8. Prefix: `prefix_annotation`+`prefix_from` (annotation_driven) / `vocabulary.prefixes[].path_arg` (combinator) / `mount[].prefix_arg` + `router_holds[].prefix_arg` (fluent) / `path_prefix` constant (annotation_driven).
9. Join rule: `path_join` (fluent, combinator) vs `path_separator: "/"` (annotation_driven, `src/sextant/catalogs/spring-mvc.yml:107-110`: "joins a class prefix to a method path with exactly one `/`") — the same behaviour as `path_join: single_slash`.
10. `url_via` = `channel_via` = value-model `identified_by` (D02 `:635-639`, `src/sextant/application/resolve/shapes/chains.py:2695-2698`: "one grammar, `{owner, method, arg}`, two positions").
11. `pass_through: true` (combinator continuation) ~ a capture-less fluent step with `returns_receiver: true`: both mean "a call in the chain that carries it on and reads nothing". NOT the same as `passes_on` (which handler answers) or the `handler_pass_through` question. Three different things share the words "pass" / "through".
12. `request_requirement` (combinator rule) = `request_requirement_attrs` (annotation_driven) = step `collects: {kind, name, value}` (fluent): "the route declaration demands this of the request".
13. `inherit_unoverridden` (annotation_driven) vs the supertype_dispatch member union over scanned intermediates (`src/sextant/application/resolve/engines/supertype_dispatch.py:179-189`, no word): both answer "a handler declared on a scanned base class serves under the subclass".
14. `terminal_via_argument` (on a terminal) vs `via_argument_of` + `continue` (on a root/step): the same join (chain result -> argument of a named call), declared from the two ends (`src/sextant/application/resolve/shapes/chains.py:2870-2874`: "`via_argument_of` without `continue` would be an execute-join on a root, which `terminal_via_argument` already is").


## Cases with no rule today

No rule reads these. The first three are ruled not supported (2026-11-23): the row keeps its
reason, and no rule enumerates the values. A copy (`list(x)`) and `.format` were in this
table; they are ruled and built now (rows in "Lists and arrays" and "Constants and text").

| Case | Example | Seen in |
|---|---|---|
| A registration call inside a loop or a comprehension | `for r in REDIRECTS: urls += [path(r.old_url, ...)]` | **RULED 2026-11-23: not supported.** Counted in 14 Python projects: about 15 places, 9 over a run-time registry, 6 over written values (zulip 4, redash 1, home-assistant 1). Measured 2026-11-24 on zulip: 22 rows with no path stand for 149 Django patterns. The question that names the registration is filed (ruled 2026-11-25, R4): `not_read`, column `path`, `non_enumerable`, the registering method and its call (`tests/application/test_django_routes.py::test_a_registration_in_a_loop_whose_path_is_not_read_files_a_question`). A path not read outside a loop files none (OI-566) |
| A map or dict as a value source, a lookup by key | `handlers[request.method]`; `Map.of(...)`; `switch` | **RULED 2026-11-23: not supported.** zulip `rest_dispatch`: 295 routes, 829 Django (method, route) pairs (OI-504) |
| A `**kwargs` parameter (the left-over keywords) | `rest_path("realm", GET=f, PATCH=g)` | **RULED 2026-11-23: not supported.** zulip, the same 295 routes: one any-method row each, `partial` (OI-503) |
| A constant read from another class (Java) | `Other.TOPIC` | no test found (the "Static field" row is the nearest rule) |

## Known disagreements in the code's own text

- `values.py:38-43` says "There is no cap"; `values.py:349-371` defines three caps.
- `values.py:5463-5466` says an environment read's default is never read;
  `tests/application/test_environment_reads.py:1-4` says it renders as `${KEY:-default}`.
- A hand-off into a library named in `extract_libraries` is stated as followed
  (`docs/superpowers/specs/2026-11-02-per-path-truth-design.md` rule 1); no walk-level test
  was found.
