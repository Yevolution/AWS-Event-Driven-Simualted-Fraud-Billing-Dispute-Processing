"""The API behind the web page. Run with: python -m uvicorn api:app --reload"""

import logging
import os
from collections import Counter
from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import jobs
from auth import require_analyst
from encryption import mask
from validator import ACCOUNT_COLUMN

load_dotenv(Path(__file__).resolve().parent / ".env")

MAX_FILE_BYTES = 10 * 1024 * 1024
UPLOAD_LINK_SECONDS = 300

logger = logging.getLogger("uvicorn.error")
app = FastAPI(title="Dispute processing")


@app.exception_handler(ClientError)
@app.exception_handler(BotoCoreError)
def aws_error(request: Request, error: Exception):
    logger.error("AWS request failed: %s", error)
    return JSONResponse({"detail": "AWS request failed. See the API log."}, status_code=502)


@lru_cache
def _s3():
    return boto3.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))


class NewJob(BaseModel):
    # A plain .xlsx file name, without folders
    filename: str = Field(pattern=r'(?i)^[^/\\:\x00]+\.xlsx$', max_length=200, examples=["disputes.xlsx"])


@app.post("/jobs", status_code=201)
def create_job(new_job: NewJob, user: str = Depends(require_analyst)):
    """Creates a job and a short-lived link to upload its file straight to S3."""
    job = jobs.create_job(new_job.filename, submitted_by=user)
    upload = _s3().generate_presigned_post(
        Bucket=os.environ["S3_BUCKET"],
        Key=f"input/{job['job_id']}/{new_job.filename}",
        Conditions=[["content-length-range", 1, MAX_FILE_BYTES]],
        ExpiresIn=UPLOAD_LINK_SECONDS,
    )
    return {"job_id": job["job_id"], "upload": upload}


@app.get("/jobs")
def list_jobs(user: str = Depends(require_analyst)):
    """The most recent jobs of the whole team."""
    fields = ("job_id", "filename", "submitted_by", "created_at")
    return [{field: job[field] for field in fields} for job in jobs.recent_jobs()]


@app.get("/jobs/{job_id}")
def get_job(job_id: str, user: str = Depends(require_analyst)):
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    rows = jobs.get_rows(job_id)
    key = jobs.job_key(job_id) if rows else None
    statuses = Counter(
        r["processing_status"] for r in rows if r["validation_status"] == jobs.PASSED
    )
    passed = statuses.total()

    status = job["status"]
    if status == "VALIDATED":
        unfinished = statuses[jobs.IN_QUEUE] + statuses[jobs.IN_PROGRESS]
        status = "PROCESSING" if unfinished else "FINISHED"

    return {
        "job_id": job_id,
        "filename": job["filename"],
        "submitted_by": job["submitted_by"],
        "created_at": job["created_at"],
        "status": status,
        "error": job.get("error", ""),
        "validation": {"total": len(rows), "passed": passed, "failed": len(rows) - passed},
        "processing": {
            "total": passed,
            "in_queue": statuses[jobs.IN_QUEUE],
            "in_progress": statuses[jobs.IN_PROGRESS],
            "completed": statuses[jobs.COMPLETED],
            "failed": statuses[jobs.FAILED],
        },
        "rows": [
            {
                "row_number": r["row_number"],
                "data": _masked(jobs.row_data(r, key)),
                "validation_status": r["validation_status"],
                "processing_status": r["processing_status"],
                "error_type": r["error_type"],
                "error_reason": r["error_reason"],
                "attempts": r["attempts"],
            }
            for r in rows
        ],
    }


@app.get("/jobs/{job_id}/rows/{row_number}/history")
def get_history(job_id: str, row_number: int, user: str = Depends(require_analyst)):
    """Every status change of one dispute, oldest first."""
    fields = ("at", "status", "actor", "details")
    return [{f: e[f] for f in fields} for e in jobs.get_history(job_id, row_number)]


def _masked(data):
    """The full account number never leaves the API."""
    account = data.get(ACCOUNT_COLUMN)
    return {**data, ACCOUNT_COLUMN: mask(account)} if account else data
