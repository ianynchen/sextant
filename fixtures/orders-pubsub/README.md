# orders-pubsub

Sextant's own Google Cloud Pub/Sub test project. It pins `google-cloud-pubsub` 2.44.0 and
`apache-beam` (see `uv.lock`) so the Python reader's Pub/Sub catalogs are tested against the
real libraries. The probes in `scripts/probes/google_cloud_pubsub_python_rules.py` and
`scripts/probes/apache_beam_pubsub_rules.py` run with this fixture's interpreter.

Prime the environment: `python tests/fixture_python.py`.
