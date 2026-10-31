from decimal import Decimal

import pytest
from pydantic import ValidationError

from apps.catalog.schemas import ProductQuery, ProductSort


def test_everything_is_optional():
    query = ProductQuery()

    assert (query.text, query.category_id, query.sort) == ("", None, None)


def test_text_is_stripped():
    assert ProductQuery(text="  green tea ").text == "green tea"


@pytest.mark.parametrize(
    "fields",
    [
        {"min_price": Decimal("-1")},
        {"max_price": Decimal("1.234")},  # more precision than a price has
        {"min_price": Decimal("20"), "max_price": Decimal("10")},
        {"sort": "cheapest"},
        {"text": "x" * 201},
    ],
)
def test_invalid_queries_are_rejected(fields):
    with pytest.raises(ValidationError):
        ProductQuery(**fields)


def test_sort_values_are_the_url_values():
    assert ProductQuery(sort="-price").sort is ProductSort.PRICE_DESC
