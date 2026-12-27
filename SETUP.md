# Setup

Do the parts in order. Most end with a check, so you know it works before going on.
Create everything in the **same region** as your bucket, and use made-up data only.

**Names must match exactly.** You will need: region, account ID (12 digits), bucket name.

## Part 0: Check that you are not the root user

```powershell
aws sts get-caller-identity
```

If the `Arn` ends in `:root`, create an admin user first, because root cannot switch to the test
roles in part 9. IAM console > **Users** > **Create user**: allow console access, attach
`AdministratorAccess`. Sign out, sign in as that user with MFA, and run `aws login` again.

If it ends in anything else, go on to part 1.

## Part 1: Encryption key (KMS)

1. KMS console > **Create key** > **Symmetric**, **Encrypt and decrypt**. Alias: `fraud-dev-data`
2. Skip the key administrators and key users steps, and finish
3. Open the key and copy its **ARN**
4. **Key rotation** tab: turn on automatic rotation

A KMS key costs about $1 a month.

Create the permission files. In the `dispute-demo` folder, on one line, with your own values:

```powershell
python aws/fill_policies.py --region us-east-1 --account 123456789012 --bucket YOUR-BUCKET --key-arn YOUR-KEY-ARN
```

**Check:** the folder `aws/filled` has five files.

## Part 2: Bucket (S3)

Open your existing bucket:

1. Delete the old test files in `input` and `output`. They were saved before your key was in place, and
   turning on versioning first would keep hidden copies
2. **Properties** > **Default encryption** > **Edit**: **SSE-KMS**, your key `fraud-dev-data`, Bucket Key enabled
3. **Properties** > **Bucket Versioning**: enable
4. **Permissions** > **Block public access**: all on (the default)
5. **Permissions** > **Bucket policy**: paste `aws/filled/bucket-policy.json` (refuses anything but HTTPS,
   and lets only Lambda 1 open submitted files)
6. **Permissions** > **CORS**, so the page can upload:

```json
[
  {
    "AllowedOrigins": ["http://localhost:5173"],
    "AllowedMethods": ["POST"],
    "AllowedHeaders": ["*"]
  }
]
```

## Part 3: Table (DynamoDB)

**Create table**, with the default settings:

- Table name `fraud-dev-disputes`
- Partition key `job_id` (String), sort key `record` (String)

Open the table, **Indexes** > **Global secondary indexes** > **Create index**. The name needs a hyphen,
and an index cannot be renamed later:

- Partition key `record` (String), sort key `created_at` (String)
- Index name `recent-jobs`, projected attributes **All**

**Backups** > turn on **point-in-time recovery**.

**Check:** the table and the index are **Active**.

## Part 4: Queues (SQS)

1. **Create queue** > **Standard**, name `fraud-dev-disputes-failed`
2. **Create queue** > **Standard**, name `fraud-dev-disputes`
   - Visibility timeout: **3 minutes**
   - Dead-letter queue: **Enabled**, choose `fraud-dev-disputes-failed`, maximum receives **10**
3. Leave server-side encryption on for both. Copy the **URL** of `fraud-dev-disputes`

## Part 5: Lambda 1, validation

Create its role first, so that AWS does not attach a broad one such as `PowerUserAccess`. IAM > **Roles** >
**Create role** > **AWS service** > **Lambda**, tick `AWSLambdaBasicExecutionRole`, name
`fraud-dev-validate-role`. Then **Add permissions** > **Create inline policy** > **JSON**, and paste
`aws/filled/lambda-validate.json`.

Create the code package, in the `backend` folder:

```powershell
python build_lambda.py
```

1. Lambda console > **Create function** > **Event function**: name `fraud-dev-validate`, runtime
   **Python 3.13**, architecture **x86_64**
2. **Code** > **Upload from** > **.zip file** > `backend\lambda.zip`
3. **Code** > **Runtime settings** > **Edit**, handler: `validate_handler.lambda_handler`
4. **Configuration** > **General configuration**: memory **512 MB**, timeout **5 min**
5. **Configuration** > **Environment variables**:

| Name | Value |
|---|---|
| `TABLE_NAME` | `fraud-dev-disputes` |
| `QUEUE_URL` | the URL from part 4 |
| `KMS_KEY_ID` | the key ARN from part 1 |

6. **Configuration** > **Permissions**: check that the role is `fraud-dev-validate-role`
7. **Add trigger** > **S3** > your bucket, **All object create events**
   - Prefix `input/` (important: without it, saving to `output/` could start Lambda again, forever)
   - Suffix `.xlsx`

**Check:** in S3, create the folder `input/test1/` and upload `demo-disputes.xlsx` into it. Soon after:

- `output/test1/` has an `.xlsx` and a `.json`, with masked account numbers
- `fraud-dev-disputes` has 9 `ROW` records, 2 with `validation_status` `FAILED`. Their `data` is unreadable,
  because it is encrypted. The `HISTORY` records show each status change
- the queue has 7 messages available

If not, look in **Monitor** > **View CloudWatch logs**.

## Part 6: Lambda 2, processing

Create the role `fraud-dev-process-role` in the same way, with `aws/filled/lambda-process.json`.

1. **Create function** > **Event function**: name `fraud-dev-process`, **Python 3.13**, **x86_64**
2. Upload the same `lambda.zip`. Handler: `process_handler.lambda_handler`
3. Memory **256 MB**, timeout **30 sec** (must stay below the 60 seconds in `jobs.CLAIM_SECONDS`)
4. Environment variables: `TABLE_NAME` and `QUEUE_URL`, as above
5. Check that the role is `fraud-dev-process-role`. With the wrong role, the next step is refused
6. Last, because it starts working at once: **Add trigger** > **SQS** > `fraud-dev-disputes`: batch size **1**, maximum concurrency **3**,
   **Report batch item failures** on

**Check:** of the 7 waiting disputes, 5 get the `processing_status` `COMPLETED` and 2 `FAILED`: one `BUSINESS`, and one
`SYSTEM` after 3 attempts.

## Part 7: Sign-in (Cognito)

1. **Create user pool**: application type **Single-page application (SPA)**, name `fraud-dev-web`
   - Sign-in identifiers: **Username**. Required attributes: **email**
   - Self-registration: **off**, so nobody can create their own account
   - Return URL: `http://localhost:5173`
2. App client > **Login pages** > **Edit**: add `http://localhost:5173` to the allowed sign-out URLs,
   and check that the scopes include **OpenID**
3. **Groups**: create `Software_Engineer`, `Fraud_Analyst` and `General_Employee`
4. **Users**: create one test user for each group, such as `engineer`, `analyst` and `employee`
5. Note the **User pool ID**, the app **Client ID**, and the **Domain** (under **Branding** > **Domain**)

## Part 8: Run the API and the page

**Terminal 1, the API.** In `backend`, copy `.env.example` to `.env` and fill it in. Then:

```powershell
aws login
```

```powershell
docker compose up --build
```

**Terminal 2, the page.** Install [Node.js](https://nodejs.org) (LTS). In `web`, copy `.env.example`
to `.env.local` and fill it in. Then (`npm.cmd` avoids the "running scripts is disabled" error):

```powershell
npm.cmd install
```

```powershell
npm.cmd run dev
```

**Check:** open http://localhost:5173 (not `127.0.0.1`, which Cognito would refuse).

- `analyst` can submit `demo-disputes.xlsx` and watch it finish: 9 total transactions,
  2 failed validation, 2 failed processing, 0 in progress, 5 completed
- `engineer` and `employee` can sign in, but get **No access**

## Part 9: Access inside AWS (IAM roles)

The groups in part 7 control the **web page**. These roles control access to **AWS itself**.

IAM console > **Roles** > **Create role** > **AWS account** > **This account**. Create three:

| Role | Inline policy | Can do in AWS |
|---|---|---|
| `Software_Engineer` | `aws/filled/Software_Engineer.json` | Work on the Lambdas, see logs, queues, the table and file names. Cannot decrypt customer data |
| `Fraud_Analyst` | `aws/filled/Fraud_Analyst.json` | See the queues and how many messages are waiting |
| `General_Employee` | none | Nothing |

To test one: account menu (top right) > **Switch role**, and enter the account ID and role name.

**Check:**

| Try this | `Software_Engineer` | `Fraud_Analyst` | `General_Employee` |
|---|---|---|---|
| Open the queue `fraud-dev-disputes` | Yes | Yes | Denied |
| Open the table `fraud-dev-disputes` | Yes, `data` is encrypted | Denied | Denied |
| Open a file in S3 | Denied, can only see file names | Denied | Denied |

## Cleaning up

Delete the Lambdas, queues, table, user pool and the three roles, and empty the bucket. Schedule the
KMS key for deletion **last**: once it is gone, everything encrypted with it is unreadable for good.
