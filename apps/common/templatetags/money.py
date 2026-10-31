from django import template

from apps.common.money import format_money

register = template.Library()


@register.filter
def money(amount):
    """``{{ product.price|money }}`` -> "1,234.50 USD". Empty values render as ""."""
    if amount is None or amount == "":
        return ""
    return format_money(amount)
