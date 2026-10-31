"""Discount strategies and the factory. No database needed."""

from decimal import Decimal

import pytest

from apps.orders.models import Coupon
from apps.orders.pricing import (
    FixedAmountDiscount,
    NoDiscount,
    PercentageDiscount,
    discount_strategy_for,
)

D = Decimal


@pytest.mark.parametrize(
    ("percent", "subtotal", "expected"),
    [
        ("10", "100.00", "10.00"),
        ("15", "0.10", "0.02"),  # 0.015 rounds half up to 0.02
        ("33", "9.99", "3.30"),  # 3.2967
        ("12.5", "19.99", "2.50"),  # 2.49875
        ("100", "42.42", "42.42"),
        ("10", "0.00", "0.00"),
    ],
)
def test_percentage_discount_rounds_once_to_cents(percent, subtotal, expected):
    assert PercentageDiscount(D(percent)).discount(D(subtotal)) == D(expected)


@pytest.mark.parametrize(
    ("amount", "subtotal", "expected"),
    [("5.00", "20.00", "5.00"), ("10.00", "6.00", "6.00"), ("5", "5.00", "5.00")],
)
def test_fixed_discount_never_exceeds_the_subtotal(amount, subtotal, expected):
    assert FixedAmountDiscount(D(amount)).discount(D(subtotal)) == D(expected)


def test_no_discount():
    assert NoDiscount().discount(D("99.99")) == D("0.00")


@pytest.mark.parametrize(
    ("kind", "expected_class", "discount_on_50"),
    [
        (Coupon.Kind.PERCENT, PercentageDiscount, "5.00"),  # 10% of 50.00
        (Coupon.Kind.FIXED, FixedAmountDiscount, "10.00"),  # 10.00 off
    ],
)
def test_factory_picks_the_strategy_for_the_coupon_kind(kind, expected_class, discount_on_50):
    coupon = Coupon(code="X", kind=kind, value=D("10"))

    strategy = discount_strategy_for(coupon)

    assert isinstance(strategy, expected_class)
    assert strategy.discount(D("50.00")) == D(discount_on_50)


def test_factory_without_a_coupon_gives_no_discount():
    assert isinstance(discount_strategy_for(None), NoDiscount)


def test_every_coupon_kind_has_a_strategy():
    """Adding a kind to Coupon.Kind without a strategy would fail here, not at checkout."""
    for kind in Coupon.Kind:
        assert discount_strategy_for(Coupon(code="X", kind=kind, value=D("1")))
