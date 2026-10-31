"""Real concurrency (decision D7): several database connections reserving at the same moment.

These tests use ``transaction=True``: every thread has its own connection and commits for
real, so the row locks are exercised as in production. Slower than ordinary tests, so kept
to a few.
"""

import threading
from decimal import Decimal

import pytest
from django.db import connection

from apps.catalog.models import Category, Product
from apps.inventory.exceptions import InsufficientStockError
from apps.inventory.models import StockItem
from apps.inventory.selectors import stock_mismatches
from apps.inventory.services import receive_stock, reserve

pytestmark = pytest.mark.django_db(transaction=True)


def make_stocked_product(sku, units):
    category, _ = Category.objects.get_or_create(name="General", slug="general")
    product = Product.objects.create(sku=sku, name=sku, price=Decimal("1.00"), category=category)
    receive_stock(product, units)
    return product


def run_at_once(*jobs):
    """Run each job in its own thread, released together by a barrier. Returns outcomes."""
    barrier = threading.Barrier(len(jobs))
    outcomes = [None] * len(jobs)

    def worker(index, job):
        try:
            barrier.wait()
            job()
            outcomes[index] = "ok"
        except InsufficientStockError:
            outcomes[index] = "insufficient"
        except Exception as error:  # surfaced in the assertion message below
            outcomes[index] = repr(error)
        finally:
            connection.close()  # each thread opened its own connection

    threads = [threading.Thread(target=worker, args=(i, job)) for i, job in enumerate(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


def test_two_customers_cannot_both_buy_the_last_unit():
    product = make_stocked_product("LAST-ONE", 1)

    outcomes = run_at_once(lambda: reserve({product.pk: 1}), lambda: reserve({product.pk: 1}))

    assert sorted(outcomes) == ["insufficient", "ok"]
    item = StockItem.objects.get(product=product)
    assert (item.on_hand, item.reserved) == (1, 1)


def test_many_parallel_reservations_never_oversell():
    product = make_stocked_product("BUSY", 5)

    outcomes = run_at_once(*[lambda: reserve({product.pk: 1}) for _ in range(8)])

    assert outcomes.count("ok") == 5, outcomes
    assert outcomes.count("insufficient") == 3, outcomes
    assert StockItem.objects.get(product=product).reserved == 5
    assert stock_mismatches() == []


def test_opposite_orders_do_not_deadlock():
    """Customer A asks for (x, y), customer B for (y, x). Locks are always taken in product-id
    order, so one waits for the other instead of each holding what the other needs."""
    x = make_stocked_product("X", 10)
    y = make_stocked_product("Y", 10)

    outcomes = run_at_once(
        *[lambda: reserve({x.pk: 1, y.pk: 1}), lambda: reserve({y.pk: 1, x.pk: 1})] * 3
    )

    assert outcomes == ["ok"] * 6
    assert stock_mismatches() == []
