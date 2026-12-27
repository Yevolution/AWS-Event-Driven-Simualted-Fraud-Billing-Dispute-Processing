from io import BytesIO

import boto3
import pytest
from moto import mock_aws
from openpyxl import Workbook

import api
import auth
import encryption
import jobs
import process_handler
import validate_handler

BUCKET = "test-bucket"
ISSUER = "https://cognito.test/pool"
CLIENT_ID = "test-client"


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    """Simulated AWS. Never reaches a real account."""
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    for name, value in {
        "AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1", "S3_BUCKET": BUCKET, "TABLE_NAME": "disputes",
        "PROCESS_SECONDS": "0", "COGNITO_ISSUER": ISSUER, "COGNITO_CLIENT_ID": CLIENT_ID,
    }.items():
        monkeypatch.setenv(name, value)
    for cached in (jobs._client, encryption._kms, validate_handler._aws, process_handler._sqs, api._s3, auth._keys):
        cached.cache_clear()

    with mock_aws():
        boto3.client("s3").create_bucket(Bucket=BUCKET)
        queue = boto3.client("sqs").create_queue(QueueName="disputes")["QueueUrl"]
        monkeypatch.setenv("QUEUE_URL", queue)
        monkeypatch.setenv("KMS_KEY_ID", boto3.client("kms").create_key()["KeyMetadata"]["KeyId"])
        boto3.client("dynamodb").create_table(
            TableName="disputes",
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": n, "AttributeType": "S"} for n in ("job_id", "record", "created_at")
            ],
            KeySchema=[
                {"AttributeName": "job_id", "KeyType": "HASH"},
                {"AttributeName": "record", "KeyType": "RANGE"},
            ],
            GlobalSecondaryIndexes=[{
                "IndexName": "recent-jobs",
                "KeySchema": [
                    {"AttributeName": "record", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }],
        )
        yield


def upload(rows, job_id="job1", filename="my disputes.xlsx"):
    """Put a file in S3 and return the event that S3 would send to Lambda 1."""
    if isinstance(rows, bytes):
        content = rows
    else:
        book, buffer = Workbook(), BytesIO()
        for row in rows:
            book.active.append(row)
        book.save(buffer)
        content = buffer.getvalue()
    key = f"input/{job_id}/{filename}"
    boto3.client("s3").put_object(Bucket=BUCKET, Key=key, Body=content)
    return {"Records": [{"s3": {
        "bucket": {"name": BUCKET}, "object": {"key": key.replace(" ", "+")},
    }}]}


def receive():
    """Messages in the queue, in the shape that SQS sends to Lambda 2."""
    import os
    messages = boto3.client("sqs").receive_message(
        QueueUrl=os.environ["QUEUE_URL"], MaxNumberOfMessages=10
    ).get("Messages", [])
    return [
        {"messageId": m["MessageId"], "receiptHandle": m["ReceiptHandle"], "body": m["Body"]}
        for m in messages
    ]
