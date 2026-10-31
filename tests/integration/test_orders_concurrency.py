"""Two customers checking out the last unit at the same moment (real transactions)."""

import threading
import uuid
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from apps.catalog.models import Category, Product
from apps.inventory.exceptions import InsufficientStockError
from apps.inventory.models import StockItem
from apps.inventory.selectors import stock_mismatches
from apps.inventory.services import receive_stock
from apps.orders.models import Order
from apps.orders.services import place_order

from .orders_helpers import checkout, fill_cart, give_address

pytestmark = pytest.mark.django_db(transaction=True)


def test_only_one_of_two_simultaneous_checkouts_gets_the_last_unit():
    category = Category.objects.create(name="General", slug="general")
    product = Product.objects.create(
        sku="LAST", name="Last", price=Decimal("5.00"), category=category
    )
    receive_stock(product, 1)
    customers = []
    for email in ("jane@example.com", "bob@example.com"):
        user = get_user_model().objects.create_user(email, "x")
        fill_cart(user, (product, 1))  # both carts accepted it: 1 was available
        customers.append((user, give_address(user)))

    barrier = threading.Barrier(2)
    outcomes = []

    def buy(user, address):
        try:
            barrier.wait()
            place_order(user, checkout(address, key=uuid.uuid4()))
            outcomes.append("order")
        except InsufficientStockError:
            outcomes.append("sold out")
        except Exception as error:
            outcomes.append(repr(error))
        finally:
            connection.close()

    threads = [threading.Thread(target=buy, args=pair) for pair in customers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["order", "sold out"]
    assert Order.objects.count() == 1
    assert StockItem.objects.get(product=product).reserved == 1
    assert stock_mismatches() == []
