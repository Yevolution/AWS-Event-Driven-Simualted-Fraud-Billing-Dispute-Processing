"""AES-256 encryption of dispute data, before it is saved in DynamoDB.

This is "envelope encryption":
- KMS holds a master key that never leaves AWS.
- Each job gets its own AES-256 key, which encrypts that job's rows.
- The job's key is itself encrypted by KMS and stored with the job.

To read a row you therefore need the table AND permission to use the KMS key.
"""

import json
import os
from functools import lru_cache

import boto3
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12


@lru_cache
def _kms():
    return boto3.client("kms")


def new_job_key(job_id):
    """Returns (key, encrypted key). Only the encrypted one may be stored."""
    response = _kms().generate_data_key(
        KeyId=os.environ["KMS_KEY_ID"],
        KeySpec="AES_256",
        EncryptionContext={"job_id": job_id},
    )
    return response["Plaintext"], response["CiphertextBlob"]


def open_job_key(job_id, encrypted_key):
    """Asks KMS for the job's key. Refused without kms:Decrypt permission."""
    response = _kms().decrypt(
        CiphertextBlob=encrypted_key, EncryptionContext={"job_id": job_id}
    )
    return response["Plaintext"]


def encrypt_row(key, job_id, row_number, data):
    nonce = os.urandom(NONCE_BYTES)  # must be different every time
    text = json.dumps(data, default=str).encode()
    return nonce + AESGCM(key).encrypt(nonce, text, _label(job_id, row_number))


def decrypt_row(key, job_id, row_number, encrypted):
    """Fails if the data was changed, or copied from another row."""
    nonce, text = encrypted[:NONCE_BYTES], encrypted[NONCE_BYTES:]
    return json.loads(AESGCM(key).decrypt(nonce, text, _label(job_id, row_number)))


def _label(job_id, row_number):
    return f"{job_id}/{row_number}".encode()


def mask(value):
    """123456789012 -> ••••••••9012"""
    text = str(value)
    return "•" * max(len(text) - 4, 4) + text[-4:]
