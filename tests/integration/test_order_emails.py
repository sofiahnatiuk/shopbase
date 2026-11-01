"""Customer emails on order status changes: when they are sent, what they say, in which
language, and that a mail problem never breaks the order change."""

import smtplib
from datetime import UTC, datetime
from unittest import mock

import pytest
from django.core import mail
from django.db import transaction

from apps.accounts.services import ensure_profile
from apps.orders.models import Order
from apps.orders.schemas import PayCommand
from apps.orders.services import (
    cancel_order,
    deliver_order,
    pack_order,
    pay_order,
    place_order,
    ship_order,
    staff_cancel_order,
)
from tests.fakes.clock import FakeClock
from tests.fakes.payments import FakeGateway

from .orders_helpers import STREET, checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db

PLACED_AT = datetime(2026, 1, 10, 10, 0, tzinfo=UTC)


@pytest.fixture
def clock():
    return FakeClock(PLACED_AT)


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", "x")


@pytest.fixture
def staff(django_user_model):
    return django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)


@pytest.fixture
def place(customer, make_product, clock, django_capture_on_commit_callbacks):
    """Place an order for two teas and run its after-commit callbacks (the email)."""

    def place_one():
        fill_cart(customer, (stock(make_product(name="Earl Grey", price="8.75"), 10), 2))
        with django_capture_on_commit_callbacks(execute=True):
            return place_order(customer, checkout(give_address(customer)), clock=clock)

    return place_one


@pytest.fixture
def committed(django_capture_on_commit_callbacks):
    """``committed(func, *args, **kwargs)``: call it and run the callbacks of its commits."""

    def run(func, *args, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return func(*args, **kwargs)

    return run


def pay(order, committed, clock, outcome="approve"):
    committed(
        pay_order,
        order,
        PayCommand(gateway="test_card"),
        gateway=FakeGateway(outcome=outcome),
        clock=clock,
    )
    return Order.objects.get(pk=order.pk)


def last_email():
    message = mail.outbox[-1]
    return message, message.body, message.alternatives[0][0]


# --- one email per change, only after commit -------------------------------------


def test_placing_an_order_sends_the_placed_email(place):
    order = place()

    message, text, html = last_email()
    assert len(mail.outbox) == 1
    assert message.to == ["jane@example.com"]
    assert message.subject == f"Order {order.number} placed: please complete the payment"
    assert "2 × Earl Grey: 17.50 USD" in text
    assert "Please pay by Jan. 10, 2026, 10:30 a.m. (UTC)" in text  # 30-minute reservation
    for body in (text, html):
        assert f"http://localhost:8000/orders/{order.number}/" in body
        assert "Delivery to: Jane Doe, Kyiv" in body


def test_a_rolled_back_change_sends_nothing(customer, make_product, clock, committed):
    fill_cart(customer, (stock(make_product(), 5), 1))
    address = give_address(customer)

    def place_then_fail():
        with transaction.atomic():
            place_order(customer, checkout(address), clock=clock)
            raise RuntimeError("something later in the same transaction failed")

    with pytest.raises(RuntimeError):
        committed(place_then_fail)

    assert mail.outbox == []


def test_payment_received_email(place, committed, clock):
    order = pay(place(), committed, clock)

    message, text, _html = last_email()
    assert message.subject == f"Payment received for order {order.number}"
    assert "We have received your payment of 17.50 USD" in text


def test_a_declined_payment_sends_no_email(place, committed, clock):
    place()

    pay(Order.objects.get(), committed, clock, outcome="decline")

    assert len(mail.outbox) == 1  # only "placed"


def test_shipped_email_has_the_tracking_number_and_delivered_sends_none(
    place, committed, clock, staff
):
    order = pay(place(), committed, clock)
    committed(pack_order, order, actor=staff, clock=clock)
    committed(ship_order, order, "UA123456789", actor=staff, clock=clock)

    message, text, _html = last_email()
    assert message.subject == f"Order {order.number} is on its way"
    assert "Tracking number: UA123456789" in text

    committed(deliver_order, Order.objects.get(pk=order.pk), actor=staff, clock=clock)
    assert len(mail.outbox) == 3  # placed, paid, shipped


# --- cancellations ---------------------------------------------------------------


def test_customer_cancel_without_payment_mentions_no_refund(place, committed, clock, customer):
    order = place()

    committed(cancel_order, order, reason="Cancelled by the customer", actor=customer, clock=clock)

    message, text, html = last_email()
    assert message.subject == f"Order {order.number} has been cancelled"
    assert "Reason: Cancelled by the customer" in text
    assert "refund" not in text
    assert "refund" not in html


def test_staff_cancel_of_a_paid_order_says_the_payment_is_refunded(place, committed, clock, staff):
    order = pay(place(), committed, clock)

    committed(
        staff_cancel_order,
        order,
        reason="Out of stock in the warehouse",
        actor=staff,
        gateway=FakeGateway(),
        clock=clock,
    )

    _message, text, _html = last_email()
    assert "Reason: Out of stock in the warehouse" in text  # typed by staff, shown as written
    assert "Your payment of 17.50 USD has been refunded." in text


def test_a_refund_still_to_come_is_announced_as_such(place, committed, clock, staff):
    order = pay(place(), committed, clock)

    committed(
        staff_cancel_order,
        order,
        reason="Damaged",
        actor=staff,
        gateway=FakeGateway(refund_fails=True),
        clock=clock,
    )

    _message, text, _html = last_email()
    assert "Your payment of 17.50 USD will be refunded to the payment method you used." in text


# --- the customer's language and timezone ----------------------------------------


def test_emails_use_the_customers_language_and_timezone(place, committed, clock, customer, staff):
    profile = ensure_profile(customer)
    profile.language, profile.timezone = "uk", "Europe/Kyiv"
    profile.save()

    order = place()
    _message, placed_text, _html = last_email()
    # Triggered by staff while the active language is English: still the customer's language.
    committed(staff_cancel_order, order, reason="Damaged", actor=staff, clock=clock)
    cancelled, cancelled_text, cancelled_html = last_email()

    # 10:30 UTC is 12:30 in Kyiv (UTC+2 in winter).
    assert "Будь ласка, оплатіть до 10 січня 2026 р. 12:30 (Europe/Kyiv)" in placed_text
    assert "2 × Earl Grey: 17,50 USD" in placed_text
    assert cancelled.subject == f"Замовлення {order.number} скасовано"
    assert "Причина: Damaged" in cancelled_text
    assert '<html lang="uk">' in cancelled_html


def test_the_shops_own_cancel_reasons_are_translated(place, committed, clock, customer):
    profile = ensure_profile(customer)
    profile.language = "uk"
    profile.save()
    order = place()

    committed(cancel_order, order, reason="Cancelled by the customer", actor=customer, clock=clock)

    assert "Причина: Скасовано покупцем" in last_email()[1]


# --- privacy and failures --------------------------------------------------------


def test_emails_contain_no_street_lines(place, committed, clock):
    pay(place(), committed, clock)

    for message in mail.outbox:
        for body in (message.body, message.alternatives[0][0]):
            assert STREET not in body
            assert "apt. 5" not in body


def test_a_mail_server_failure_is_logged_and_the_order_still_placed(place, caplog):
    with mock.patch(
        "django.core.mail.EmailMultiAlternatives.send",
        side_effect=smtplib.SMTPServerDisconnected("connection lost"),
    ):
        order = place()

    assert Order.objects.get(pk=order.pk).status == Order.Status.PENDING_PAYMENT
    assert mail.outbox == []
    assert "Order email not sent" in caplog.text
