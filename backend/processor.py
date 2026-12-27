"""Reads a workbook, validates each row and adds the result columns."""

from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook

from validator import ACCOUNT_COLUMN, AMOUNT_COLUMN, FAILED, SUCCESSFUL, is_empty, validate_row

STATUS_COLUMN = "Status"
MESSAGE_COLUMN = "Status Message"
RESULT_COLUMNS = (STATUS_COLUMN, MESSAGE_COLUMN)


def _find_columns(sheet):
    """Map column name -> column index from the header row (row 1)."""
    known = {n.lower(): n for n in (ACCOUNT_COLUMN, AMOUNT_COLUMN, *RESULT_COLUMNS)}
    columns = {}
    for cell in sheet[1]:
        if is_empty(cell.value):
            continue
        name = str(cell.value).strip()
        name = known.get(name.lower(), name)
        if name in columns:
            raise ValueError(f"Duplicate column: {name}")
        columns[name] = cell.column

    missing = [n for n in (ACCOUNT_COLUMN, AMOUNT_COLUMN) if n not in columns]
    if missing:
        raise ValueError(f"Missing required column(s): {', '.join(missing)}")
    return columns


def _load(content, **options):
    try:
        return load_workbook(BytesIO(content), **options)
    except (BadZipFile, KeyError) as error:
        raise ValueError("The file is not a valid .xlsx workbook") from error


def output_name(filename):
    """sample.xlsx -> sample_processed.xlsx"""
    path = Path(filename)
    if path.suffix.lower() != ".xlsx":
        raise ValueError(f"Expected an .xlsx file, got: {path.name}")
    return f"{path.stem}_processed.xlsx"


def process_bytes(content, mask=None):
    """Process the first sheet of an .xlsx given as bytes.

    With `mask`, the account numbers in the output file are masked, and other
    sheets are left out because they could contain them too.

    Returns (processed .xlsx bytes, counts, rows):
    - counts: {"Successful": n, "Failed": n}
    - rows: one dict per processed row, with the same values as the output file
    """
    workbook = _load(content)
    sheet = workbook.worksheets[0]
    # Second copy, to validate the results of formulas and not their text.
    values = _load(content, data_only=True).worksheets[0]

    columns = _find_columns(values)
    next_column = values.max_column + 1
    for name in RESULT_COLUMNS:
        if name not in columns:
            columns[name] = next_column
            sheet.cell(1, next_column, name)
            next_column += 1
    data_columns = {n: c for n, c in columns.items() if n not in RESULT_COLUMNS}

    rows = []
    counts = {SUCCESSFUL: 0, FAILED: 0}
    for row_number in range(2, values.max_row + 1):
        row = {n: values.cell(row_number, c).value for n, c in data_columns.items()}
        if all(is_empty(v) for v in row.values()):
            continue  # completely blank row
        status, message = validate_row(row)
        sheet.cell(row_number, columns[STATUS_COLUMN]).value = status
        sheet.cell(row_number, columns[MESSAGE_COLUMN]).value = message
        if mask and not is_empty(row[ACCOUNT_COLUMN]):
            sheet.cell(row_number, columns[ACCOUNT_COLUMN]).value = mask(row[ACCOUNT_COLUMN])
        counts[status] += 1
        rows.append({
            "row_number": row_number,
            "data": row,
            "status": status,
            "status_message": message,
        })

    if mask:
        for other in workbook.worksheets[1:]:
            workbook.remove(other)
    result = BytesIO()
    workbook.save(result)
    return result.getvalue(), counts, rows


def process_file(input_path, output_dir="output"):
    """Write <name>_processed.xlsx to output_dir. Returns (output path, counts)."""
    input_path = Path(input_path)
    output_path = Path(output_dir) / output_name(input_path)
    content, counts, _ = process_bytes(input_path.read_bytes())

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(content)
    return output_path, counts
