"""A refund that failed can be tried again: by staff on the order page, or by the scheduled
``retry_refunds`` command. Until then the order is listed as awaiting a refund."""

from unittest import mock

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from apps.orders.exceptions import OrderNotFulfillableError
from apps.orders.models import Order
from apps.orders.schemas import PayCommand
from apps.orders.selectors import orders_awaiting_refund
from apps.orders.services import pay_order, place_order, retry_refund, staff_cancel_order
from apps.payments.models import Payment
from tests.fakes.payments import FakeGateway

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(django_user_model):
    return django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)


@pytest.fixture
def paid(django_user_model, make_product):
    customer = django_user_model.objects.create_user("jane@example.com", "x")
    fill_cart(customer, (stock(make_product(price="19.99"), 10), 1))
    order = place_order(customer, checkout(give_address(customer)))
    pay_order(order, PayCommand(gateway="test_card"), gateway=FakeGateway())
    return Order.objects.get(pk=order.pk)


@pytest.fixture
def refund_failed(paid, staff):
    """A paid order cancelled by staff while the gateway could not refund."""
    staff_cancel_order(paid, reason="Damaged", actor=staff, gateway=FakeGateway(refund_fails=True))
    return Order.objects.get(pk=paid.pk)


def payment_status(order):
    return Payment.objects.get(order=order).status


def test_a_failed_refund_leaves_the_order_awaiting_a_refund(refund_failed):
    assert payment_status(refund_failed) == Payment.Status.SUCCEEDED
    assert list(orders_awaiting_refund()) == [refund_failed]


def test_retrying_refunds_and_clears_the_list(refund_failed):
    result = retry_refund(refund_failed, gateway=FakeGateway())

    assert result.status == Payment.Status.REFUNDED
    assert list(orders_awaiting_refund()) == []
    assert retry_refund(refund_failed, gateway=FakeGateway()) is None  # nothing left


def test_a_retry_that_fails_again_changes_nothing(refund_failed):
    result = retry_refund(refund_failed, gateway=FakeGateway(refund_fails=True))

    assert result.failure_code == "refund_failed"
    assert payment_status(refund_failed) == Payment.Status.SUCCEEDED


def test_only_cancelled_orders_are_refunded(paid):
    with pytest.raises(OrderNotFulfillableError):
        retry_refund(paid, gateway=FakeGateway())

    assert payment_status(paid) == Payment.Status.SUCCEEDED


# --- the command -------------------------------------------------------------------


def test_command_refunds_every_order_awaiting_one(refund_failed, capsys):
    call_command("retry_refunds")  # the configured test-card gateway refunds

    assert f"Refunded {refund_failed.number}" in capsys.readouterr().out
    assert payment_status(refund_failed) == Payment.Status.REFUNDED


def test_command_fails_loudly_while_a_refund_keeps_failing(refund_failed):
    with (
        mock.patch(
            "apps.payments.services.get_gateway", return_value=FakeGateway(refund_fails=True)
        ),
        pytest.raises(CommandError, match=refund_failed.number),
    ):
        call_command("retry_refunds")


# --- the admin button --------------------------------------------------------------


def logged_in(client, staff, *permissions):
    staff.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_order", *permissions])
    )
    client.force_login(staff)
    return client


def test_staff_who_may_cancel_paid_orders_see_and_use_the_button(client, staff, refund_failed):
    logged_in(client, staff, "cancel_paid_order")
    page = reverse("admin:orders_order_change", args=[refund_failed.pk])
    button = reverse("admin:orders_order_retry_refund", args=[refund_failed.pk])
    assert button in client.get(page).content.decode()

    response = client.post(button, follow=True)

    assert "The payment has been refunded." in response.content.decode()
    assert payment_status(refund_failed) == Payment.Status.REFUNDED
    assert button not in client.get(page).content.decode()


def test_the_button_needs_the_cancel_paid_permission(client, staff, refund_failed):
    logged_in(client, staff, "fulfil_order")
    button = reverse("admin:orders_order_retry_refund", args=[refund_failed.pk])

    assert (
        button
        not in client.get(
            reverse("admin:orders_order_change", args=[refund_failed.pk])
        ).content.decode()
    )
    assert client.post(button).status_code == 403
    assert payment_status(refund_failed) == Payment.Status.SUCCEEDED
