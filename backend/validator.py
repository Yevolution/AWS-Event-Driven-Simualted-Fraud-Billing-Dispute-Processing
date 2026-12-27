"""Row validation rules. No file handling here, so an API can reuse this as is."""

import math
import re

ACCOUNT_COLUMN = "Acc Number"
AMOUNT_COLUMN = "Amount"
ACCOUNT_DIGITS = 12
MIN_AMOUNT = 50  # the amount must be strictly larger than this

SUCCESSFUL = "Successful"
FAILED = "Failed"


def is_empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


def is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def check_account(value):
    """Return an error message, or None if the account number is valid."""
    # Excel may store the account number as a number instead of text.
    if is_number(value) and value == int(value):
        value = int(value)
    if not re.fullmatch(rf"[0-9]{{{ACCOUNT_DIGITS}}}", str(value).strip()):
        return f"{ACCOUNT_COLUMN} must be exactly {ACCOUNT_DIGITS} digits"
    return None


def check_amount(value):
    """Return an error message, or None if the amount is valid."""
    if not is_number(value):
        return f"{AMOUNT_COLUMN} must be a number"
    # Excel stores 75.50 as 75.5 and 100.00 as 100, so trailing zeros cannot be
    # checked. What can be checked is that there are no more than 2 decimals.
    if not math.isclose(value, round(value, 2), rel_tol=0, abs_tol=1e-9):
        return f"{AMOUNT_COLUMN} must have no more than 2 decimal places"
    if value <= MIN_AMOUNT:
        return f"{AMOUNT_COLUMN} must be larger than {MIN_AMOUNT}"
    return None


def validate_row(row):
    """Validate a {column name: value} dict and return (status, message)."""
    errors = [f"{name} is empty" for name, value in row.items() if is_empty(value)]

    for column, check in ((ACCOUNT_COLUMN, check_account), (AMOUNT_COLUMN, check_amount)):
        if not is_empty(row[column]):
            error = check(row[column])
            if error:
                errors.append(error)

    if errors:
        return FAILED, "; ".join(errors)
    return SUCCESSFUL, "All validations passed"
