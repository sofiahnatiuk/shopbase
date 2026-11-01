"""Checkout page and the customer's order pages."""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.inventory.exceptions import InsufficientStockError
from apps.inventory.models import StockItem
from apps.inventory.services import reserve
from apps.orders.models import Coupon, Order
from apps.orders.services import cancel_order, place_order
from tests.fakes.clock import FakeClock

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db

CHECKOUT = "orders:checkout"


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", "x")


@pytest.fixture
def tea(make_product):
    return stock(make_product(name="Tea", sku="TEA-1", price="19.99"), 10)


@pytest.fixture
def ready(client, customer, tea):
    """Logged in, an address, two teas in the cart."""
    address = give_address(customer)
    fill_cart(customer, (tea, 2))
    client.force_login(customer)
    return address


def checkout_key(response):
    return re.search(r'name="checkout_key" value="([0-9a-f-]+)"', response.content.decode()).group(
        1
    )


def post_checkout(client, address, key, **extra):
    data = {"address": address.pk, "coupon_code": "", "checkout_key": key, "place_order": "1"}
    data.update(extra)
    return client.post(reverse(CHECKOUT), data)


# --- checkout page -----------------------------------------------------------------


def test_checkout_requires_login(client):
    response = client.get(reverse(CHECKOUT))

    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:login"))


def test_empty_cart_is_sent_back_to_the_cart(client, customer):
    client.force_login(customer)

    assert client.get(reverse(CHECKOUT)).url == reverse("cart:detail")


def test_checkout_page_preselects_the_default_address(client, ready):
    response = client.get(reverse(CHECKOUT))

    content = response.content.decode()
    assert response.status_code == 200
    assert f'value="{ready.pk}"' in content
    assert "checked" in content
    assert "39.98" in content


def test_placing_an_order_redirects_to_it(client, ready):
    key = checkout_key(client.get(reverse(CHECKOUT)))

    response = post_checkout(client, ready, key)

    order = Order.objects.get()
    assert response.url == reverse("orders:detail", args=[order.number])
    assert order.total == Decimal("39.98")


def test_double_submit_of_the_same_page_places_one_order(client, ready):
    key = checkout_key(client.get(reverse(CHECKOUT)))

    first = post_checkout(client, ready, key)
    second = post_checkout(client, ready, key)

    assert Order.objects.count() == 1
    assert first.url == second.url


def test_coupon_preview_shows_the_discount_without_placing(client, ready):
    Coupon.objects.create(
        code="SPRING",
        kind="percent",
        value=Decimal("10"),
        valid_from=timezone.now() - timedelta(days=1),
    )
    key = checkout_key(client.get(reverse(CHECKOUT)))

    response = client.post(
        reverse(CHECKOUT),
        {"address": ready.pk, "coupon_code": "spring", "checkout_key": key, "check_coupon": "1"},
    )

    content = response.content.decode()
    assert "Coupon SPRING" in content
    assert "35.98" in content
    assert not Order.objects.exists()


def test_unknown_coupon_is_shown_as_a_form_error(client, ready):
    key = checkout_key(client.get(reverse(CHECKOUT)))

    response = post_checkout(client, ready, key, coupon_code="NOPE")

    assert response.status_code == 200
    assert "This coupon code does not exist." in response.content.decode()
    assert not Order.objects.exists()


def test_stock_taken_meanwhile_goes_back_to_the_cart_with_a_message(client, ready, tea):
    key = checkout_key(client.get(reverse(CHECKOUT)))
    reserve({tea.pk: 9})  # someone else checks out first

    response = client.post(
        reverse(CHECKOUT),
        {"address": ready.pk, "coupon_code": "", "checkout_key": key, "place_order": "1"},
        follow=True,
    )

    assert response.redirect_chain[-1][0] == reverse("cart:detail")
    assert "need your attention first" in response.content.decode()


def test_customer_without_an_address_is_told_to_add_one(client, customer, tea):
    fill_cart(customer, (tea, 1))
    client.force_login(customer)

    content = client.get(reverse(CHECKOUT)).content.decode()

    assert "You have no delivery address yet." in content


# --- order pages -------------------------------------------------------------------


@pytest.fixture
def order(customer, ready):
    return place_order(customer, checkout(ready))


def test_order_list_and_detail(client, order):
    assert order.number in client.get(reverse("orders:list")).content.decode()

    content = client.get(reverse("orders:detail", args=[order.number])).content.decode()
    assert "Awaiting payment" in content
    assert "Order placed" in content
    assert "vul. Khreshchatyk 22" in content


def test_other_customers_orders_are_not_found(client, order, django_user_model):
    client.force_login(django_user_model.objects.create_user("bob@example.com", "x"))

    assert client.get(reverse("orders:detail", args=[order.number])).status_code == 404
    assert client.post(reverse("orders:cancel", args=[order.number])).status_code == 404
    assert order.number not in client.get(reverse("orders:list")).content.decode()


def test_customer_can_cancel_an_unpaid_order(client, order, tea):
    response = client.post(reverse("orders:cancel", args=[order.number]), follow=True)

    assert "The order has been cancelled." in response.content.decode()
    assert Order.objects.get(pk=order.pk).status == Order.Status.CANCELLED
    assert StockItem.objects.get(product=tea).reserved == 0


def test_order_detail_query_count(client, order, django_assert_max_num_queries):
    # Session, user, cart count in the header, order + shipment, items, history, payments.
    with django_assert_max_num_queries(7):
        client.get(reverse("orders:detail", args=[order.number]))


def test_staff_see_orders_read_only(client, order, django_user_model):
    client.force_login(django_user_model.objects.create_superuser("root@example.com", "x"))

    response = client.get(reverse("admin:orders_order_change", args=[order.pk]))

    assert response.status_code == 200
    assert "vul. Khreshchatyk 22" in response.content.decode()
    assert client.get(reverse("admin:orders_order_add")).status_code == 403


def test_stock_lost_in_the_last_instant_is_reported_as_sold_out(client, ready, monkeypatch):
    """The race between the cart check and the reservation (see test_orders_concurrency)."""

    def sold_out(*args, **kwargs):
        raise InsufficientStockError({1: 0})

    monkeypatch.setattr("apps.orders.services.reserve", sold_out)
    key = checkout_key(client.get(reverse(CHECKOUT)))

    response = post_checkout(client, ready, key)

    assert response.url == reverse("cart:detail")
    assert "sold out while you were checking out" in client.get(response.url).content.decode()
    assert not Order.objects.exists()


def test_address_choices_show_the_address_not_an_internal_label(client, ready):
    """Found in the browser check: the radio labels read "Address 1 of user 1"."""
    content = client.get(reverse(CHECKOUT)).content.decode()

    assert "Jane Doe, vul. Khreshchatyk 22, apt. 5, 01001, Kyiv" in content
    assert "of user" not in content


def test_timeline_wording(client, customer, ready):
    """Steps within a minute read "less than a minute later", not "0 minutes later"."""
    clock = FakeClock()
    order = place_order(customer, checkout(ready), clock=clock)
    clock.advance(seconds=20)
    cancel_order(order, reason="Changed my mind", clock=clock)

    content = client.get(reverse("orders:detail", args=[order.number])).content.decode()

    assert "less than a minute later" in content
    assert "0 minutes later" not in content
