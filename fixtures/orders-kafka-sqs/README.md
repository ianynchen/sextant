# orders-kafka-sqs

Sextant's own Kafka and SQS test project. It pins `confluent-kafka` 2.16.2, `aiokafka` 0.15.0,
`kafka-python` 3.0.13 and `boto3` 1.45.9 (see `uv.lock`), so the Python reader's Kafka and SQS
catalogs are tested against the real libraries. The probes in
`scripts/probes/confluent_kafka_rules.py`, `aiokafka_rules.py`, `kafka_python_rules.py` and
`boto3_sqs_rules.py` run with this fixture's interpreter.

Prime the environment: `python tests/fixture_python.py`.
