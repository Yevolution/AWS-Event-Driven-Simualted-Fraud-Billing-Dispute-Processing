"""SIMULATED dispute application. Replace with real calls, such as Salesforce.

To demonstrate each outcome, the result depends on the account number:
    ends in 0000   business error, not retried
    ends in 9999   system error, retried
    anything else  success
"""

import os
import time

from validator import ACCOUNT_COLUMN


class BusinessError(Exception):
    """The application refused the dispute. Retrying will not help."""


class SystemUnavailable(Exception):
    """The application could not be reached. Retrying may help."""


def resolve_dispute(reference, data):
    """`reference` identifies the dispute, so a real system can refuse duplicates."""
    time.sleep(float(os.environ.get("PROCESS_SECONDS", "3")))
    account = str(data[ACCOUNT_COLUMN])
    if account.endswith("0000"):
        raise BusinessError("Account is closed")
    if account.endswith("9999"):
        raise SystemUnavailable("Dispute system timed out")
