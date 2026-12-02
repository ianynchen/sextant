# Home Assistant view registration rules

Measured by `homeassistant_views_rules.py`, run as
`.venv/bin/python -I scripts/probes/homeassistant_views_rules.py examples/py-home-assistant`.
Home Assistant is not run: each rule is an `assert` on the syntax tree of its own source, at the
commit the `py-home-assistant` pin names (cf84a2b2).

**Version scope.** homeassistant 2026.12.0.dev0, the version the checkout's `pyproject.toml`
states, printed on the first line. Every verdict holds for this commit and no other.

## Output of the run

```
homeassistant 2026.12.0.dev0
RULE: HomeAssistantHTTP.register_view(view) takes a class or an object of it: a class is made into an object (view = view()), then view.register(hass, app, app.router) runs
RULE: HomeAssistantView.register adds one aiohttp route for each url of [self.url, *self.extra_urls] and each method function the view has, of the names ('get', 'post', 'delete', 'put', 'patch', 'head', 'options'), looked up by name
OK
```

## What the catalog takes from each rule

| Rule | Catalog |
|---|---|
| `register_view` takes a class or an object of it | the `register_view` roots; an object of a view class answers as its class (the engine's rule) |
| one route for each url of `[self.url, *self.extra_urls]` | two roots: `class_path: "{field:url}"` and `"{field:extra_urls}"` |
| each method function of the seven names | `supertype`, `dispatch` |

## Observations

| Check | 2026.12.0.dev0 |
|---|---|
| Assertions in `scripts/probes/homeassistant_views_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 2 |

The `2026.12.0.dev0` column is the version the checkout under test states, printed on the first
line by `scripts/probes/homeassistant_views_rules.py` from that checkout's own `pyproject.toml`,
not the version a caller passed in.
