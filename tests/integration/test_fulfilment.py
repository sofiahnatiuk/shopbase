"""Shipping workflow and staff actions on orders (services)."""

import pytest
from django.db import IntegrityError, transaction

from apps.inventory.models import StockItem, StockMovement
from apps.inventory.selectors import stock_mismatches
from apps.orders.exceptions import (
    InvalidStatusTransition,
    OrderNotCancellableError,
    OrderNotFulfillableError,
)
from apps.orders.models import Order
from apps.orders.schemas import PayCommand
from apps.orders.services import (
    cancel_expired_orders,
    cancel_order,
    deliver_order,
    pack_order,
    pay_order,
    place_order,
    ship_order,
    staff_cancel_order,
)
from apps.payments.models import Payment
from apps.shipping.exceptions import InvalidShipmentTransition
from apps.shipping.models import Shipment
from tests.fakes.clock import FakeClock
from tests.fakes.payments import FakeGateway

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db

Status = Order.Status


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def staff(django_user_model):
    return django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)


@pytest.fixture
def tea(make_product):
    return stock(make_product(name="Tea", price="19.99"), 10)


@pytest.fixture
def unpaid(django_user_model, tea, clock):
    customer = django_user_model.objects.create_user("jane@example.com", "x")
    fill_cart(customer, (tea, 2))
    return place_order(customer, checkout(give_address(customer)), clock=clock)


@pytest.fixture
def paid(unpaid, clock):
    pay_order(unpaid, PayCommand(gateway="test_card"), gateway=FakeGateway(), clock=clock)
    return Order.objects.get(pk=unpaid.pk)


@pytest.fixture(autouse=True)
def stock_stays_consistent():
    yield
    assert stock_mismatches() == []


def shipment(order):
    return Shipment.objects.get(order=order)


def on_hand(product):
    return StockItem.objects.get(product=product).on_hand


# --- the happy path ----------------------------------------------------------------


def test_pack_ship_deliver(paid, staff, clock):
    pack_order(paid, actor=staff, clock=clock)
    assert (shipment(paid).status, Order.objects.get(pk=paid.pk).status) == ("packed", Status.PAID)

    clock.advance(hours=2)
    ship_order(paid, "  UA123456789  ", actor=staff, clock=clock)
    shipped = shipment(paid)
    assert (shipped.status, shipped.tracking_number, shipped.shipped_at) == (
        "shipped",
        "UA123456789",
        clock.now(),
    )

    clock.advance(days=2)
    deliver_order(paid, actor=staff, clock=clock)
    order = Order.objects.get(pk=paid.pk)
    assert (order.status, shipment(order).delivered_at) == (Status.DELIVERED, clock.now())
    history = list(order.history.values_list("to_status", "reason", "actor"))
    assert history[-2:] == [
        (Status.SHIPPED, "Shipped", staff.pk),
        (Status.DELIVERED, "Delivered", staff.pk),
    ]


# --- refused moves -----------------------------------------------------------------


def test_unpaid_orders_cannot_be_packed_or_shipped(unpaid, staff):
    with pytest.raises(OrderNotFulfillableError):
        pack_order(unpaid, actor=staff)
    with pytest.raises(OrderNotFulfillableError):
        ship_order(unpaid, "UA1", actor=staff)


def test_shipping_needs_packing_first_and_a_tracking_number(paid, staff):
    with pytest.raises(InvalidShipmentTransition):
        ship_order(paid, "UA1", actor=staff)
    pack_order(paid, actor=staff)
    with pytest.raises(ValueError, match="tracking number is required"):
        ship_order(paid, "   ", actor=staff)
    assert Order.objects.get(pk=paid.pk).status == Status.PAID  # nothing half-done


def test_delivering_needs_shipping_first(paid, staff):
    with pytest.raises(OrderNotFulfillableError):
        deliver_order(paid, actor=staff)


def test_packing_twice_is_refused(paid, staff):
    pack_order(paid, actor=staff)

    with pytest.raises(InvalidShipmentTransition):
        pack_order(paid, actor=staff)


def test_database_requires_tracking_for_shipped_parcels(paid):
    with pytest.raises(IntegrityError), transaction.atomic():
        Shipment.objects.filter(order=paid).update(status="shipped", tracking_number="")


# --- staff cancel ------------------------------------------------------------------


def test_staff_cancel_of_a_paid_order_refunds_and_restocks(paid, staff, tea):
    gateway = FakeGateway()
    assert on_hand(tea) == 8  # sold

    result = staff_cancel_order(paid, reason="Customer called", actor=staff, gateway=gateway)

    order = Order.objects.get(pk=paid.pk)
    assert order.status == Status.CANCELLED
    assert order.history.last().reason == "Customer called"
    assert shipment(order).status == "cancelled"
    assert on_hand(tea) == 10
    movement = StockMovement.objects.filter(kind="return").get()
    assert (movement.on_hand_delta, movement.reference, movement.actor) == (2, order.number, staff)
    assert result.status == Payment.Status.REFUNDED
    assert len(gateway.refunds) == 1


def test_staff_cancel_of_a_packed_order_is_allowed(paid, staff):
    pack_order(paid, actor=staff)

    staff_cancel_order(paid, reason="Damaged in packing", actor=staff, gateway=FakeGateway())

    assert shipment(paid).status == "cancelled"


def test_shipped_orders_cannot_be_cancelled(paid, staff):
    pack_order(paid, actor=staff)
    ship_order(paid, "UA1", actor=staff)

    with pytest.raises(OrderNotCancellableError):
        staff_cancel_order(paid, reason="Too late", actor=staff)


def test_failed_refund_still_restocks_and_is_reported(paid, staff, tea):
    result = staff_cancel_order(
        paid, reason="Customer called", actor=staff, gateway=FakeGateway(refund_fails=True)
    )

    assert result.failure_code == "refund_failed"
    assert Payment.objects.get(order=paid).status == Payment.Status.SUCCEEDED
    assert on_hand(tea) == 10  # the goods never left


def test_staff_cancel_of_an_unpaid_order_releases_the_reservation(unpaid, staff, tea):
    assert staff_cancel_order(unpaid, reason="Duplicate", actor=staff) is None

    assert StockItem.objects.get(product=tea).reserved == 0
    assert shipment(unpaid).status == "cancelled"


def test_a_reason_is_required(paid, staff):
    with pytest.raises(ValueError, match="reason is required"):
        staff_cancel_order(paid, reason="  ", actor=staff)


# --- every cancellation also cancels the shipment ----------------------------------


def test_customer_cancel_cancels_the_shipment(unpaid):
    cancel_order(unpaid, reason="Changed my mind")

    assert shipment(unpaid).status == "cancelled"


def test_expiry_cancels_the_shipment(unpaid, clock):
    clock.advance(minutes=31)

    cancel_expired_orders(clock=clock)

    assert shipment(unpaid).status == "cancelled"


def test_delivered_and_cancelled_are_final(paid, staff):
    pack_order(paid, actor=staff)
    ship_order(paid, "UA1", actor=staff)
    deliver_order(paid, actor=staff)

    with pytest.raises((OrderNotFulfillableError, InvalidStatusTransition)):
        deliver_order(paid, actor=staff)
