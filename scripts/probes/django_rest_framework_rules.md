# Django REST Framework routing rules

Measured by `django_rest_framework_rules.py`, run as
`fixtures/orders-django/.venv/bin/python -I scripts/probes/django_rest_framework_rules.py`.
Every rule below is an `assert` in the script. The viewsets are registered on routers built
in-process with settings configured by `django.conf.settings.configure(...)` (no database, no
network), and each rule reads the router's own `urls`.

**Version scope.** Django REST Framework 3.18.3 on Django 5.2.8, pinned in the fixture's
`pyproject.toml` and `uv.lock`. The running process prints both versions on its first lines.
Every verdict holds for these versions and no other.

## Routers

`SimpleRouter.get_urls` builds one route for each entry of its `routes` table that has an
action the viewset class defines (`get_method_map`: `hasattr(viewset, action)`).

| Registration | Route | Methods |
|---|---|---|
| `register('users', ModelViewSet)` | `^users/$` | GET `list`, POST `create` |
| the same | `^users/(?P<pk>[^/.]+)/$` | GET `retrieve`, PUT `update`, PATCH `partial_update`, DELETE `destroy` |
| `@action(detail=True, methods=['post', 'delete'], url_path='set-password')` | `^users/(?P<pk>[^/.]+)/set-password/$` | POST, DELETE, the decorated method |
| `@action(detail=False)` on `recent` | `^users/recent/$` | GET |
| a `ViewSet` with `list` and `destroy` only | `^plain/$`, `^plain/(?P<pk>[^/.]+)/$` | GET `list`; DELETE `destroy` |
| a class with `create` only | `^creates/$` | POST; no item route is made |
| `lookup_field = 'slug'` on the class | `^ro/(?P<slug>[^/.]+)/$` | the item part takes the field's name |
| `register('', ViewSet)` | `^$`, `^(?P<pk>[^/.]+)/$` | the leading `/` is left out |
| `SimpleRouter(trailing_slash=False)` | `^plain$`, `^plain/(?P<pk>[^/.]+)$` | no `/` after a path |

`DefaultRouter` adds, for each route, a twin with a format suffix
(`^plain\.(?P<format>[a-z0-9]+)/?$`), and the API root view at the empty path. The catalog
states neither (OI-585).

## Class views and function views

- `APIView.dispatch` runs `getattr(self, request.method.lower(), self.http_method_not_allowed)`
  for a name in `http_method_names`: a subclass serves the method functions it has, as a Django
  `View` does. `APIView.options` answers OPTIONS for every class; it is the framework's own.
- `@api_view(['GET', 'PUT'])` makes an `APIView` subclass whose `http_method_names` are those
  and `options`. `@api_view()` serves GET.

## Request reads

- `request.query_params` is the Django request's `GET` (the same object): `.get` never raises,
  a subscript on an absent key raises a `KeyError`.

## Observations

| Check | 3.18.3 |
|---|---|
| Assertions in `scripts/probes/django_rest_framework_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 10 |

The `3.18.3` column is the version the process under test printed on its first line
(`importlib.metadata.version("djangorestframework")`, run by
`scripts/probes/django_rest_framework_rules.py` inside `fixtures/orders-django/.venv`),
not the version the fixture's `pyproject.toml` asked for.
