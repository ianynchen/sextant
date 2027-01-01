import boto3


def a():
    boto3.client("sqs").send_message(QueueUrl="http://x/sqs-client", MessageBody="1")


def b():
    boto3.resource("sqs").Queue("http://x/sqs-resource").send_message(MessageBody="1")
