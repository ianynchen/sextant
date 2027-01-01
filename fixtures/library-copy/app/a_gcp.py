import apache_beam as beam
from google.cloud import pubsub_v1


def a():
    p = pubsub_v1.PublisherClient()
    p.publish("projects/p/topics/pubsub-out", b"1")


def cb(m):
    m.ack()


def b():
    s = pubsub_v1.SubscriberClient()
    s.subscribe("projects/p/subscriptions/pubsub-in", callback=cb)


def c():
    with beam.Pipeline() as p:
        (
            p
            | beam.io.ReadFromPubSub(topic="projects/p/topics/beam-in")
            | beam.io.WriteToPubSub("projects/p/topics/beam-out")
        )
