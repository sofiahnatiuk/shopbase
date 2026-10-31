from decimal import Decimal

import pytest
from django.test import override_settings
from django.utils import translation

from apps.common.money import format_money, to_money
from apps.common.templatetags.money import money


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("2.345"), Decimal("2.35")),  # half rounds away from zero
        (Decimal("2.344"), Decimal("2.34")),
        (Decimal("-2.345"), Decimal("-2.35")),
        ("10", Decimal("10.00")),
        (7, Decimal("7.00")),
    ],
)
def test_to_money_rounds_to_cents(value, expected):
    assert to_money(value) == expected
    assert to_money(value).as_tuple().exponent == -2


def test_floats_are_refused():
    with pytest.raises(TypeError):
        to_money(0.1)


@override_settings(SHOP_CURRENCY="UAH")
def test_format_money_groups_thousands_and_adds_the_currency():
    with translation.override("en"):
        assert format_money(Decimal("1234.5")) == "1,234.50 UAH"


@override_settings(SHOP_CURRENCY="UAH")
def test_format_money_follows_the_active_language():
    with translation.override("uk"):
        # Ukrainian formats use a comma for decimals and a (non-breaking) space for thousands.
        formatted = format_money(Decimal("1234.5"))
    assert formatted.endswith(",50 UAH")
    assert formatted.startswith("1")


def test_template_filter_renders_empty_values_as_nothing():
    assert money(None) == ""
    assert money("") == ""
