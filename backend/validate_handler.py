"""Lambda 1: starts when a file arrives in S3 at input/<job_id>/<filename>.xlsx.

Validates every row, saves the results and queues the rows that passed.
Safe to run twice for the same file, because AWS may do that.
"""

import json
import os
from functools import lru_cache
from pathlib import PurePosixPath
from urllib.parse import unquote_plus

import boto3

import jobs
from encryption import mask
from processor import output_name, process_bytes
from validator import ACCOUNT_COLUMN, FAILED, is_empty

ACTOR = "validation"


@lru_cache
def _aws(service):
    return boto3.client(service)


def lambda_handler(event, context):
    for record in event["Records"]:
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])
        parts = key.split("/")
        if len(parts) != 3 or parts[0] != "input" or not parts[2]:
            print(f"Ignored {key}: expected input/<job_id>/<filename>")
            continue
        validate_file(bucket, key, job_id=parts[1], filename=parts[2])


def validate_file(bucket, s3_key, job_id, filename):
    print(f"Job {job_id}: validating")
    jobs.set_job_status(job_id, "VALIDATING", filename)

    content = _aws("s3").get_object(Bucket=bucket, Key=s3_key)["Body"].read()
    try:
        processed_name = output_name(filename)
        processed, counts, rows = process_bytes(content, mask=mask)
    except ValueError as error:  # not a workbook, or a missing column
        print(f"Job {job_id}: rejected")
        jobs.set_job_status(job_id, "REJECTED", filename, str(error))
        return

    key = jobs.job_key(job_id)
    for row in rows:
        account = row["data"][ACCOUNT_COLUMN]
        if not is_empty(account):
            row["data"][ACCOUNT_COLUMN] = str(account)
        error = row["status_message"] if row["status"] == FAILED else None
        jobs.add_row(job_id, row["row_number"], row["data"], error, ACTOR, key)
        # Encrypted above. From here on, only the last 4 digits are used.
        if not is_empty(account):
            row["data"][ACCOUNT_COLUMN] = mask(account)

    _save_results(bucket, job_id, processed_name, processed, rows)

    # Queue from what is in the database, not from this run. If an earlier try
    # crashed before queueing, its rows are picked up here.
    waiting = [r["row_number"] for r in jobs.get_rows(job_id) if r["processing_status"] == jobs.IN_QUEUE]
    _queue(job_id, waiting)

    jobs.set_job_status(job_id, "VALIDATED", filename)
    print(f"Job {job_id}: {counts}, queued {len(waiting)}")


def _save_results(bucket, job_id, processed_name, processed, rows):
    folder = f"output/{job_id}"
    s3 = _aws("s3")
    s3.put_object(Bucket=bucket, Key=f"{folder}/{processed_name}", Body=processed)
    s3.put_object(
        Bucket=bucket,
        Key=f"{folder}/{PurePosixPath(processed_name).stem}.json",
        Body=json.dumps(rows, default=str, indent=2),
        ContentType="application/json",
    )


def _queue(job_id, row_numbers):
    for start in range(0, len(row_numbers), 10):  # SQS takes 10 at a time
        response = _aws("sqs").send_message_batch(
            QueueUrl=os.environ["QUEUE_URL"],
            Entries=[
                {
                    "Id": str(number),
                    "MessageBody": json.dumps({"job_id": job_id, "row_number": number}),
                }
                for number in row_numbers[start:start + 10]
            ],
        )
        if response.get("Failed"):
            # Fail this run so AWS tries the file again.
            raise RuntimeError(f"Could not queue {len(response['Failed'])} row(s)")
