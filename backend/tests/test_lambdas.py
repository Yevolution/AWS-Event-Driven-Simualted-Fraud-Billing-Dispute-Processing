import json

import boto3
import pytest
from conftest import BUCKET, receive, upload

import jobs
from process_handler import lambda_handler as process
from validate_handler import lambda_handler as validate

HEADER = ["Name", "Acc Number", "Amount"]
GOOD = ["Sara", "123456789012", 75.5]


def statuses(job_id="job1"):
    return {r["row_number"]: r["processing_status"] for r in jobs.get_rows(job_id)}


def test_validation_saves_and_queues():
    validate(upload([HEADER, GOOD, ["Lina", "123", 80]]), None)

    good, bad = jobs.get_rows("job1")
    assert (good["processing_status"], jobs.row_data(good, jobs.job_key("job1"))["Amount"]) == ("IN_QUEUE", 75.5)
    assert (bad["validation_status"], bad["processing_status"], bad["error_type"]) == (
        "FAILED", "NOT_PROCESSED", "BUSINESS",
    )
    assert "12 digits" in bad["error_reason"]
    assert [json.loads(m["body"]) for m in receive()] == [{"job_id": "job1", "row_number": 2}]

    files = boto3.client("s3").list_objects_v2(Bucket=BUCKET, Prefix="output/")["Contents"]
    assert [f["Key"] for f in files] == [
        "output/job1/my disputes_processed.json", "output/job1/my disputes_processed.xlsx",
    ]


def test_same_upload_event_twice_does_not_reset_finished_rows():
    event = upload([HEADER, GOOD])
    validate(event, None)
    process({"Records": receive()}, None)
    validate(event, None)
    assert statuses() == {2: "COMPLETED"}
    assert receive() == []


def test_rows_not_queued_by_a_crashed_run_are_queued_by_the_retry(monkeypatch):
    event = upload([HEADER, GOOD])
    with monkeypatch.context() as m:
        m.setattr("validate_handler._queue", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            validate(event, None)
    assert receive() == []
    validate(event, None)
    assert len(receive()) == 1


@pytest.mark.parametrize("content, message", [
    (b"not a workbook", "not a valid"), ([["Name", "Amount"], ["Sara", 60]], "Acc Number"),
])
def test_unusable_file_is_rejected(content, message):
    validate(upload(content), None)
    job = jobs.get_job("job1")
    assert job["status"] == "REJECTED" and message in job["error"]


def test_file_outside_a_job_folder_is_ignored():
    event = upload([HEADER, GOOD])
    event["Records"][0]["s3"]["object"]["key"] = "input/sample.xlsx"
    validate(event, None)
    assert jobs.recent_jobs() == []


def test_success_with_history():
    validate(upload([HEADER, GOOD]), None)
    assert process({"Records": receive()}, None) == {"batchItemFailures": []}
    assert statuses() == {2: "COMPLETED"}
    assert [e["status"] for e in jobs.get_history("job1", 2)] == [
        "IN_QUEUE", "IN_PROGRESS", "COMPLETED",
    ]


def test_duplicate_message_is_processed_once(monkeypatch):
    calls = []
    monkeypatch.setattr("process_handler.resolve_dispute", lambda *a: calls.append(a))
    validate(upload([HEADER, GOOD]), None)
    messages = receive()
    process({"Records": messages}, None)
    assert process({"Records": messages}, None) == {"batchItemFailures": []}
    assert len(calls) == 1


def test_business_error_is_not_retried():
    validate(upload([HEADER, ["Omar", "123456780000", 75]]), None)
    assert process({"Records": receive()}, None) == {"batchItemFailures": []}
    row = jobs.get_row("job1", 2)
    assert (row["processing_status"], row["error_type"], row["attempts"]) == ("FAILED", "BUSINESS", 1)


def test_system_error_is_retried_then_fails():
    validate(upload([HEADER, ["Omar", "123456789999", 75]]), None)
    messages = receive()
    for _ in range(2):
        assert len(process({"Records": messages}, None)["batchItemFailures"]) == 1
        assert statuses() == {2: "IN_QUEUE"}
    assert process({"Records": messages}, None) == {"batchItemFailures": []}
    row = jobs.get_row("job1", 2)
    assert (row["processing_status"], row["error_type"], row["attempts"]) == ("FAILED", "SYSTEM", 3)


def test_crashed_worker_is_replaced(monkeypatch):
    validate(upload([HEADER, GOOD]), None)
    messages = receive()
    assert jobs.claim_row("job1", 2, "worker that crashed")
    # Still held by the other worker: leave it, and check again later.
    assert len(process({"Records": messages}, None)["batchItemFailures"]) == 1
    monkeypatch.setattr(jobs, "CLAIM_SECONDS", -1)
    process({"Records": messages}, None)
    assert statuses() == {2: "COMPLETED"}
