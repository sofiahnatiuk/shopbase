"""Report queries against real, committed data (SQLAlchemy uses its own connection, so it
cannot see the uncommitted data of ordinary Django tests: these use transaction=True)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from apps.catalog.models import Category, Product
from apps.inventory.services import receive_stock, reserve
from apps.orders.models import Coupon
from apps.orders.schemas import PayCommand
from apps.orders.services import pay_order, place_order, staff_cancel_order
from apps.reports.queries import daily_sales, low_stock, top_products
from apps.reports.schemas import ReportRange
from infrastructure.database.engine import get_engine
from tests.fakes.clock import FakeClock
from tests.fakes.payments import FakeGateway

from .orders_helpers import checkout, fill_cart, give_address

pytestmark = pytest.mark.django_db(transaction=True)

D = Decimal


@pytest.fixture
def shop():
    """Two products and a customer; returns a function that places and pays an order at a time."""
    category = Category.objects.create(name="Tea", slug="tea")
    tea = Product.objects.create(sku="TEA", name="Tea", price=D("10.00"), category=category)
    mug = Product.objects.create(sku="MUG", name="Mug", price=D("4.00"), category=category)
    for product in (tea, mug):
        receive_stock(product, 100)
    customer = get_user_model().objects.create_user("jane@example.com", "x")
    address = give_address(customer)

    def sell(paid_at_utc, *lines, coupon=""):
        clock = FakeClock(paid_at_utc - timedelta(minutes=5))
        fill_cart(customer, *lines)
        order = place_order(customer, checkout(address, coupon=coupon), clock=clock)
        clock.advance(minutes=5)
        pay_order(order, PayCommand(gateway="test_card"), gateway=FakeGateway(), clock=clock)
        return order

    sell.tea, sell.mug = tea, mug
    return sell


def kyiv(start, end):
    return ReportRange(start=start, end=end, timezone="Europe/Kyiv")


def test_orders_count_on_the_local_day_they_were_paid(shop):
    # Both paid on 1 January UTC, but 22:30 UTC is already 2 January 00:30 in Kyiv.
    shop(datetime(2026, 1, 1, 21, 30, tzinfo=UTC), (shop.tea, 1))
    shop(datetime(2026, 1, 1, 22, 30, tzinfo=UTC), (shop.tea, 2))

    in_kyiv = daily_sales(kyiv(date(2026, 1, 1), date(2026, 1, 2)))
    in_utc = daily_sales(ReportRange(start=date(2026, 1, 1), end=date(2026, 1, 2)))

    assert [(d.day, d.orders, d.revenue) for d in in_kyiv] == [
        (date(2026, 1, 1), 1, D("10.00")),
        (date(2026, 1, 2), 1, D("20.00")),
    ]
    assert [(d.orders, d.revenue) for d in in_utc] == [(2, D("30.00")), (0, D("0"))]


def test_every_day_of_the_range_appears_even_without_sales(shop):
    shop(datetime(2026, 3, 10, 10, 0, tzinfo=UTC), (shop.mug, 1))

    days = daily_sales(kyiv(date(2026, 3, 8), date(2026, 3, 12)))

    assert [d.day.day for d in days] == [8, 9, 10, 11, 12]
    assert [d.orders for d in days] == [0, 0, 1, 0, 0]


def test_cancelled_and_unpaid_orders_are_not_sales(shop):
    paid_at = datetime(2026, 4, 1, 10, 0, tzinfo=UTC)
    kept = shop(paid_at, (shop.tea, 1))
    cancelled = shop(paid_at, (shop.mug, 1))
    staff = get_user_model().objects.create_user("staff@example.com", "x", is_staff=True)
    staff_cancel_order(cancelled, reason="test", actor=staff, gateway=FakeGateway())
    fill_cart(kept.user, (shop.tea, 1))
    place_order(kept.user, checkout(kept.user.addresses.first()))  # placed, never paid

    day = daily_sales(kyiv(date(2026, 4, 1), date(2026, 4, 1)))[0]

    assert (day.orders, day.revenue) == (1, D("10.00"))


def test_revenue_is_after_discount_and_discounts_are_reported(shop):
    Coupon.objects.create(
        code="TEN", kind="percent", value=D("10"), valid_from=datetime(2026, 1, 1, tzinfo=UTC)
    )
    shop(datetime(2026, 5, 1, 10, 0, tzinfo=UTC), (shop.tea, 3), coupon="TEN")

    day = daily_sales(kyiv(date(2026, 5, 1), date(2026, 5, 1)))[0]

    assert (day.revenue, day.discounts) == (D("27.00"), D("3.00"))


def test_top_products_by_revenue(shop):
    paid_at = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    shop(paid_at, (shop.mug, 5))  # 20.00
    shop(paid_at, (shop.tea, 1), (shop.mug, 1))  # tea 10.00, mug 4.00
    Product.objects.filter(pk=shop.tea.pk).update(name="Renamed tea")
    shop(paid_at + timedelta(hours=1), (shop.tea, 2))  # sold under the new name

    ranked = top_products(kyiv(date(2026, 6, 1), date(2026, 6, 1)))

    assert [(p.sku, p.units, p.orders, p.revenue) for p in ranked] == [
        ("TEA", 3, 2, D("30.00")),
        ("MUG", 6, 2, D("24.00")),
    ]
    assert ranked[0].name == "Renamed tea"  # the most recent name it was sold under


def test_low_stock_uses_available_units_and_skips_inactive_products(shop):
    Product.objects.filter(pk=shop.mug.pk).update(is_active=False)
    reserve({shop.tea.pk: 97})  # 100 on hand, 3 available

    items = low_stock(threshold=5)

    assert [(i.sku, i.on_hand, i.reserved, i.available) for i in items] == [("TEA", 100, 97, 3)]


def test_the_reporting_engine_cannot_write(shop):
    with get_engine().connect() as connection, pytest.raises(DBAPIError, match="read-only"):
        connection.execute(text("UPDATE catalog_product SET price = 1"))

    assert Product.objects.get(sku="TEA").price == D("10.00")
