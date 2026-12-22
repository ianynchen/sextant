"""`matches.handler_sends` (design 2026-12-21 §5c, D4): what the loader accepts."""

import pytest

from sextant.application.ports.catalogs import CatalogError
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource

_CATALOG = """\
id: throwaway
style: fluent
protocol: celery
direction: inbound
detect: {{ coordinates: [celery] }}
measured:
  - {{ artifact: celery, versions: ["5.7.0"], identity: reported, by: scripts/probes/celery_rules.md }}
matches:
  roots:
    - {{ owner: app.App, method: task, captures: {{ http_method: task, handler: arg0 }} }}
  terminal: [task]
  handler_sends: {block}
"""


@pytest.mark.parametrize(
    "block",
    ["{ methods: [] }", "{ views: [s] }", "{ methods: [delay], other: [x] }", "[delay]"],
)
def test_a_block_that_names_no_send_method_is_refused(tmp_path, block):
    (tmp_path / "throwaway.yml").write_text(_CATALOG.format(block=block), encoding="utf-8")
    with pytest.raises(CatalogError, match="handler_sends"):
        YamlCatalogSource(tmp_path).load()
