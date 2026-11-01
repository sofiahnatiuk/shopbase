"""Reading import files one row at a time.

Both readers are generators: they hand out one ``RawRow`` per line as it is read, so a large
file never has to be in memory at once, and the importer can stop at any row. Problems that
affect a single line (wrong number of cells, broken JSON) are reported on that row; problems
with the whole file (missing ``sku`` column, unknown columns, not UTF-8) raise
``ImportFileError``.
"""

import csv
import io
import json
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from apps.common.exceptions import ShopBaseError

COLUMNS = ("sku", "name", "description", "price", "category", "is_active", "on_hand")


class ImportFileError(ShopBaseError):
    """The file as a whole cannot be imported."""


@dataclass(frozen=True)
class RawRow:
    """One row as read from the file: line number and data, or why it could not be read."""

    line: int  # line number in the file, as people count (header is line 1 in CSV)
    data: dict | None
    problem: str = ""


def _check_columns(columns) -> None:
    unknown = sorted(set(columns) - set(COLUMNS))
    if unknown:
        raise ImportFileError(
            f"Unknown column(s): {', '.join(unknown)}. Allowed: {', '.join(COLUMNS)}."
        )
    if len(set(columns)) != len(columns):
        raise ImportFileError("A column appears more than once.")


def _text(binary) -> io.TextIOWrapper:
    # utf-8-sig also removes the byte-order mark that Excel puts at the start of CSV files.
    return io.TextIOWrapper(binary, encoding="utf-8-sig", newline="")


def _decode_errors_as_file_errors(rows: Iterator[RawRow]) -> Iterator[RawRow]:
    try:
        yield from rows
    except UnicodeDecodeError:
        raise ImportFileError(
            "The file is not UTF-8 text. Save it as UTF-8 and try again."
        ) from None


def read_csv(binary) -> Iterator[RawRow]:
    """Read a UTF-8 CSV file row by row (a generator, so large files are never loaded at once)."""
    return _decode_errors_as_file_errors(_csv_rows(_text(binary)))


def _csv_rows(text) -> Iterator[RawRow]:
    # Comma or semicolon (Excel with a Ukrainian or other European locale uses ";").
    sample = text.read(4096)
    text.seek(0)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(text, dialect)

    header = next(reader, None)  # the first row names the columns
    if header is None:
        raise ImportFileError("The file is empty.")
    columns = [name.strip().lower() for name in header]
    if "sku" not in columns:
        raise ImportFileError("The header must contain a 'sku' column.")
    _check_columns(columns)

    for line, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue  # blank line
        if len(cells) != len(columns):
            yield RawRow(line, None, f"expected {len(columns)} cells, found {len(cells)}")
            continue
        yield RawRow(line, dict(zip(columns, cells, strict=True)))


def read_jsonl(binary) -> Iterator[RawRow]:
    """Read a JSON Lines file (one JSON object per line) row by row, as a generator."""
    return _decode_errors_as_file_errors(_jsonl_rows(_text(binary)))


def _jsonl_rows(text) -> Iterator[RawRow]:
    for line, raw in enumerate(text, start=1):
        if not raw.strip():
            continue
        try:
            # parse_float=Decimal: "19.99" becomes Decimal("19.99"), never the float
            # 19.989999... (money is never a float, D6).
            data = json.loads(raw, parse_float=Decimal)
        except json.JSONDecodeError as error:
            yield RawRow(line, None, f"not valid JSON ({error.msg})")
            continue
        if not isinstance(data, dict):
            yield RawRow(line, None, "each line must be one JSON object")
            continue
        unknown = sorted(set(data) - set(COLUMNS))
        if unknown:
            yield RawRow(line, None, f"unknown field(s): {', '.join(unknown)}")
            continue
        yield RawRow(line, data)


READERS = {"csv": read_csv, "jsonl": read_jsonl}
