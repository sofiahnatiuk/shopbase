"""CSV downloads: cells a spreadsheet would run as formulas are written as plain text."""

import csv
import io
from datetime import date
from decimal import Decimal

import pytest

from apps.common.downloads import csv_download, safe_cell


@pytest.mark.parametrize(
    "value",
    ['=HYPERLINK("http://evil.example","Click")', "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=1"],
)
def test_text_that_would_run_as_a_formula_is_made_plain_text(value):
    assert safe_cell(value) == "'" + value


@pytest.mark.parametrize(
    "value", ["Earl Grey", "SKU-1", "", Decimal("-5.00"), 3, date(2026, 1, 1), None]
)
def test_ordinary_values_and_non_text_are_kept(value):
    assert safe_cell(value) == value


def test_csv_download_writes_the_bom_header_and_safe_rows():
    response = csv_download(
        "top.csv", ["sku", "name", "revenue"], [("TEA", "=1+1", Decimal("-3.50"))]
    )

    assert response["Content-Disposition"] == 'attachment; filename="top.csv"'
    text = response.content.decode("utf-8")
    assert text.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(text.removeprefix("\ufeff"))))
    assert rows == [["sku", "name", "revenue"], ["TEA", "'=1+1", "-3.50"]]
