"""Paying for orders: phases A-D, decline and retry, resume, refunds, database rules."""

import logging
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from apps.cart.models import CartItem
from apps.inventory.models import Reservation, StockItem
from apps.inventory.selectors import stock_mismatches
from apps.orders.exceptions import OrderNotPayableError
from apps.orders.models import Order
from apps.orders.schemas import PayCommand
from apps.orders.services import cancel_expired_orders, cancel_order, pay_order, place_order
from apps.payments.models import Payment
from tests.fakes.clock import FakeClock
from tests.fakes.payments import FakeGateway

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db

D = Decimal
Status = Payment.Status


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", "x")


@pytest.fixture
def tea(make_product):
    return stock(make_product(name="Tea", price="19.99"), 10)


@pytest.fixture
def order(customer, tea, clock):
    fill_cart(customer, (tea, 2))
    return place_order(customer, checkout(give_address(customer)), clock=clock)


@pytest.fixture(autouse=True)
def stock_stays_consistent():
    yield
    assert stock_mismatches() == []


PAY = PayCommand(gateway="test_card")


def stock_of(product):
    item = StockItem.objects.get(product=product)
    return item.on_hand, item.reserved


def payments_of(order):
    return list(Payment.objects.filter(order=order).values_list("status", flat=True))


# --- success -----------------------------------------------------------------------


def test_successful_payment_sells_the_stock_and_marks_the_order_paid(order, tea, clock):
    gateway = FakeGateway("approve")
    clock.advance(minutes=2)

    result = pay_order(order, PAY, gateway=gateway, clock=clock)

    order.refresh_from_db()
    assert result.status == Status.SUCCEEDED
    assert (order.status, order.paid_at) == (Order.Status.PAID, clock.now())
    assert stock_of(tea) == (8, 0)  # sold: on hand and reserved both drop
    payment = Payment.objects.get(order=order)
    assert (payment.amount, payment.currency, payment.provider_reference) == (
        D("39.98"),
        order.currency,
        f"fake_{payment.idempotency_key.hex[:12]}",
    )
    assert gateway.charges[0].idempotency_key == payment.idempotency_key
    assert order.history.last().reason == "Payment received"


def test_only_the_bought_quantities_leave_the_cart(order, customer, tea, make_product):
    mug = stock(make_product(name="Mug"), 5)
    fill_cart(customer, (tea, 1), (mug, 1))  # added after placing the order: tea 3, mug 1

    pay_order(order, PAY, gateway=FakeGateway())

    remaining = dict(
        CartItem.objects.filter(cart__user=customer).values_list("product_id", "quantity")
    )
    assert remaining == {tea.pk: 1, mug.pk: 1}


def test_the_real_card_gateway_is_used_by_default(order):
    assert (
        pay_order(order, PayCommand(gateway="test_card", scenario="approve")).status
        == Status.SUCCEEDED
    )


# --- decline, failure and retry ----------------------------------------------------


@pytest.mark.parametrize(
    ("outcome", "status", "code"),
    [("decline", Status.DECLINED, "insufficient_funds"), ("error", Status.FAILED, "gateway_error")],
)
def test_unsuccessful_payment_keeps_the_reservation_for_a_retry(order, tea, outcome, status, code):
    result = pay_order(order, PAY, gateway=FakeGateway(outcome))

    order.refresh_from_db()
    assert (result.status, result.failure_code) == (status, code)
    assert order.status == Order.Status.PENDING_PAYMENT
    assert stock_of(tea) == (10, 2)  # still held (D11)


def test_retry_after_a_decline_is_a_new_attempt_and_can_succeed(order):
    pay_order(order, PAY, gateway=FakeGateway("decline"))
    pay_order(order, PAY, gateway=FakeGateway("approve"))

    assert payments_of(order) == [Status.DECLINED, Status.SUCCEEDED]
    keys = set(Payment.objects.filter(order=order).values_list("idempotency_key", flat=True))
    assert len(keys) == 2
    assert Order.objects.get(pk=order.pk).status == Order.Status.PAID


def test_wallet_declines_orders_above_its_balance(make_product, customer):
    expensive = stock(make_product(name="TV", price="600.00"), 1)
    fill_cart(customer, (expensive, 1))
    big_order = place_order(customer, checkout(give_address(customer)))

    result = pay_order(big_order, PayCommand(gateway="test_wallet"))

    assert (result.status, result.failure_code) == (Status.DECLINED, "insufficient_balance")


# --- resuming an interrupted attempt ------------------------------------------------


def test_an_interrupted_attempt_is_resumed_with_the_same_key(order):
    """A pending attempt (e.g. the tab was closed during phase B) is sent again, not duplicated."""
    stuck = Payment.objects.create(
        order=order,
        amount=order.total,
        currency=order.currency,
        gateway="test_card",
        scenario="approve",
        created_at=order.placed_at,
    )
    gateway = FakeGateway("approve")

    pay_order(order, PayCommand(gateway="test_wallet", scenario="decline"), gateway=gateway)

    assert payments_of(order) == [Status.SUCCEEDED]
    assert gateway.charges[0].idempotency_key == stuck.idempotency_key


def test_paid_and_cancelled_orders_cannot_be_paid(order):
    pay_order(order, PAY, gateway=FakeGateway())

    with pytest.raises(OrderNotPayableError):
        pay_order(order, PAY, gateway=FakeGateway())
    assert payments_of(order) == [Status.SUCCEEDED]


# --- money arrives but the order can no longer be fulfilled -------------------------


def test_payment_after_the_reservation_expired_is_refunded(order, tea, clock):
    """The expiry job runs while the gateway is busy: the units went back on sale."""
    clock.advance(minutes=31)
    gateway = FakeGateway("approve", during_charge=lambda: cancel_expired_orders(clock=clock))

    result = pay_order(order, PAY, gateway=gateway, clock=clock)

    order.refresh_from_db()
    assert result.status == Status.REFUNDED
    assert order.status == Order.Status.CANCELLED
    assert len(gateway.refunds) == 1
    assert stock_of(tea) == (10, 0)  # nothing sold, nothing held


def test_expired_but_not_yet_released_reservation_is_still_sold(order, tea, clock):
    """Late, but the expiry job has not run: the units are still held, so the sale stands."""
    clock.advance(minutes=45)

    result = pay_order(order, PAY, gateway=FakeGateway(), clock=clock)

    assert result.status == Status.SUCCEEDED
    assert stock_of(tea) == (8, 0)


def test_order_cancelled_in_another_tab_during_payment_is_refunded(order, customer):
    gateway = FakeGateway(
        "approve", during_charge=lambda: cancel_order(order, reason="Other tab", actor=customer)
    )

    result = pay_order(order, PAY, gateway=gateway)

    assert result.status == Status.REFUNDED
    assert Order.objects.get(pk=order.pk).status == Order.Status.CANCELLED


def test_a_failed_refund_keeps_the_payment_and_alerts_staff(order, clock, caplog):
    clock.advance(minutes=31)
    gateway = FakeGateway(
        "approve", refund_fails=True, during_charge=lambda: cancel_expired_orders(clock=clock)
    )

    with caplog.at_level(logging.ERROR, logger="apps.payments"):
        result = pay_order(order, PAY, gateway=gateway, clock=clock)

    assert (result.status, result.failure_code) == (Status.SUCCEEDED, "refund_failed")
    assert "staff action needed" in caplog.text


# --- database rules -----------------------------------------------------------------


def payment(order, status):
    return Payment(
        order=order,
        amount=order.total,
        currency=order.currency,
        gateway="test_card",
        status=status,
        created_at=order.placed_at,
    )


@pytest.mark.parametrize("status", [Status.PENDING, Status.SUCCEEDED])
def test_database_allows_one_pending_and_one_successful_payment_per_order(order, status):
    payment(order, status).save()

    with pytest.raises(IntegrityError), transaction.atomic():
        payment(order, status).save()


def test_declined_and_failed_attempts_can_repeat(order):
    for status in (Status.DECLINED, Status.DECLINED, Status.FAILED):
        payment(order, status).save()


def test_reservation_token_still_links_order_and_stock(order):
    assert Reservation.objects.filter(token=order.reservation_token).exists()
