from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from confluent_kafka import Consumer, Producer
from kafka import KafkaConsumer, KafkaProducer


async def a():
    p = AIOKafkaProducer(bootstrap_servers="b")
    await p.send_and_wait("aiokafka-out", b"1")


async def b():
    c = AIOKafkaConsumer("aiokafka-in", bootstrap_servers="b")
    async for m in c:
        print(m)


def c():
    Producer({}).produce("confluent-out", b"1")


def d():
    c = Consumer({})
    c.subscribe(["confluent-in"])
    c.poll(1)


def e():
    KafkaProducer().send("kafkapython-out", b"1")


def f():
    for m in KafkaConsumer("kafkapython-in"):
        print(m)
