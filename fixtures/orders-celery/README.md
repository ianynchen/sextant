# orders-celery

Sextant's own Celery test project. It pins `celery` 5.7.0 (see `uv.lock`) so the Python
reader's Celery catalogs are tested against the real library. The probe
`scripts/probes/celery_rules.py` runs with this fixture's interpreter.

Prime the environment: `python tests/fixture_python.py`.
