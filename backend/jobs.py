"""Job, dispute and history records in DynamoDB. Used by the API and both Lambdas.

One table, with partition key "job_id" and sort key "record":

    record = JOB                       the uploaded file, and its encrypted key
    record = ROW#0000002               one dispute (Excel row 2), with the columns
                                       validation_status, processing_status,
                                       error_type and error_reason
    record = HISTORY#0000002#<time>..  one status change, added and never edited

A status change and its history entry are written in one transaction, so the
two can never disagree. The dispute data itself is encrypted: see encryption.py.
"""

import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache

import boto3
from botocore.exceptions import ClientError

import encryption

IN_QUEUE = "IN_QUEUE"
IN_PROGRESS = "IN_PROGRESS"
COMPLETED = "COMPLETED"
FAILED = "FAILED"
PASSED = "PASSED"
NOT_PROCESSED = "NOT_PROCESSED"  # failed validation, so never queued

BUSINESS = "BUSINESS"  # the data or the request is wrong: retrying will not help
SYSTEM = "SYSTEM"      # something was unavailable: retrying may help

RECENT_JOBS_INDEX = "recent-jobs"
# A worker that has held a dispute this long is assumed to have crashed.
# Must be longer than the timeout of the processing Lambda.
CLAIM_SECONDS = 60


@lru_cache
def _client():
    # The resource's client accepts plain Python values instead of {"S": "..."}.
    return boto3.resource("dynamodb").meta.client


def _table():
    return os.environ["TABLE_NAME"]


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _row_key(job_id, row_number):
    return {"job_id": job_id, "record": f"ROW#{row_number:07}"}


def _event(job_id, row_number, status, actor, details=None):
    now = _now()
    return {"Put": {"TableName": _table(), "Item": {
        "job_id": job_id,
        "record": f"HISTORY#{row_number:07}#{now}#{uuid.uuid4().hex[:8]}",
        "at": now,
        "status": status,
        "actor": actor,
        "details": details or "",
    }, "ConditionExpression": "attribute_not_exists(job_id)"}}


def _to_python(item):
    """DynamoDB returns numbers as Decimal. Ours are all whole numbers."""
    return {k: int(v) if isinstance(v, Decimal) else v for k, v in item.items()}


def _write(items):
    """Write everything or nothing. Returns False if a condition was not met."""
    try:
        _client().transact_write_items(TransactItems=items)
        return True
    except ClientError as error:
        reasons = {r.get("Code") for r in error.response.get("CancellationReasons", [])}
        if "ConditionalCheckFailed" in reasons:
            return False
        raise


def _query(**kwargs):
    items = []
    while True:
        page = _client().query(TableName=_table(), **kwargs)
        items += [_to_python(item) for item in page["Items"]]
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


# --- Jobs -------------------------------------------------------------------

def create_job(filename, submitted_by):
    job = {
        "job_id": str(uuid.uuid4()),
        "record": "JOB",
        "filename": filename,
        "submitted_by": submitted_by,
        "created_at": _now(),
        "status": "WAITING_FOR_FILE",
    }
    _client().put_item(TableName=_table(), Item=job)
    return job


def set_job_status(job_id, status, filename, error=""):
    """Also creates the job if the file was put in S3 by hand, without the API."""
    _client().update_item(
        TableName=_table(),
        Key={"job_id": job_id, "record": "JOB"},
        UpdateExpression=(
            "SET #status = :status, #error = :error, "
            "filename = if_not_exists(filename, :filename), "
            "created_at = if_not_exists(created_at, :now), "
            "submitted_by = if_not_exists(submitted_by, :by)"
        ),
        ExpressionAttributeNames={"#status": "status", "#error": "error"},
        ExpressionAttributeValues={
            ":status": status, ":error": error, ":filename": filename,
            ":now": _now(), ":by": "uploaded directly to S3",
        },
    )


def job_key(job_id):
    """The AES-256 key of a job. Created the first time, reused after that."""
    job = get_job(job_id)
    if "encrypted_key" not in job:
        # If two runs get here together, the first key saved is the one used.
        job = _client().update_item(
            TableName=_table(),
            Key={"job_id": job_id, "record": "JOB"},
            UpdateExpression="SET encrypted_key = if_not_exists(encrypted_key, :key)",
            ExpressionAttributeValues={":key": encryption.new_job_key(job_id)[1]},
            ReturnValues="ALL_NEW",
        )["Attributes"]
    return encryption.open_job_key(job_id, bytes(job["encrypted_key"]))


def get_job(job_id):
    response = _client().get_item(TableName=_table(), Key={"job_id": job_id, "record": "JOB"}, ConsistentRead=True)
    return response.get("Item")


def recent_jobs(limit=20):
    response = _client().query(
        TableName=_table(),
        IndexName=RECENT_JOBS_INDEX,
        KeyConditionExpression="#record = :job",
        ExpressionAttributeNames={"#record": "record"},
        ExpressionAttributeValues={":job": "JOB"},
        ScanIndexForward=False,
        Limit=limit,
    )
    return response["Items"]


# --- Disputes ---------------------------------------------------------------

def add_row(job_id, row_number, data, error, actor, key):
    """Encrypt and save a validated row. Does nothing if it was already saved by an earlier try."""
    return _write([
        {"Put": {
            "TableName": _table(),
            "Item": {
                **_row_key(job_id, row_number),
                "row_number": row_number,
                "data": encryption.encrypt_row(key, job_id, row_number, data),
                "validation_status": FAILED if error else PASSED,
                "processing_status": NOT_PROCESSED if error else IN_QUEUE,
                "error_type": BUSINESS if error else "",
                "error_reason": error or "",
                "attempts": 0,
            },
            "ConditionExpression": "attribute_not_exists(job_id)",
        }},
        _event(job_id, row_number, FAILED if error else IN_QUEUE, actor, error or "Passed validation"),
    ])


def row_data(row, key):
    return encryption.decrypt_row(key, row["job_id"], row["row_number"], bytes(row["data"]))


def get_rows(job_id):
    return _query(
        KeyConditionExpression="job_id = :id AND begins_with(#record, :prefix)",
        ExpressionAttributeNames={"#record": "record"},
        ExpressionAttributeValues={":id": job_id, ":prefix": "ROW#"},
        ConsistentRead=True,
    )


def get_row(job_id, row_number):
    response = _client().get_item(
        TableName=_table(), Key=_row_key(job_id, row_number), ConsistentRead=True
    )
    return _to_python(response["Item"]) if "Item" in response else None


def get_history(job_id, row_number):
    return _query(
        KeyConditionExpression="job_id = :id AND begins_with(#record, :prefix)",
        ExpressionAttributeNames={"#record": "record"},
        ExpressionAttributeValues={":id": job_id, ":prefix": f"HISTORY#{row_number:07}#"},
    )


def claim_row(job_id, row_number, actor):
    """Take a dispute for processing. Only one worker can succeed.

    Returns False if it is finished or another worker has it.
    """
    now = int(time.time())
    return _write([
        {"Update": {
            "TableName": _table(),
            "Key": _row_key(job_id, row_number),
            "UpdateExpression": "SET processing_status = :progress, claimed_at = :now ADD attempts :one",
            "ConditionExpression":
                "processing_status = :queued OR (processing_status = :progress AND claimed_at < :expired)",
            "ExpressionAttributeValues": {
                ":progress": IN_PROGRESS, ":queued": IN_QUEUE,
                ":now": now, ":expired": now - CLAIM_SECONDS, ":one": 1,
            },
        }},
        _event(job_id, row_number, IN_PROGRESS, actor),
    ])


def finish_row(job_id, row_number, status, actor, error_type="", details=""):
    """Record the outcome of a claimed dispute, or put it back with IN_QUEUE."""
    return _write([
        {"Update": {
            "TableName": _table(),
            "Key": _row_key(job_id, row_number),
            "UpdateExpression":
                "SET processing_status = :status, error_type = :type, error_reason = :details",
            "ConditionExpression": "processing_status = :progress",
            "ExpressionAttributeValues": {
                ":status": status, ":type": error_type, ":details": details,
                ":progress": IN_PROGRESS,
            },
        }},
        _event(job_id, row_number, status, actor, details),
    ])
