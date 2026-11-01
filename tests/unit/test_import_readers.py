"""Import file readers and the row schema. No database."""

import io
import re
from decimal import Decimal

import pytest
from pydantic import ValidationError

from apps.imports.exceptions import ImportFileError
from apps.imports.readers import read_csv, read_jsonl
from apps.imports.schemas import ProductRow


def rows(reader, text, encoding="utf-8"):
    return list(reader(io.BytesIO(text.encode(encoding))))


# --- CSV ---------------------------------------------------------------------------


def test_csv_rows_carry_their_line_numbers_and_skip_blank_lines():
    found = rows(read_csv, "sku,name\nTEA-1,Green tea\n\n   \nTEA-2,Black tea\n")

    assert [(row.line, row.data) for row in found] == [
        (2, {"sku": "TEA-1", "name": "Green tea"}),
        (5, {"sku": "TEA-2", "name": "Black tea"}),
    ]


def test_excel_byte_order_mark_and_semicolons_are_understood():
    text = "\ufeffSKU;Name;Price\nTEA-1;Зелений чай;12.50\n"

    assert rows(read_csv, text)[0].data == {"sku": "TEA-1", "name": "Зелений чай", "price": "12.50"}


def test_quoted_cells_may_contain_commas_and_line_breaks():
    found = rows(read_csv, 'sku,description\nTEA-1,"Fresh, green\nand light"\n')

    assert found[0].data["description"] == "Fresh, green\nand light"


def test_a_row_with_the_wrong_number_of_cells_is_reported_on_its_line():
    found = rows(read_csv, "sku,name,price\nTEA-1,Tea\nTEA-2,Mug,3.00\n")

    assert (found[0].line, found[0].data, found[0].problem) == (
        2,
        None,
        "expected 3 cells, found 2",
    )
    assert found[1].data == {"sku": "TEA-2", "name": "Mug", "price": "3.00"}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "empty"),
        ("name,price\nTea,1.00\n", "'sku' column"),
        ("sku,colour\nTEA-1,green\n", "Unknown column(s): colour"),
        ("sku,name,name\nTEA-1,a,b\n", "more than once"),
    ],
)
def test_file_level_problems_stop_the_file(text, message):
    with pytest.raises(ImportFileError, match=re.escape(message)):
        rows(read_csv, text)


def test_a_file_that_is_not_utf8_is_refused():
    with pytest.raises(ImportFileError, match="not UTF-8"):
        rows(read_csv, "sku,name\nTEA-1,Café noir\n", encoding="latin-1")


def test_rows_are_read_lazily_one_at_a_time():
    """A generator: nothing beyond the header is read until the next row is asked for."""
    reader = read_csv(io.BytesIO(b"sku\nA\nB\nC\n"))

    assert next(reader).data == {"sku": "A"}
    assert next(reader).data == {"sku": "B"}


# --- JSON Lines --------------------------------------------------------------------


def test_jsonl_numbers_become_exact_decimals():
    found = rows(read_jsonl, '{"sku": "TEA-1", "price": 19.99, "on_hand": 5}\n')

    assert found[0].data == {"sku": "TEA-1", "price": Decimal("19.99"), "on_hand": 5}
    assert isinstance(found[0].data["price"], Decimal)


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ('{"sku": "TEA-1", ', "not valid JSON"),
        ('["TEA-1"]', "one JSON object"),
        ('{"sku": "TEA-1", "colour": "green"}', "unknown field(s): colour"),
    ],
)
def test_jsonl_line_problems_are_reported_on_their_line(line, problem):
    found = rows(read_jsonl, f'{{"sku": "OK"}}\n{line}\n')

    assert found[0].data == {"sku": "OK"}
    assert (found[1].line, found[1].data) == (2, None)
    assert problem in found[1].problem


# --- the row schema ----------------------------------------------------------------


def test_empty_cells_mean_unchanged():
    row = ProductRow(sku=" TEA-1 ", name="", price="  ", is_active="")

    assert (row.sku, row.name, row.price, row.is_active) == ("TEA-1", None, None, None)


@pytest.mark.parametrize("value", ["yes", "1", "true", "on"])
def test_spreadsheet_booleans(value):
    assert ProductRow(sku="X", is_active=value).is_active is True


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("price", "12,50", "use a dot"),
        ("price", 12.5, "written exactly"),
        ("price", "0", "greater than 0"),
        ("price", "1.234", "decimal places"),
        ("on_hand", "-1", "greater than or equal to 0"),
        ("on_hand", "ten", "valid integer"),
        ("sku", "", "at least 1 character"),
    ],
)
def test_invalid_values_explain_themselves(field, value, message):
    with pytest.raises(ValidationError, match=message):
        ProductRow(**{"sku": "X", field: value})


def test_unknown_fields_are_refused():
    with pytest.raises(ValidationError):
        ProductRow(sku="X", colour="green")


def test_row_becomes_an_upsert_command():
    command = ProductRow(sku="tea-1", price="9.90", category="tea").to_command()

    assert (command.sku, command.price, command.category_slug) == ("tea-1", Decimal("9.90"), "tea")
