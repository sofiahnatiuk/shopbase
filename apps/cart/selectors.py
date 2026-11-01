"""Reading a cart for display and for checkout."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from django.db.models import Sum

from apps.catalog.models import Product
from apps.common.money import to_money
from apps.inventory.models import StockItem

from .models import CartItem


class LineProblem(StrEnum):
    """Why a cart line cannot be checked out as it is."""

    UNAVAILABLE = "unavailable"  # product no longer sold
    OUT_OF_STOCK = "out_of_stock"  # nothing left
    NOT_ENOUGH_STOCK = "not_enough_stock"  # fewer left than in the cart


@dataclass(frozen=True)
class CartLine:
    """One cart line with the current price and stock, as the cart page shows it."""

    product: Product
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    available: int
    problem: LineProblem | None
    # Informational only: the current price is what the customer pays.
    price_changed: bool
    previous_price: Decimal


@dataclass(frozen=True)
class CartSummary:
    """The whole cart: its lines, the subtotal at current prices and the number of units."""

    lines: list[CartLine]
    subtotal: Decimal
    item_count: int

    @property
    def can_checkout(self) -> bool:
        return bool(self.lines) and all(line.problem is None for line in self.lines)


def _available(product) -> int:
    # The stock row is loaded with the line (select_related); a product never stocked has none.
    try:
        return product.stock.available
    except StockItem.DoesNotExist:
        return 0


def _problem(product, quantity, available) -> LineProblem | None:
    if not product.is_active:
        return LineProblem.UNAVAILABLE
    if available <= 0:
        return LineProblem.OUT_OF_STOCK
    if quantity > available:
        return LineProblem.NOT_ENOUGH_STOCK
    return None


def get_cart_summary(user) -> CartSummary:
    """The cart with current prices, stock and problems. Two queries, however many lines:
    one for the lines with their product, category and stock, one for the product images."""
    items = (
        CartItem.objects.filter(cart__user=user)
        .select_related("product__category", "product__stock")
        .prefetch_related("product__images")
    )
    lines = []
    for item in items:
        product = item.product
        available = _available(product)
        lines.append(
            CartLine(
                product=product,
                quantity=item.quantity,
                unit_price=product.price,
                line_total=to_money(product.price * item.quantity),
                available=available,
                problem=_problem(product, item.quantity, available),
                price_changed=product.price != item.price_when_added,
                previous_price=item.price_when_added,
            )
        )
    return CartSummary(
        lines=lines,
        # Sum of Decimals starting from Decimal 0: no float anywhere (decision D6).
        subtotal=to_money(sum((line.line_total for line in lines), Decimal(0))),
        item_count=sum(line.quantity for line in lines),
    )


def cart_item_count(user) -> int:
    """Units in the cart, for the header. One aggregate query."""
    total = CartItem.objects.filter(cart__user=user).aggregate(total=Sum("quantity"))["total"]
    return total or 0
