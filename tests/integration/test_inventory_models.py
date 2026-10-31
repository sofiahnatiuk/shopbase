"""Database guarantees for stock: CHECK constraints and the append-only ledger trigger."""

import uuid

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.inventory.models import Reservation, StockItem, StockMovement
from apps.inventory.services import receive_stock

pytestmark = pytest.mark.django_db


@pytest.fixture
def stock(make_product):
    return receive_stock(make_product(), 10)


def violates(callable_):
    with pytest.raises(IntegrityError), transaction.atomic():
        callable_()


@pytest.mark.parametrize(
    ("on_hand", "reserved"),
    [(-1, 0), (5, -1), (5, 6)],
    ids=["negative-on-hand", "negative-reserved", "reserved-above-on-hand"],
)
def test_check_constraints_reject_impossible_stock(stock, on_hand, reserved):
    violates(
        lambda: StockItem.objects.filter(pk=stock.pk).update(on_hand=on_hand, reserved=reserved)
    )


def test_a_movement_must_change_something(stock):
    violates(lambda: StockMovement.objects.create(stock_item=stock, kind="adjustment"))


def test_reservation_quantity_must_be_positive_and_one_line_per_product(make_product):
    product = make_product()
    token = uuid.uuid4()
    now = timezone.now()
    fields = {"token": token, "product": product, "created_at": now, "expires_at": now}

    violates(lambda: Reservation.objects.create(quantity=0, **fields))
    Reservation.objects.create(quantity=1, **fields)
    violates(lambda: Reservation.objects.create(quantity=1, **fields))


# --- append-only ledger (raw SQL trigger) -----------------------------------------


def test_ledger_rows_cannot_be_updated(stock):
    movement = StockMovement.objects.get(stock_item=stock)

    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        StockMovement.objects.filter(pk=movement.pk).update(on_hand_delta=999)


def test_ledger_rows_cannot_be_deleted(stock):
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        StockMovement.objects.filter(stock_item=stock).delete()


def test_the_trigger_also_stops_raw_sql(stock):
    """Protection lives in the database, so it holds outside Django too."""
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM inventory_stockmovement WHERE stock_item_id = %s", [stock.pk])

    assert StockMovement.objects.filter(stock_item=stock).count() == 1
