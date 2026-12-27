# AWS Event Driven Architecture Billing Dispute System

https://www.youtube.com/watch?v=eQ_s2QaifH4

A learning project with made-up data. A fraud analyst submits an Excel file of disputes. Each row is
validated, queued and processed, and the analyst follows the progress on a web page.

**The final processing step is simulated.** `backend/dispute_system.py` stands in for a real system
such as Salesforce.

## Architecture

![Architecture](docs/architecture.png)

The web page and API run locally. Everything else runs on AWS. An editable version is in
`docs/architecture.drawio` (open it at [app.diagrams.net](https://app.diagrams.net)).

## Flow

1. The analyst signs in through Cognito.
2. **Submit:** the API checks the role, creates a job, and returns an upload link that lasts 5 minutes.
3. The page sends the file straight to S3, which starts **Lambda 1**.
4. **Lambda 1** validates every row, encrypts it and saves it. Rows that passed go to the queue.
5. The queue starts **Lambda 2** once for each dispute. It processes the dispute and saves the result.
6. The page asks the API for the status every 3 seconds until the job is finished.

### Validation rules (`backend/validator.py`)

- No column is empty
- `Acc Number` is exactly 12 digits
- `Amount` is a number, with no more than 2 decimals, and larger than 50

## Data: one DynamoDB table

`fraud-dev-disputes` has partition key `job_id` and sort key `record`. It holds three kinds of record:

| `record` | What it is |
|---|---|
| `JOB` | The uploaded file: name, who submitted it, status, and the job's encrypted key |
| `ROW#0000002` | One dispute (Excel row 2) and its current status |
| `HISTORY#0000002#<time>...` | One status change of that dispute |

Columns of a dispute:

| Column | Values |
|---|---|
| `data` | The spreadsheet row, encrypted |
| `validation_status` | `PASSED`, `FAILED` |
| `processing_status` | `NOT_PROCESSED`, `IN_QUEUE`, `IN_PROGRESS`, `COMPLETED`, `FAILED` |
| `error_type` | `BUSINESS`, `SYSTEM`, or empty |
| `error_reason` | The message for the analyst, or empty |
| `attempts` | How many times processing was tried |

| What happened | Validation | Processing | Error type | Retried? |
|---|---|---|---|---|
| Broke a validation rule | `FAILED` | `NOT_PROCESSED` | `BUSINESS` | No |
| Processed | `PASSED` | `COMPLETED` | | |
| Refused by the dispute system | `PASSED` | `FAILED` | `BUSINESS` | No |
| Dispute system unavailable | `PASSED` | `FAILED` | `SYSTEM` | Yes, 3 tries in total |

The index `recent-jobs` lists the newest jobs.

## Files

| File | What it does |
|---|---|
| `backend/validate_handler.py` | **Lambda 1** |
| `backend/process_handler.py` | **Lambda 2** |
| `backend/validator.py` | The validation rules |
| `backend/processor.py` | Reads the Excel file and writes the result file |
| `backend/jobs.py` | Everything stored in DynamoDB |
| `backend/encryption.py` | AES-256 encryption, and masking of account numbers |
| `backend/dispute_system.py` | **Simulated** dispute system |
| `backend/api.py`, `auth.py` | The API, and the check of the sign-in and role |
| `backend/build_lambda.py` | Creates `lambda.zip`, used by both Lambdas |
| `backend/Dockerfile`, `compose.yaml` | Run the API in Docker |
| `backend/tests/` | Tests |
| `web/src/` | The web page |
| `aws/policies/`, `fill_policies.py` | The permissions of each role |
| `docs/` | The architecture diagram |
| `demo-disputes.xlsx` | 9 made-up disputes that show every outcome |

## API

Every request needs a Cognito sign-in with the `Fraud_Analyst` role: 401 if not signed in, 403 if the
role is wrong.

| Request | Returns |
|---|---|
| `POST /jobs` | A new job ID and an upload link |
| `GET /jobs` | The team's 20 most recent jobs |
| `GET /jobs/{job_id}` | Status, counts and every dispute, with masked account numbers |
| `GET /jobs/{job_id}/rows/{row}/history` | Every status change of one dispute |

## Who can do what

| | Web page | Inside AWS |
|---|---|---|
| `Fraud_Analyst` | Submit files, see results | See the status of the queues |
| `Software_Engineer` | No access | Lambdas, logs, queues, the table and S3 file names. Cannot decrypt customer data |
| `General_Employee` | No access | Nothing |

The web page uses Cognito **groups**. AWS uses IAM **roles** with the same names. They are separate.

## Security

- **Stored data:** each row is encrypted with AES-256 before it is saved, using a key per job that is
  protected by KMS. Files in S3 are encrypted with the same KMS key
- **Moving data:** HTTPS for everything that leaves the computer
- **Account numbers:** masked on the page and in the output files. The queue and logs hold no customer data
- **Access:** each Lambda and role has only the permissions it needs. Only Lambda 1 can open submitted files
- **Queue messages delivered twice:** a dispute has to be claimed before it is processed, so a repeated
  message does not process it again
- **History:** the code adds an entry for every status change, and never edits one

## Setup and tests

Setup, step by step: [SETUP.md](SETUP.md).

The tests use simulated AWS services, so they need no account:

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

## Known gaps

This is designed with audit requirements in mind, but it is not audit-ready.

- **Duplicates:** there is no check for disputes that were already processed, so submitting the same file
  twice processes it twice. A real system could match on account number, amount and date
- **History:** it shares a table with the disputes, so permissions alone do not stop a Lambda from changing it
- **Deadlines:** the time limits for investigating disputes are not tracked
- **Viewing:** there is a record of who submitted a job, but not of who viewed it
- **Operations:** no alerts, approval step, retention rules, recovery test or load test
- **Infrastructure:** set up by hand in the console. Terraform would make it repeatable across DEV, QA and PROD
- **Releases:** an engineer who can change Lambda code could make it reveal data. A real system would only
  release reviewed code, through a pipeline
- **Hosting:** the page and API run on a developer's computer, with that person's AWS access
