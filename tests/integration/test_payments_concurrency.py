"""A double click on "Pay now": two requests for the same order at the same moment."""

import threading
import uuid
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from apps.catalog.models import Category, Product
from apps.inventory.models import StockItem
from apps.inventory.selectors import stock_mismatches
from apps.inventory.services import receive_stock
from apps.orders.exceptions import OrderNotPayableError
from apps.orders.models import Order
from apps.orders.schemas import PayCommand
from apps.orders.services import pay_order, place_order
from apps.payments.models import Payment
from tests.fakes.payments import FakeGateway

from .orders_helpers import checkout, fill_cart, give_address

pytestmark = pytest.mark.django_db(transaction=True)


def test_double_click_charges_once_with_one_key():
    category = Category.objects.create(name="General", slug="general")
    product = Product.objects.create(
        sku="TEA", name="Tea", price=Decimal("5.00"), category=category
    )
    receive_stock(product, 5)
    user = get_user_model().objects.create_user("jane@example.com", "x")
    fill_cart(user, (product, 2))
    order = place_order(user, checkout(give_address(user), key=uuid.uuid4()))
    gateway = FakeGateway("approve")
    barrier = threading.Barrier(2)
    outcomes = []

    def click():
        try:
            barrier.wait()
            outcomes.append(
                pay_order(order, PayCommand(gateway="test_card"), gateway=gateway).status
            )
        except OrderNotPayableError:
            outcomes.append("already paid")
        except Exception as error:
            outcomes.append(repr(error))
        finally:
            connection.close()

    threads = [threading.Thread(target=click) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    # Either both requests used the same attempt, or the second came after the first had
    # finished and found the order paid. Never two attempts, never two charges recorded.
    assert all(outcome in ("succeeded", "already paid") for outcome in outcomes), outcomes
    assert Payment.objects.filter(order=order).count() == 1
    assert len({request.idempotency_key for request in gateway.charges}) == 1
    assert Order.objects.get(pk=order.pk).status == Order.Status.PAID
    assert StockItem.objects.get(product=product).on_hand == 3
    assert stock_mismatches() == []
