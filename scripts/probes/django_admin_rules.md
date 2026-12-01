# Django admin routing rules

Measured by `django_admin_rules.py`, run as
`fixtures/orders-django/.venv/bin/python -I scripts/probes/django_admin_rules.py`.
Every rule below is an `assert` in the script. The models are in two apps the script writes
to a temporary directory, with settings configured by `django.conf.settings.configure(...)`
(no database, no network), and each rule reads the site's own `get_urls()`.

**Version scope.** Django 5.2.8, pinned in the fixture's `pyproject.toml` and `uv.lock`. The
running process prints the version on its first line. Every verdict holds for this version
and no other.

## Model routes

`AdminSite.get_urls` includes, for each registered model, the routes of
`ModelAdmin.get_urls` below `<app label>/<model name>/`.

| Route | View |
|---|---|
| `api/check/` | `changelist_view` |
| `api/check/add/` | `add_view` |
| `api/check/<path:object_id>/history/` | `history_view` |
| `api/check/<path:object_id>/delete/` | `delete_view` |
| `api/check/<path:object_id>/change/` | `change_view` |
| `api/check/<path:object_id>/` | a library `RedirectView`, no method of the admin class |

- No admin view tests the request method before it runs: each route serves any method.
- A registration with no admin class (`site.register(Role)`) uses `ModelAdmin`: the same
  six routes.
- An admin class that defines `get_urls` builds its own route list. The catalog names the
  method (`changed_by`): the six rows of such a class are `partial`. The routes it adds
  are not read (OI-587).

## The path of a model

- The model name is the class name in lower case (`Check` gives `check`).
- The app label of a model, the first that applies:
  1. `Meta.app_label` on the model (`Moved` in `shop.api.models` gives `shop_auth/moved/`).
  2. The app whose name is the longest start of the model's module. The label is the
     `label` of its `AppConfig` subclass (`ShopAuthConfig`: `name = 'shop.auth'`,
     `label = 'shop_auth'`; `Role` in `shop.auth.things` gives `shop_auth/role/`), or the
     last part of its name where it has no config class or the class writes no `label`
     (`shop.api` gives `api`).

Django asks `INSTALLED_APPS` which packages are apps. The catalog does not read that list:
it takes the config classes of the program, then the package that holds the `models` module.

## The site

- `django.contrib.admin.site` is one `AdminSite` object the library builds
  (`django.contrib.admin.sites.site`).
- `@admin.register(Model)` registers on it and hands the class back.
- `@admin.register(Model, site=s)` registers on `s`, not on the default site.
- `site.urls` is `(the site's routes, 'admin', the site's name)`, the value
  `path(prefix, site.urls)` takes.
- The site serves routes of its own (the index, `login/`, `logout/`, `password_change/`,
  `password_change/done/`, `autocomplete/`, `jsi18n/`,
  `r/<path:content_type_id>/<path:object_id>/`). The catalog does not state them (OI-587).

## Observations

| Check | 5.2.8 |
|---|---|
| Assertions in `scripts/probes/django_admin_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 12 |

The `5.2.8` column is the version the process under test printed on its first line
(`importlib.metadata.version("django")`, run by `scripts/probes/django_admin_rules.py`
inside `fixtures/orders-django/.venv`), not the version the fixture's `pyproject.toml` asked
for.
