"""Builders shared by the order tests."""

import uuid

from apps.accounts.schemas import AddressCommand
from apps.accounts.services import add_address
from apps.cart.schemas import CartLineCommand
from apps.cart.services import add_to_cart
from apps.inventory.services import receive_stock
from apps.orders.schemas import CheckoutCommand

STREET = "vul. Khreshchatyk 22"


def give_address(user, **overrides):
    data = {
        "recipient_name": "Jane Doe",
        "line1": STREET,
        "line2": "apt. 5",
        "city": "Kyiv",
        "postal_code": "01001",
        "country": "UA",
        **overrides,
    }
    return add_address(user, AddressCommand(**data))


def stock(product, units):
    receive_stock(product, units)
    return product


def fill_cart(user, *lines):
    """``fill_cart(user, (tea, 2), (mug, 1))``"""
    for product, quantity in lines:
        add_to_cart(user, CartLineCommand(product_id=product.pk, quantity=quantity))


def checkout(address, *, key=None, coupon=""):
    return CheckoutCommand(
        checkout_key=key or uuid.uuid4(), address_id=address.pk, coupon_code=coupon
    )
