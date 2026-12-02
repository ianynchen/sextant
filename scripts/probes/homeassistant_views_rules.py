"""Home Assistant's view registration rules, read from its source (`homeassistant-views.yml`).

Run as `.venv/bin/python -I scripts/probes/homeassistant_views_rules.py <home-assistant checkout>`
(the `py-home-assistant` pin: `examples/py-home-assistant`). Home Assistant is not run: the
rules are what its own code does, and the probe asserts each one on that code's syntax tree.
It prints the version the checkout's `pyproject.toml` states, one `RULE:` line per rule, then
`OK`.
"""

import ast
import sys
import tomllib
from pathlib import Path

root = Path(sys.argv[1])
print("homeassistant", tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"])


def rule(text: str) -> None:
    print("RULE:", text)


def method(path: str, cls: str, name: str) -> ast.FunctionDef:
    tree = ast.parse((root / path).read_text(encoding="utf-8"))
    (found,) = (
        node
        for klass in tree.body
        if isinstance(klass, ast.ClassDef) and klass.name == cls
        for node in klass.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    )
    return found


register_view = method(
    "homeassistant/components/http/server.py", "HomeAssistantHTTP", "register_view"
)
text = ast.unparse(register_view)
assert "if isinstance(view, type):\n        view = view()" in text
assert "view.register(self.hass, self.app, self.app.router)" in text
rule(
    "HomeAssistantHTTP.register_view(view) takes a class or an object of it: a class is made "
    "into an object (view = view()), then view.register(hass, app, app.router) runs"
)

register = method("homeassistant/helpers/http.py", "HomeAssistantView", "register")
text = ast.unparse(register)
assert "urls = [self.url, *self.extra_urls]" in text
loops = [node for node in ast.walk(register) if isinstance(node, ast.For)]
names = ast.literal_eval(loops[0].iter)
assert names == ("get", "post", "delete", "put", "patch", "head", "options")
assert "if not (handler := getattr(self, method, None)):\n            continue" in text
assert "router.add_route(method, url, handler) for url in urls" in text
rule(
    "HomeAssistantView.register adds one aiohttp route for each url of "
    "[self.url, *self.extra_urls] and each method function the view has, of the names "
    "('get', 'post', 'delete', 'put', 'patch', 'head', 'options'), looked up by name"
)
print("OK")
