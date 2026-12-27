"""Fills your own values into the policies, ready to paste into the AWS console.

python aws/fill_policies.py --region us-east-1 --account 123456789012 --bucket my-bucket --key-arn arn:aws:kms:...
"""

import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
for name in ("region", "account", "bucket", "key-arn"):
    parser.add_argument(f"--{name}", required=True)
args = parser.parse_args()

here = Path(__file__).resolve().parent
(here / "filled").mkdir(exist_ok=True)
for source in sorted((here / "policies").glob("*.json")):
    text = source.read_text()
    for placeholder, value in {
        "<KEY_ARN>": args.key_arn, "<REGION>": args.region,
        "<ACCOUNT>": args.account, "<BUCKET>": args.bucket,
    }.items():
        text = text.replace(placeholder, value)
    (here / "filled" / source.name).write_text(text)
    print(f"aws/filled/{source.name}")
