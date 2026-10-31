"""Money helpers (decision D6): Decimal amounts in the single shop currency.

Prices are stored as numeric(12,2). Python floats cannot represent most decimal
fractions exactly (0.1 + 0.2 != 0.3), so they are refused here rather than rounded.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.utils.formats import number_format

CENT = Decimal("0.01")


def to_money(value: Decimal | int | str) -> Decimal:
    """Round to whole cents, halves away from zero (2.345 -> 2.35), as in commerce."""
    if isinstance(value, float):
        raise TypeError("Money must not be a float; pass a Decimal, int or str.")
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def format_money(amount: Decimal) -> str:
    """Display form: Decimal("1234.5") -> "1,234.50 USD". Separators follow the language."""
    formatted = number_format(to_money(amount), decimal_pos=2, use_l10n=True, force_grouping=True)
    return f"{formatted} {settings.SHOP_CURRENCY}"
