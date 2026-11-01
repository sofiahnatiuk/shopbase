"""Staff actions on orders in the admin: permissions, buttons, forms, bulk actions."""

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse

from apps.orders.models import Order
from apps.orders.schemas import PayCommand
from apps.orders.services import pack_order, pay_order, place_order, ship_order
from apps.shipping.models import Shipment
from tests.fakes.payments import FakeGateway

from .orders_helpers import checkout, fill_cart, give_address, stock

pytestmark = pytest.mark.django_db


@pytest.fixture
def tea(make_product):
    return stock(make_product(name="Tea", price="19.99"), 20)


def new_paid_order(django_user_model, tea, email="jane@example.com"):
    customer = django_user_model.objects.filter(
        email=email
    ).first() or django_user_model.objects.create_user(email, "x")
    fill_cart(customer, (tea, 1))
    order = place_order(customer, checkout(give_address(customer)))
    pay_order(order, PayCommand(gateway="test_card"), gateway=FakeGateway())
    return Order.objects.get(pk=order.pk)


@pytest.fixture
def paid(django_user_model, tea):
    return new_paid_order(django_user_model, tea)


def staff_client(client, django_user_model, *permissions):
    user = django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)
    view = Permission.objects.get(codename="view_order")
    user.user_permissions.add(view, *Permission.objects.filter(codename__in=permissions))
    client.force_login(user)
    return client


def change_page(client, order):
    return client.get(reverse("admin:orders_order_change", args=[order.pk])).content.decode()


def url(name, order):
    return reverse(f"admin:orders_order_{name}", args=[order.pk])


# --- permissions -------------------------------------------------------------------


def test_view_only_staff_see_no_buttons_and_are_refused(client, django_user_model, paid):
    staff_client(client, django_user_model)

    content = change_page(client, paid)

    assert "Mark packed" not in content
    assert "Cancel and refund" not in content
    for name in ("pack", "ship", "deliver", "cancel"):
        assert client.post(url(name, paid)).status_code == 403


def test_fulfilment_staff_can_pack_but_not_cancel(client, django_user_model, paid):
    staff_client(client, django_user_model, "fulfil_order")

    content = change_page(client, paid)
    assert "Mark packed" in content
    assert "Cancel and refund" not in content

    client.post(url("pack", paid))
    assert Shipment.objects.get(order=paid).status == "packed"
    assert client.get(url("cancel", paid)).status_code == 403


def test_customers_cannot_reach_the_admin_actions(client, paid):
    client.force_login(paid.user)

    response = client.post(url("pack", paid))

    assert response.status_code == 302  # to the admin login page
    assert Shipment.objects.get(order=paid).status == "pending"


# --- the buttons follow the status -------------------------------------------------


def test_buttons_follow_the_workflow(client, django_user_model, paid):
    staff_client(client, django_user_model, "fulfil_order", "cancel_paid_order")

    assert "Mark packed" in change_page(client, paid)

    client.post(url("pack", paid))
    content = change_page(client, paid)
    assert "Ship…" in content
    assert "Mark packed" not in content

    client.post(url("ship", paid), {"tracking_number": "UA987"})
    content = change_page(client, paid)
    assert "Mark delivered" in content
    assert "Cancel and refund" not in content

    client.post(url("deliver", paid))
    assert Order.objects.get(pk=paid.pk).status == Order.Status.DELIVERED


def test_ship_form_requires_a_tracking_number(client, django_user_model, paid):
    staff_client(client, django_user_model, "fulfil_order")
    pack_order(paid, actor=None)

    assert "Tracking number" in client.get(url("ship", paid)).content.decode()
    response = client.post(url("ship", paid), {"tracking_number": ""})

    assert response.status_code == 200  # the form again, with an error
    assert Order.objects.get(pk=paid.pk).status == Order.Status.PAID


def test_cancel_form_refunds_with_the_staff_members_reason(client, django_user_model, paid):
    staff_client(client, django_user_model, "cancel_paid_order")

    response = client.post(
        url("cancel", paid), {"reason": "Out of stock in the warehouse"}, follow=True
    )

    assert "Order cancelled." in response.content.decode()
    order = Order.objects.get(pk=paid.pk)
    assert order.status == Order.Status.CANCELLED
    assert order.payments.get().status == "refunded"
    assert order.history.last().actor.email == "staff@example.com"


def test_a_wrong_status_shows_an_error_instead_of_failing(client, django_user_model, paid):
    staff_client(client, django_user_model, "fulfil_order")

    response = client.post(url("deliver", paid), follow=True)  # not shipped yet

    assert response.status_code == 200
    assert "cannot be done for an order with status “Paid”" in response.content.decode()


# --- bulk actions and the list -----------------------------------------------------


def test_bulk_mark_packed_skips_orders_in_the_wrong_status(client, django_user_model, tea):
    first = new_paid_order(django_user_model, tea)
    second = new_paid_order(django_user_model, tea, "bob@example.com")
    pack_order(second, actor=None)
    staff_client(client, django_user_model, "fulfil_order")

    response = client.post(
        reverse("admin:orders_order_changelist"),
        {"action": "mark_packed", "_selected_action": [first.pk, second.pk]},
        follow=True,
    )

    content = response.content.decode()
    assert "1 order marked packed." in content
    assert f"Skipped (not in the right status): {second.number}" in content


def test_bulk_actions_are_hidden_without_the_permission(client, django_user_model, paid):
    staff_client(client, django_user_model)

    content = client.get(reverse("admin:orders_order_changelist")).content.decode()

    assert "mark_packed" not in content


def test_order_list_has_the_sticky_header_stylesheet_and_bounded_queries(
    client, django_user_model, tea, django_assert_max_num_queries
):
    for number in range(6):
        new_paid_order(django_user_model, tea, f"c{number}@example.com")
    staff_client(client, django_user_model, "fulfil_order")

    with django_assert_max_num_queries(12):
        response = client.get(reverse("admin:orders_order_changelist"))

    content = response.content.decode()
    assert "/static/css/admin.css" in content
    assert content.count("Pending") >= 6  # shipment column, loaded with select_related


def test_customer_order_page_shows_tracking(client, django_user_model, paid):
    pack_order(paid, actor=None)
    ship_order(paid, "UA555", actor=None)
    client.force_login(paid.user)

    content = client.get(reverse("orders:detail", args=[paid.number])).content.decode()

    assert "Tracking number" in content
    assert "UA555" in content
    assert "Shipped on" in content


def test_the_two_status_filters_have_different_titles(client, django_user_model, paid):
    """Found in the browser check: both filters read "By status"."""
    staff_client(client, django_user_model)

    content = client.get(reverse("admin:orders_order_changelist")).content.decode()

    assert "By shipment status" in content
