"""Two requests from the same customer adding the same product at once (double click, two tabs)."""

import threading
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from apps.cart.models import CartItem
from apps.cart.schemas import CartLineCommand
from apps.cart.services import add_to_cart
from apps.catalog.models import Category, Product
from apps.inventory.services import receive_stock

pytestmark = pytest.mark.django_db(transaction=True)


def test_simultaneous_adds_end_up_in_one_line_with_both_quantities():
    category = Category.objects.create(name="General", slug="general")
    product = Product.objects.create(
        sku="TEA", name="Tea", price=Decimal("1.00"), category=category
    )
    receive_stock(product, 50)
    user = get_user_model().objects.create_user("jane@example.com", "x")
    barrier = threading.Barrier(4)
    errors = []

    def add():
        try:
            barrier.wait()
            add_to_cart(user, CartLineCommand(product_id=product.pk, quantity=1))
        except Exception as error:
            errors.append(repr(error))
        finally:
            connection.close()

    threads = [threading.Thread(target=add) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    # Without the cart row lock, requests would both see "no line yet": one would fail on
    # the unique constraint and the others would overwrite each other's quantity.
    assert errors == []
    assert list(CartItem.objects.values_list("quantity", flat=True)) == [4]
