"""Placing, cancelling and expiring orders; the status machine."""

import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction

from apps.cart.models import CartItem
from apps.catalog.models import Product
from apps.inventory.models import Reservation, StockItem
from apps.inventory.selectors import stock_mismatches
from apps.inventory.services import commit_reservation, expire_reservations, reserve
from apps.orders.exceptions import (
    AddressNotFoundError,
    CartNotReadyError,
    CheckoutError,
    CouponNotUsableError,
    EmptyCartError,
    InvalidStatusTransition,
    OrderNotCancellableError,
)
from apps.orders.models import Coupon, Order
from apps.orders.pricing import CouponRejection
from apps.orders.selectors import status_timeline
from apps.orders.services import cancel_expired_orders, cancel_order, place_order
from apps.orders.status import TRANSITIONS, change_status
from tests.fakes.clock import FakeClock

from .orders_helpers import STREET, checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db

Status = Order.Status
D = Decimal


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", "x")


@pytest.fixture
def address(customer):
    return give_address(customer)


@pytest.fixture
def tea(make_product):
    return stock(make_product(name="Tea", sku="TEA-1", price="19.99"), 10)


@pytest.fixture
def mug(make_product):
    return stock(make_product(name="Mug", sku="MUG-1", price="8.50"), 5)


@pytest.fixture(autouse=True)
def stock_stays_consistent():
    yield
    assert stock_mismatches() == []


def reserved(product):
    return StockItem.objects.get(product=product).reserved


# --- placing -----------------------------------------------------------------------


def test_placing_reserves_stock_and_copies_everything(customer, address, tea, mug, clock):
    fill_cart(customer, (tea, 2), (mug, 1))

    order = place_order(customer, checkout(address), clock=clock)

    assert re.fullmatch(r"SB-[2-9A-HJKMNP-TV-Z]{4}-[2-9A-HJKMNP-TV-Z]{4}", order.number)
    assert order.status == Status.PENDING_PAYMENT
    assert (order.subtotal, order.discount_total, order.total) == (
        D("48.48"),
        D("0.00"),
        D("48.48"),
    )
    assert order.placed_at == clock.now()
    items = {
        item.sku: (item.product_name, item.unit_price, item.quantity, item.line_total)
        for item in order.items.all()
    }
    assert items == {
        "TEA-1": ("Tea", D("19.99"), 2, D("39.98")),
        "MUG-1": ("Mug", D("8.50"), 1, D("8.50")),
    }
    assert (reserved(tea), reserved(mug)) == (2, 1)
    assert set(Reservation.objects.values_list("token", flat=True)) == {order.reservation_token}
    shipment = order.shipment
    assert (shipment.recipient_name, shipment.line1, shipment.city) == ("Jane Doe", STREET, "Kyiv")
    # The cart stays until payment succeeds (a declined payment can be retried).
    assert CartItem.objects.filter(cart__user=customer).count() == 2


def test_order_keeps_its_copies_when_products_and_addresses_change(customer, address, tea):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address))

    Product.objects.filter(pk=tea.pk).update(name="Renamed", price=D("99.00"))
    address.city = "Lviv"
    address.save()

    order = Order.objects.get(pk=order.pk)
    assert (order.items.get().product_name, order.items.get().unit_price) == ("Tea", D("19.99"))
    assert order.shipment.city == "Kyiv"


def test_shipment_street_is_encrypted(customer, address, tea):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address))

    with connection.cursor() as cursor:
        cursor.execute("SELECT line1 FROM shipping_shipment WHERE order_id = %s", [order.pk])
        assert STREET not in cursor.fetchone()[0]


def test_coupon_is_applied(customer, address, tea, clock):
    Coupon.objects.create(
        code="SPRING", kind="percent", value=D("10"), valid_from=clock.now() - timedelta(days=1)
    )
    fill_cart(customer, (tea, 3))  # 59.97

    order = place_order(customer, checkout(address, coupon="spring"), clock=clock)

    assert (order.subtotal, order.discount_total, order.total, order.coupon_code) == (
        D("59.97"),
        D("6.00"),
        D("53.97"),
        "SPRING",
    )


def test_an_unusable_coupon_stops_the_order(customer, address, tea):
    fill_cart(customer, (tea, 1))

    with pytest.raises(CouponNotUsableError) as error:
        place_order(customer, checkout(address, coupon="NOPE"))

    assert error.value.rejection is CouponRejection.NOT_FOUND
    assert not Order.objects.exists()
    assert reserved(tea) == 0


def test_same_checkout_page_submitted_twice_gives_one_order(customer, address, tea):
    fill_cart(customer, (tea, 2))
    key = uuid.uuid4()

    first = place_order(customer, checkout(address, key=key))
    second = place_order(customer, checkout(address, key=key))

    assert first.pk == second.pk
    assert Order.objects.count() == 1
    assert reserved(tea) == 2  # reserved once, not twice


def test_another_customers_checkout_key_is_refused(customer, address, tea, django_user_model):
    fill_cart(customer, (tea, 1))
    key = uuid.uuid4()
    place_order(customer, checkout(address, key=key))
    other = django_user_model.objects.create_user("bob@example.com", "x")
    other_address = give_address(other)

    with pytest.raises(CheckoutError):
        place_order(other, checkout(other_address, key=key))


def test_empty_cart_cannot_be_ordered(customer, address):
    with pytest.raises(EmptyCartError):
        place_order(customer, checkout(address))


def test_cart_with_problems_cannot_be_ordered(customer, address, tea):
    fill_cart(customer, (tea, 1))
    Product.objects.filter(pk=tea.pk).update(is_active=False)

    with pytest.raises(CartNotReadyError):
        place_order(customer, checkout(address))


def test_only_own_addresses_can_be_used(customer, tea, django_user_model):
    fill_cart(customer, (tea, 1))
    someone_elses = give_address(django_user_model.objects.create_user("bob@example.com", "x"))

    with pytest.raises(AddressNotFoundError):
        place_order(customer, checkout(someone_elses))


def test_stock_taken_by_someone_else_since_adding_stops_the_order_cleanly(customer, address, tea):
    """The cart allowed 8 a minute ago; another checkout took 5 since. The cart check sees it.
    (Stock taken in the instant between that check and the reservation raises
    InsufficientStockError instead: see test_orders_concurrency.)"""
    fill_cart(customer, (tea, 8))
    reserve({tea.pk: 5})

    with pytest.raises(CartNotReadyError):
        place_order(customer, checkout(address))

    assert not Order.objects.exists()
    assert reserved(tea) == 5


# --- status machine ----------------------------------------------------------------


def test_transition_table():
    assert TRANSITIONS[Status.PENDING_PAYMENT] == {Status.PAID, Status.CANCELLED}
    assert TRANSITIONS[Status.PAID] == {Status.SHIPPED, Status.CANCELLED}
    assert TRANSITIONS[Status.SHIPPED] == {Status.DELIVERED}
    assert TRANSITIONS[Status.DELIVERED] == set()
    assert TRANSITIONS[Status.CANCELLED] == set()


def test_status_changes_are_recorded_with_times(customer, address, tea, clock):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address), clock=clock)
    clock.advance(minutes=3)

    change_status(order, Status.PAID, reason="Payment received", clock=clock)

    order.refresh_from_db()
    assert (order.status, order.paid_at) == (Status.PAID, clock.now())
    history = list(order.history.values_list("from_status", "to_status", "reason"))
    assert history == [
        ("", Status.PENDING_PAYMENT, "Order placed"),
        (Status.PENDING_PAYMENT, Status.PAID, "Payment received"),
    ]


@pytest.mark.parametrize(
    ("path", "forbidden"),
    [([], Status.PENDING_PAYMENT), ([Status.CANCELLED], Status.PAID), ([Status.PAID], Status.PAID)],
)
def test_forbidden_transitions_are_refused_and_not_recorded(
    customer, address, tea, path, forbidden
):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address))
    for status in path:
        change_status(order, status)
    history_before = order.history.count()

    with pytest.raises(InvalidStatusTransition):
        change_status(order, forbidden)

    assert order.history.count() == history_before


def test_timeline_reports_the_time_between_steps(customer, address, tea, clock):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address), clock=clock)
    clock.advance(minutes=7)
    change_status(order, Status.CANCELLED, reason="Changed my mind", clock=clock)

    steps = status_timeline(Order.objects.get(pk=order.pk))

    assert [(step.label, step.after) for step in steps] == [
        ("Awaiting payment", None),
        ("Cancelled", timedelta(minutes=7)),
    ]


# --- cancelling and expiry ---------------------------------------------------------


def test_customer_cancel_releases_the_stock(customer, address, tea):
    fill_cart(customer, (tea, 4))
    order = place_order(customer, checkout(address))

    cancel_order(order, reason="Changed my mind", actor=customer)

    order.refresh_from_db()
    assert order.status == Status.CANCELLED
    assert order.cancelled_at is not None
    assert reserved(tea) == 0


def test_paid_orders_cannot_be_cancelled_by_this_service(customer, address, tea):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address))
    commit_reservation(order.reservation_token)
    change_status(order, Status.PAID)

    with pytest.raises(OrderNotCancellableError):
        cancel_order(order, reason="Too late")


def test_unpaid_orders_are_cancelled_when_their_time_runs_out(customer, address, tea, mug, clock):
    fill_cart(customer, (tea, 2))
    old = place_order(customer, checkout(address), clock=clock)
    clock.advance(minutes=20)
    fill_cart(customer, (mug, 1))
    recent = place_order(customer, checkout(address), clock=clock)
    clock.advance(minutes=11)

    assert cancel_expired_orders(clock=clock) == [old.number]

    old.refresh_from_db()
    assert old.status == Status.CANCELLED
    assert old.history.last().reason == "Payment time ran out"
    assert Order.objects.get(pk=recent.pk).status == Status.PENDING_PAYMENT
    assert reserved(tea) == 2  # the recent order still holds tea and mug
    assert reserved(mug) == 1


def test_paid_orders_are_never_expired(customer, address, tea, clock):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address), clock=clock)
    commit_reservation(order.reservation_token)
    change_status(order, Status.PAID, clock=clock)
    clock.advance(hours=2)

    assert cancel_expired_orders(clock=clock) == []
    assert Order.objects.get(pk=order.pk).status == Status.PAID


def test_expiry_repairs_orders_left_behind_by_an_interrupted_run(customer, address, tea, clock):
    """An earlier run expired the reservation but stopped before cancelling the order."""
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address), clock=clock)
    clock.advance(minutes=31)
    expire_reservations(clock=clock)  # only the inventory half ran
    assert Order.objects.get(pk=order.pk).status == Status.PENDING_PAYMENT

    assert cancel_expired_orders(clock=clock) == [order.number]


def test_release_expired_reservations_command(customer, address, tea, capsys, settings):
    settings.INVENTORY_RESERVATION_MINUTES = 0  # expires immediately with the real clock
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address))

    call_command("release_expired_reservations")

    assert f"Cancelled {order.number}" in capsys.readouterr().out
    assert Order.objects.get(pk=order.pk).status == Status.CANCELLED


# --- database rules ---------------------------------------------------------------


def test_database_rejects_totals_that_do_not_add_up(customer, address, tea):
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(address))

    with pytest.raises(IntegrityError), transaction.atomic():
        Order.objects.filter(pk=order.pk).update(total=D("1.00"))
    with pytest.raises(IntegrityError), transaction.atomic():
        order.items.update(line_total=D("1.00"))
