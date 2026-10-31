from django import template

from apps.inventory.models import StockItem
from apps.inventory.selectors import LOW_STOCK_LEVEL

register = template.Library()


def available_units(product) -> int:
    """Units available for ``product``; 0 if it has no stock row yet.

    Reads ``product.stock`` as loaded by the catalog query (``select_related("stock")``), so
    a page of products costs no extra query per product.
    """
    try:
        return product.stock.available
    except StockItem.DoesNotExist:
        return 0


@register.inclusion_tag("inventory/_stock_badge.html")
def stock_badge(product, *, detailed=False):
    """Shows "Out of stock" everywhere; with ``detailed`` also "In stock" or "Only N left"."""
    available = available_units(product)
    if available <= 0:
        status = "out"
    elif available <= LOW_STOCK_LEVEL:
        status = "low"
    else:
        status = "in"
    return {"status": status, "available": available, "detailed": detailed}
