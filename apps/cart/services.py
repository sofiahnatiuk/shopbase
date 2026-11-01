"""Changes to a customer's cart.

Each function locks the customer's cart row first (SELECT ... FOR UPDATE), so two requests
from the same customer (two tabs, a double click) run one after the other. Without the lock
both could read "no line for this product yet" and both insert one; the unique constraint
would reject the second with a server error.

Stock is checked here so customers get an early, friendly answer, but nothing is held: the
binding check is ``inventory.services.reserve()`` at checkout.
"""

import logging

from django.conf import settings
from django.db import transaction

from apps.catalog.models import Product
from apps.inventory.selectors import available_quantities

from .exceptions import (
    CartItemNotFoundError,
    CartLimitError,
    NotEnoughStockError,
    ProductUnavailableError,
)
from .models import Cart, CartItem
from .schemas import CartLineCommand

logger = logging.getLogger(__name__)


def lock_cart(user) -> Cart:
    """Lock the customer's cart row until the transaction ends. Checkout takes the same lock,
    so the cart cannot change while an order is being placed from it."""
    cart, _ = Cart.objects.get_or_create(user=user)
    return Cart.objects.select_for_update().get(pk=cart.pk)


def _check_stock(product_id: int, quantity: int) -> None:
    available = available_quantities([product_id])[product_id]
    if quantity > available:
        raise NotEnoughStockError(available)


@transaction.atomic
def add_to_cart(user, command: CartLineCommand) -> CartItem:
    """Add units to the cart, on top of any already there."""
    product = Product.objects.filter(pk=command.product_id, is_active=True).first()
    if product is None or command.quantity == 0:
        raise ProductUnavailableError("This product is not available.")

    cart = lock_cart(user)
    item = cart.items.filter(product=product).first()
    new_quantity = (item.quantity if item else 0) + command.quantity
    if new_quantity > settings.CART_MAX_QUANTITY:
        raise CartLimitError(settings.CART_MAX_QUANTITY)
    _check_stock(product.pk, new_quantity)

    if item is None:
        item = CartItem(cart=cart, product=product)
    item.quantity = new_quantity
    item.price_when_added = product.price
    item.save()
    logger.info("Cart updated: user id=%s product id=%s", user.pk, product.pk)
    return item


@transaction.atomic
def set_quantity(user, command: CartLineCommand) -> CartItem | None:
    """Set a line to an exact quantity; 0 removes it. Returns the line, or None if removed.

    Only an increase is checked against stock and against the product still being sold:
    a customer can always reduce or remove a line, even for a product that sold out.
    """
    cart = lock_cart(user)
    item = cart.items.select_related("product").filter(product_id=command.product_id).first()
    if item is None:
        raise CartItemNotFoundError("This product is not in your cart.")
    if command.quantity == 0:
        item.delete()
        return None
    if command.quantity > item.quantity:
        if not item.product.is_active:
            raise ProductUnavailableError("This product is not available.")
        _check_stock(item.product_id, command.quantity)
    item.quantity = command.quantity
    item.save(update_fields=["quantity"])
    return item


@transaction.atomic
def remove_from_cart(user, product_id: int) -> None:
    """Remove a product from the customer's cart; nothing happens if it is not there."""
    cart = lock_cart(user)
    cart.items.filter(product_id=product_id).delete()


@transaction.atomic
def clear_cart(user) -> None:
    """Empty the cart. Called by checkout once an order is paid."""
    cart = lock_cart(user)
    cart.items.all().delete()


def remove_purchased(user, purchased: dict[int, int]) -> None:
    """After a paid order: take the bought quantities (product id -> units) out of the cart.

    Only what was bought: the cart is kept while an order waits for payment, so it may hold
    products added afterwards, which stay. Runs inside the caller's transaction, which must
    already hold the cart lock (``lock_cart``) to keep the lock order of checkout.
    """
    cart = lock_cart(user)
    for item in cart.items.filter(product_id__in=purchased):
        remaining = item.quantity - purchased[item.product_id]
        if remaining > 0:
            item.quantity = remaining
            item.save(update_fields=["quantity"])
        else:
            item.delete()
