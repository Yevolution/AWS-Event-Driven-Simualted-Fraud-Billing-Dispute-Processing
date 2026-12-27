import time

import jwt
import pytest
from conftest import CLIENT_ID, ISSUER, upload
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import auth
from api import app
from process_handler import lambda_handler as process
from validate_handler import lambda_handler as validate

client = TestClient(app)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def cognito_keys(monkeypatch):
    class Keys:
        def get_signing_key_from_jwt(self, token):
            jwt.get_unverified_header(token)
            return type("Key", (), {"key": KEY.public_key()})
    monkeypatch.setattr(auth, "_keys", lambda: Keys())


def headers(key=KEY, **changes):
    claims = {
        "iss": ISSUER, "client_id": CLIENT_ID, "token_use": "access", "username": "sara",
        "exp": time.time() + 60, "cognito:groups": ["Fraud_Analyst"],
    } | changes
    return {"Authorization": "Bearer " + jwt.encode(claims, key, algorithm="RS256")}


@pytest.mark.parametrize("bad, code", [
    ({}, 401),
    ({"Authorization": "Bearer nonsense"}, 401),
    (headers(key=OTHER_KEY), 401),
    (headers(exp=1), 401),
    (headers(iss="https://someone.else"), 401),
    (headers(client_id="another-app"), 401),
    (headers(token_use="id"), 401),
    (headers(**{"cognito:groups": []}), 403),
    (headers(**{"cognito:groups": ["Software_Engineer"]}), 403),
    (headers(**{"cognito:groups": ["General_Employee"]}), 403),
])
def test_access_is_refused(bad, code):
    for method, path in [("POST", "/jobs"), ("GET", "/jobs"), ("GET", "/jobs/x"),
                         ("GET", "/jobs/x/rows/2/history")]:
        body = {"json": {"filename": "a.xlsx"}} if method == "POST" else {}
        assert client.request(method, path, headers=bad, **body).status_code == code


@pytest.mark.parametrize("name", ["a.csv", "../a.xlsx", "a\\b.xlsx", ".xlsx/x", ""])
def test_bad_filename(name):
    assert client.post("/jobs", json={"filename": name}, headers=headers()).status_code == 422


def test_full_flow():
    created = client.post("/jobs", json={"filename": "d.xlsx"}, headers=headers())
    assert created.status_code == 201
    job_id = created.json()["job_id"]
    assert created.json()["upload"]["fields"]["key"] == f"input/{job_id}/d.xlsx"
    assert client.get(f"/jobs/{job_id}", headers=headers()).json()["status"] == "WAITING_FOR_FILE"

    from conftest import receive
    validate(upload([["Name", "Acc Number", "Amount"], ["Sara", "123456789012", 75.5],
                     ["Lina", "123", 80]], job_id, "d.xlsx"), None)
    assert client.get(f"/jobs/{job_id}", headers=headers()).json()["status"] == "PROCESSING"
    process({"Records": receive()}, None)

    job = client.get(f"/jobs/{job_id}", headers=headers()).json()
    assert job["status"] == "FINISHED" and job["submitted_by"] == "sara"
    assert job["validation"] == {"total": 2, "passed": 1, "failed": 1}
    assert job["processing"] == {
        "total": 1, "in_queue": 0, "in_progress": 0, "completed": 1, "failed": 0,
    }
    assert job["rows"][0]["data"] == {"Name": "Sara", "Acc Number": "••••••••9012", "Amount": 75.5}

    history = client.get(f"/jobs/{job_id}/rows/2/history", headers=headers()).json()
    assert [h["status"] for h in history] == ["IN_QUEUE", "IN_PROGRESS", "COMPLETED"]
    assert [j["job_id"] for j in client.get("/jobs", headers=headers()).json()] == [job_id]


def test_unknown_job():
    assert client.get("/jobs/nope", headers=headers()).status_code == 404
