"""Sample FastAPI app used as a scan fixture."""

import os
import boto3
import psycopg2
import redis

from fastapi import FastAPI

# architect: memory=512
# architect: timeout=30
# architect: service=payments-api
# architect: compliance=pci

DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")
PAYMENTS_BUCKET = os.environ["PAYMENTS_BUCKET"]
EVENTS_QUEUE_URL = os.environ["EVENTS_QUEUE_URL"]
NOTIFICATIONS_TOPIC_ARN = os.environ["NOTIFICATIONS_TOPIC_ARN"]
ORDERS_TABLE = os.environ["ORDERS_TABLE"]
STRIPE_API_KEY = os.environ["STRIPE_API_KEY"]
JWT_SECRET = os.environ["JWT_SECRET"]
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")

app = FastAPI()

s3 = boto3.client("s3")
sqs = boto3.client("sqs")
sns = boto3.client("sns")
dynamo = boto3.resource("dynamodb")
secrets = boto3.client("secretsmanager")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/pay")
def process_payment(amount: float):
    conn = psycopg2.connect(DATABASE_URL)
    r = redis.from_url(REDIS_URL)
    s3.put_object(Bucket=PAYMENTS_BUCKET, Key="receipt.pdf", Body=b"")
    sqs.send_message(QueueUrl=EVENTS_QUEUE_URL, MessageBody="paid")
    sns.publish(TopicArn=NOTIFICATIONS_TOPIC_ARN, Message="Payment received")
    return {"ok": True}
