"""CSV downloads for staff: the report pages and the import error report."""

import csv
from collections.abc import Iterable, Sequence

from django.http import HttpResponse

# Spreadsheet programs (Excel, LibreOffice, Google Sheets) run a cell that starts with one of
# these as a formula. Product names, SKUs and error messages can come from an imported file,
# so a value such as =HYPERLINK(...) must stay text ("CSV injection", OWASP).
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value):
    """``value`` as it should be written to a CSV cell: text that a spreadsheet would read as a
    formula gets a leading apostrophe, which makes it plain text. Numbers and dates are kept."""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def csv_download(filename: str, header: Sequence[str], rows: Iterable[Sequence]) -> HttpResponse:
    """A CSV file download: UTF-8 with a byte-order mark (so Excel reads it as UTF-8), the
    header row, then ``rows`` with every cell passed through ``safe_cell``."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(header)
    writer.writerows([safe_cell(value) for value in row] for row in rows)
    return response
