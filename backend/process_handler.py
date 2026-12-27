"""Lambda 2: processes one dispute for each message in the SQS queue."""

import json
import os
from functools import lru_cache

import boto3

import jobs
from dispute_system import BusinessError, SystemUnavailable, resolve_dispute

ACTOR = "processing"
MAX_ATTEMPTS = 3
RETRY_SECONDS = 5


@lru_cache
def _sqs():
    return boto3.client("sqs")


def lambda_handler(event, context):
    # Only messages listed here go back to the queue. The rest are done.
    retry = [m["messageId"] for m in event["Records"] if not handle(m)]
    return {"batchItemFailures": [{"itemIdentifier": message_id} for message_id in retry]}


def handle(message):
    """Returns True if the message is finished with, False to try it again."""
    body = json.loads(message["body"])
    job_id, row_number = body["job_id"], body["row_number"]

    if not jobs.claim_row(job_id, row_number, ACTOR):
        row = jobs.get_row(job_id, row_number)
        # Finished: a duplicate message, drop it. In progress: another worker has
        # it, so check again later in case that worker crashed.
        return row is None or row["processing_status"] in (jobs.COMPLETED, jobs.FAILED)

    row = jobs.get_row(job_id, row_number)
    # Decrypted only here, for as long as it takes to process.
    data = jobs.row_data(row, jobs.job_key(job_id))
    try:
        resolve_dispute(f"{job_id}-{row_number}", data)
    except BusinessError as error:
        jobs.finish_row(job_id, row_number, jobs.FAILED, ACTOR, jobs.BUSINESS, str(error))
    except SystemUnavailable as error:
        if row["attempts"] < MAX_ATTEMPTS:
            details = f"{error} (attempt {row['attempts']} of {MAX_ATTEMPTS})"
            jobs.finish_row(job_id, row_number, jobs.IN_QUEUE, ACTOR, jobs.SYSTEM, details)
            _sqs().change_message_visibility(
                QueueUrl=os.environ["QUEUE_URL"],
                ReceiptHandle=message["receiptHandle"],
                VisibilityTimeout=RETRY_SECONDS,
            )
            return False
        details = f"{error} (gave up after {MAX_ATTEMPTS} attempts)"
        jobs.finish_row(job_id, row_number, jobs.FAILED, ACTOR, jobs.SYSTEM, details)
    else:
        jobs.finish_row(job_id, row_number, jobs.COMPLETED, ACTOR)

    print(f"Job {job_id}, row {row_number}: done")
    return True
