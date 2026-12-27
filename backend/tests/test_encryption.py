"""Customer data must not be readable without the KMS key."""

from io import BytesIO

import boto3
import pytest
from conftest import BUCKET, receive, upload
from cryptography.exceptions import InvalidTag
from openpyxl import load_workbook

import encryption
import jobs
from process_handler import lambda_handler as process
from validate_handler import lambda_handler as validate

ROWS = [["Name", "Acc Number", "Amount"], ["Zelda", "123456789012", 75.5], ["Yusuf", "98765", 80]]
PERSONAL = ["Zelda", "Yusuf", "123456789012", "98765"]


def test_nothing_personal_is_readable_in_the_table_or_queue(capsys):
    validate(upload(ROWS), None)
    messages = receive()
    process({"Records": messages}, None)
    db = boto3.client("dynamodb")
    stored = str(db.scan(TableName="disputes")["Items"])
    logs = capsys.readouterr().out
    for value in PERSONAL:
        assert value not in stored and value not in str(messages) and value not in logs


def test_account_numbers_are_masked_in_the_output_files():
    validate(upload(ROWS), None)
    s3 = boto3.client("s3")
    read = lambda end: s3.get_object(Bucket=BUCKET, Key=f"output/job1/my disputes_processed.{end}")["Body"].read()
    sheet = load_workbook(BytesIO(read("xlsx"))).active
    assert [sheet["B2"].value, sheet["B3"].value] == ["••••••••9012", "••••8765"]
    assert b"123456789012" not in read("json") and b"98765" not in read("json")


def test_dispute_system_gets_the_full_number(monkeypatch):
    seen = []
    monkeypatch.setattr("process_handler.resolve_dispute", lambda ref, data: seen.append(data))
    validate(upload(ROWS), None)
    process({"Records": receive()}, None)
    assert seen == [{"Name": "Zelda", "Acc Number": "123456789012", "Amount": 75.5}]


def test_changed_or_moved_data_is_refused():
    key = b"k" * 32
    secret = encryption.encrypt_row(key, "job1", 2, {"Amount": 1})
    assert encryption.decrypt_row(key, "job1", 2, secret) == {"Amount": 1}
    for args in [(b"x" * 32, "job1", 2, secret), (key, "job1", 3, secret),
                 (key, "job2", 2, secret), (key, "job1", 2, secret[:-1] + bytes([secret[-1] ^ 1]))]:
        with pytest.raises(InvalidTag):
            encryption.decrypt_row(*args)


def test_each_job_has_its_own_key():
    jobs.set_job_status("a", "VALIDATING", "a.xlsx")
    jobs.set_job_status("b", "VALIDATING", "b.xlsx")
    assert jobs.job_key("a") == jobs.job_key("a") != jobs.job_key("b")
    assert len(jobs.job_key("a")) == 32  # 256 bits
