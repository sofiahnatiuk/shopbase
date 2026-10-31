"""The pay form on the order page."""

import pytest
from django.urls import reverse

from apps.orders.models import Order
from apps.orders.services import place_order

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", "x")


@pytest.fixture
def order(client, customer, make_product):
    tea = stock(make_product(name="Tea", price="19.99"), 10)
    fill_cart(customer, (tea, 1))
    client.force_login(customer)
    return place_order(customer, checkout(give_address(customer)))


def pay(client, order, **data):
    data = {"gateway": "test_card", "scenario": "approve", **data}
    return client.post(reverse("orders:pay", args=[order.number]), data, follow=True)


def test_order_page_offers_payment_without_any_card_fields(client, order):
    content = client.get(reverse("orders:detail", args=[order.number])).content.decode()

    assert (
        "Pay now" in content and "Card (test mode)" in content and "Wallet (test mode)" in content
    )
    assert "Test mode: simulate" in content
    for card_field in ("card_number", "cvv", "cvc", "expiry"):
        assert card_field not in content.lower()


@pytest.mark.parametrize(
    ("scenario", "message", "status"),
    [
        ("approve", "Payment received. Thank you!", Order.Status.PAID),
        (
            "decline",
            "The payment was declined. Your items stay reserved",
            Order.Status.PENDING_PAYMENT,
        ),
        ("error", "The payment service did not respond.", Order.Status.PENDING_PAYMENT),
    ],
)
def test_paying_shows_the_outcome(client, order, scenario, message, status):
    response = pay(client, order, scenario=scenario)

    assert message in response.content.decode()
    assert Order.objects.get(pk=order.pk).status == status


def test_paid_order_lists_the_payment_and_offers_no_pay_form(client, order):
    response = pay(client, order)

    content = response.content.decode()
    assert "Succeeded" in content
    assert "Pay now" not in content


def test_paying_twice_is_refused_politely(client, order):
    pay(client, order)

    assert "cannot be paid any more" in pay(client, order).content.decode()


@pytest.mark.parametrize("data", [{"gateway": "real_bank"}, {"scenario": "steal"}])
def test_invalid_choices_change_nothing(client, order, data):
    response = pay(client, order, **data)

    assert "Choose a payment method." in response.content.decode()
    assert not order.payments.exists()


def test_other_customers_cannot_pay_or_see_the_order(client, order, django_user_model):
    client.force_login(django_user_model.objects.create_user("bob@example.com", "x"))

    assert (
        client.post(
            reverse("orders:pay", args=[order.number]), {"gateway": "test_card"}
        ).status_code
        == 404
    )


def test_pay_needs_post(client, order):
    assert client.get(reverse("orders:pay", args=[order.number])).status_code == 405


def test_staff_see_payments_read_only(client, order, django_user_model):
    pay(client, order)
    client.force_login(django_user_model.objects.create_superuser("root@example.com", "x"))

    assert client.get(reverse("admin:payments_payment_changelist")).status_code == 200
    assert (
        "Succeeded"
        in client.get(reverse("admin:orders_order_change", args=[order.pk])).content.decode()
    )
    assert client.get(reverse("admin:payments_payment_add")).status_code == 403
