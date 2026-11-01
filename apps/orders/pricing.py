"""Order pricing: subtotal, coupon discount and total, all Decimal (decision D6).

Discounts use the Strategy pattern: each kind of discount is a small class with one method,
``discount(subtotal)``, and ``discount_strategy_for()`` (a factory) picks the class for a
coupon. Checkout code only ever calls ``strategy.discount(...)``, so adding a new kind of
discount means one new class and one entry in ``_STRATEGIES``; nothing else changes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Protocol

from apps.common.clock import Clock, system_clock
from apps.common.money import CENT, to_money

from .models import Coupon

ZERO = Decimal("0.00")


class DiscountStrategy(Protocol):
    """How a discount is calculated (Strategy pattern); ``discount_strategy_for()`` picks one."""

    def discount(self, subtotal: Decimal) -> Decimal:
        """The amount to take off ``subtotal``: never negative, never more than ``subtotal``."""
        ...


@dataclass(frozen=True)
class NoDiscount:
    """No coupon: nothing off."""

    def discount(self, subtotal: Decimal) -> Decimal:
        return ZERO


@dataclass(frozen=True)
class PercentageDiscount:
    """A percentage of the subtotal, rounded once to whole cents (halves up)."""

    percent: Decimal

    def discount(self, subtotal: Decimal) -> Decimal:
        # Rounded once, on the whole order, to whole cents with halves going up: 15% of 0.10
        # is 0.015, which becomes 0.02. Rounding per line instead could make the lines' discounts
        # add up to a different amount than the order's.
        amount = (subtotal * self.percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        return min(amount, subtotal)


@dataclass(frozen=True)
class FixedAmountDiscount:
    """A fixed amount off, never more than the subtotal."""

    amount: Decimal

    def discount(self, subtotal: Decimal) -> Decimal:
        # A 10.00 coupon on a 6.00 order takes off 6.00, not 10.00: the total never goes negative.
        return min(to_money(self.amount), subtotal)


_STRATEGIES: dict[str, Callable[[Coupon], DiscountStrategy]] = {
    Coupon.Kind.PERCENT: lambda coupon: PercentageDiscount(coupon.value),
    Coupon.Kind.FIXED: lambda coupon: FixedAmountDiscount(coupon.value),
}


def discount_strategy_for(coupon: Coupon | None) -> DiscountStrategy:
    """Factory: the strategy for a coupon, or ``NoDiscount`` when there is none."""
    if coupon is None:
        return NoDiscount()
    return _STRATEGIES[coupon.kind](coupon)


class CouponRejection(StrEnum):
    """Why an entered coupon code was not applied."""

    NOT_FOUND = "not_found"
    INACTIVE = "inactive"
    NOT_STARTED = "not_started"
    EXPIRED = "expired"
    BELOW_MINIMUM = "below_minimum"


@dataclass(frozen=True)
class PriceQuote:
    """An order's price: subtotal, discount, total and what happened to the coupon."""

    subtotal: Decimal
    discount: Decimal
    total: Decimal
    # The coupon applied (as stored, upper case), or "" for none.
    coupon_code: str = ""
    # Why the entered code was not applied; None if it was, or if no code was entered.
    coupon_rejection: CouponRejection | None = None


def coupon_rejection(coupon: Coupon | None, subtotal: Decimal, now) -> CouponRejection | None:
    """Why ``coupon`` cannot be used for this subtotal at ``now``, or None if it can."""
    if coupon is None:
        return CouponRejection.NOT_FOUND
    if not coupon.is_active:
        return CouponRejection.INACTIVE
    if now < coupon.valid_from:
        return CouponRejection.NOT_STARTED
    # valid_until is exclusive: a coupon "until 1 March 00:00" no longer works at that moment.
    if coupon.valid_until is not None and now >= coupon.valid_until:
        return CouponRejection.EXPIRED
    if coupon.min_subtotal is not None and subtotal < coupon.min_subtotal:
        return CouponRejection.BELOW_MINIMUM
    return None


def quote(subtotal: Decimal, coupon_code: str = "", *, clock: Clock = system_clock) -> PriceQuote:
    """Price an order. A code that cannot be used gives no discount and says why."""
    subtotal = to_money(subtotal)
    code = coupon_code.strip()
    if not code:
        return PriceQuote(subtotal=subtotal, discount=ZERO, total=subtotal)

    coupon = Coupon.objects.filter(code__iexact=code).first()
    rejection = coupon_rejection(coupon, subtotal, clock.now())
    if coupon is None or rejection is not None:  # no coupon: rejection is NOT_FOUND
        return PriceQuote(
            subtotal=subtotal, discount=ZERO, total=subtotal, coupon_rejection=rejection
        )

    discount = discount_strategy_for(coupon).discount(subtotal)
    return PriceQuote(
        subtotal=subtotal,
        discount=discount,
        total=subtotal - discount,
        coupon_code=coupon.code,
    )
