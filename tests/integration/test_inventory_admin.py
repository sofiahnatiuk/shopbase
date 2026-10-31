"""Stock admin: changes go through the services; history is read-only."""

import pytest
from django.urls import reverse

from apps.inventory.models import Reservation, StockItem, StockMovement
from apps.inventory.services import receive_stock, reserve

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(django_user_model):
    return django_user_model.objects.create_superuser("root@example.com", "Tr1cky-passw0rd-xyz")


@pytest.fixture
def staff_client(client, staff):
    client.force_login(staff)
    return client


def change(staff_client, item, **data):
    return staff_client.post(
        reverse("admin:inventory_stockitem_change", args=[item.pk]),
        {"change": "", "change_kind": "restock", "note": "", **data},
    )


def test_adding_stock_for_a_product_records_a_restock_by_the_staff_member(
    staff_client, staff, make_product
):
    product = make_product()

    response = staff_client.post(
        reverse("admin:inventory_stockitem_add"),
        {"product": product.pk, "change": "12", "change_kind": "restock", "note": "Delivery"},
    )

    assert response.status_code == 302
    item = StockItem.objects.get(product=product)
    assert (item.on_hand, item.reserved) == (12, 0)
    movement = item.movements.get()
    assert (movement.kind, movement.on_hand_delta, movement.actor, movement.note) == (
        "restock",
        12,
        staff,
        "Delivery",
    )


def test_adjustment_removes_units(staff_client, make_product):
    item = receive_stock(make_product(), 10)

    change(staff_client, item, change="-3", change_kind="adjustment", note="Broken")

    assert StockItem.objects.get(pk=item.pk).on_hand == 7
    assert item.movements.order_by("-id").first().kind == "adjustment"


def test_cannot_remove_reserved_units(staff_client, make_product):
    product = make_product()
    item = receive_stock(product, 10)
    reserve({product.pk: 8})

    response = change(staff_client, item, change="-5", change_kind="adjustment")

    assert response.status_code == 200
    assert "Only 2 unreserved units" in response.content.decode()
    assert StockItem.objects.get(pk=item.pk).on_hand == 10


def test_a_restock_cannot_be_negative(staff_client, make_product):
    item = receive_stock(make_product(), 10)

    response = change(staff_client, item, change="-1", change_kind="restock")

    assert "use an adjustment" in response.content.decode()


def test_saving_without_a_change_writes_nothing(staff_client, make_product):
    item = receive_stock(make_product(), 10)

    change(staff_client, item)

    assert item.movements.count() == 1


def test_saving_does_not_overwrite_quantities_changed_meanwhile(staff_client, make_product):
    """The form's numbers may be stale; saving must not write them back."""
    product = make_product()
    item = receive_stock(product, 10)
    reserve({product.pk: 4})  # happens while the admin page is open

    change(staff_client, item, note="no change")

    assert StockItem.objects.get(pk=item.pk).reserved == 4


@pytest.mark.parametrize("model", [StockMovement, Reservation])
def test_history_and_reservations_are_read_only(staff_client, make_product, model):
    product = make_product()
    receive_stock(product, 5)
    token = reserve({product.pk: 1}).token
    row = model.objects.first()
    name = model._meta.model_name

    assert staff_client.get(reverse(f"admin:inventory_{name}_changelist")).status_code == 200
    assert staff_client.get(reverse(f"admin:inventory_{name}_add")).status_code == 403
    assert (
        staff_client.post(reverse(f"admin:inventory_{name}_delete", args=[row.pk])).status_code
        == 403
    )
    # Searching by a token (or by text that is not one) works.
    for term in (str(token), "not-a-token"):
        assert (
            staff_client.get(reverse(f"admin:inventory_{name}_changelist"), {"q": term}).status_code
            == 200
        )


def test_stock_level_filter(staff_client, make_product):
    plenty = receive_stock(make_product(name="Plenty"), 50)
    low = receive_stock(make_product(name="Low"), 3)
    out_product = make_product(name="Out")
    out = receive_stock(out_product, 2)
    reserve({out_product.pk: 2})

    def listed(level):
        response = staff_client.get(
            reverse("admin:inventory_stockitem_changelist"), {"level": level}
        )
        return {row.pk for row in response.context["cl"].result_list}

    assert listed("out") == {out.pk}
    assert listed("low") == {low.pk}
    assert plenty.pk not in listed("low")
