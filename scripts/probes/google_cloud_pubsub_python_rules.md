# google-cloud-pubsub client rules

Measured by `google_cloud_pubsub_python_rules.py`, run as
`fixtures/orders-pubsub/.venv/bin/python -I scripts/probes/google_cloud_pubsub_python_rules.py`.
Every rule below is an `assert` in the script. The first rules read the classes and their
signatures. The last two run against the Pub/Sub emulator: the script starts the official image
(`docker run -d --rm -p 8085:8085 gcr.io/google.com/cloudsdktool/google-cloud-cli:emulators
gcloud beta emulators pubsub start --host-port=0.0.0.0:8085`), sets `PUBSUB_EMULATOR_HOST`,
and removes the container at the end. Docker is needed.

**Version scope.** google-cloud-pubsub 2.44.0, pinned in the fixture's `uv.lock`. The running
process prints the version on its first line. Every verdict holds for this version and no other.

## Output of the run

```
google-cloud-pubsub 2.44.0
RULE: Defining symbols: publish on google.cloud.pubsub_v1.publisher.client.Client; subscribe on google.cloud.pubsub_v1.subscriber.client.Client; pull and subscription_path on google.pubsub_v1.services.subscriber.client.SubscriberClient; topic_path on google.pubsub_v1.services.publisher.client.PublisherClient; pubsub_v1.PublisherClient and pubsub_v1.SubscriberClient are subclasses of publisher.Client and subscriber.Client, so the three calls are inherited methods
RULE: Parameters: publish(self, topic, data, ordering_key, retry, timeout, attrs)
RULE: Parameters: subscribe(self, subscription, callback, flow_control, scheduler, use_legacy_flow_control, await_callbacks_on_shutdown)
RULE: Parameters: pull(self, request, subscription, return_immediately, max_messages, retry, timeout, metadata)
RULE: Parameters: topic_path(project, topic)
RULE: Parameters: subscription_path(project, subscription)
RULE: pull: request is positional (0); subscription and everything after it are keyword-only
RULE: topic_path("p", "t") == "projects/p/topics/t"; subscription_path("p", "s") == "projects/p/subscriptions/s"; both are static methods (callable on the class)
RULE: subscribe(path, callback) alone starts the stream: a message published afterwards reaches the callback with no further start call (the returned future is only for cancel)
RULE: pull(subscription=path, max_messages=n) returns the published message
OK
```

## Observations

| Check | 2.44.0 |
|---|---|
| Assertions in `scripts/probes/google_cloud_pubsub_python_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 10 |

The `2.44.0` column is the version the process under test printed on its first line
(`importlib.metadata.version`, run inside `fixtures/orders-pubsub/.venv`), not the version the
fixture's `pyproject.toml` asked for.
