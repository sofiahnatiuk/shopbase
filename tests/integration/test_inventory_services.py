"""Stock services: receiving, adjusting, reserving, committing, releasing and expiry."""

import uuid
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from apps.inventory.exceptions import (
    InsufficientStockError,
    ReservationNotActiveError,
    ReservationNotFoundError,
    StockAdjustmentError,
)
from apps.inventory.models import Reservation, StockItem, StockMovement
from apps.inventory.selectors import available_quantities, stock_mismatches
from apps.inventory.services import (
    adjust_stock,
    commit_reservation,
    expire_reservations,
    receive_stock,
    release_reservation,
    reserve,
)
from tests.fakes.clock import FakeClock

pytestmark = pytest.mark.django_db

Kind = StockMovement.Kind
Status = Reservation.Status


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def tea(make_product):
    product = make_product(name="Tea")
    receive_stock(product, 10)
    return product


@pytest.fixture
def mug(make_product):
    product = make_product(name="Mug")
    receive_stock(product, 3)
    return product


def stock(product):
    item = StockItem.objects.get(product=product)
    return item.on_hand, item.reserved


def kinds(product):
    return list(
        StockMovement.objects.filter(stock_item__product=product)
        .order_by("id")
        .values_list("kind", flat=True)
    )


@pytest.fixture(autouse=True)
def ledger_stays_consistent():
    """After every test in this file, stock must still match the ledger and reservations."""
    yield
    assert stock_mismatches() == []


# --- receiving and adjusting -------------------------------------------------------


def test_receiving_creates_the_stock_item_and_a_restock_movement(make_product, django_user_model):
    product = make_product()
    staff = django_user_model.objects.create_user("staff@example.com", "x", is_staff=True)

    receive_stock(product, 5, actor=staff, note="Delivery 42")
    receive_stock(product, 2)

    assert stock(product) == (7, 0)
    first = StockMovement.objects.filter(stock_item__product=product).order_by("id").first()
    assert (first.kind, first.on_hand_delta, first.actor, first.note) == (
        Kind.RESTOCK,
        5,
        staff,
        "Delivery 42",
    )


@pytest.mark.parametrize("quantity", [0, -1])
def test_receiving_needs_a_positive_quantity(make_product, quantity):
    with pytest.raises(ValueError, match="quantity must be positive"):
        receive_stock(make_product(), quantity)


def test_adjusting_down_and_up(tea):
    adjust_stock(tea, -4, note="Damaged")
    adjust_stock(tea, 1, note="Found in stocktake")

    assert stock(tea) == (7, 0)
    assert kinds(tea) == [Kind.RESTOCK, Kind.ADJUSTMENT, Kind.ADJUSTMENT]


def test_adjusting_cannot_remove_reserved_units(tea):
    reserve({tea.pk: 8})

    with pytest.raises(StockAdjustmentError, match="Only 2 unreserved"):
        adjust_stock(tea, -3)

    assert stock(tea) == (10, 8)


# --- reserving ---------------------------------------------------------------------


def test_reserving_holds_units_until_the_reservation_time(tea, mug, clock):
    result = reserve({tea.pk: 2, mug.pk: 3}, clock=clock)

    assert stock(tea) == (10, 2)
    assert stock(mug) == (3, 3)
    assert available_quantities([tea.pk, mug.pk]) == {tea.pk: 8, mug.pk: 0}
    lines = Reservation.objects.filter(token=result.token)
    assert {(line.product_id, line.quantity, line.status) for line in lines} == {
        (tea.pk, 2, Status.ACTIVE),
        (mug.pk, 3, Status.ACTIVE),
    }
    assert result.expires_at == clock.now() + timedelta(minutes=30)
    movement = StockMovement.objects.filter(kind=Kind.RESERVE).first()
    assert movement.reference == str(result.token)


def test_reserving_is_all_or_nothing(tea, mug, make_product):
    no_stock_row = make_product(name="Never stocked")

    with pytest.raises(InsufficientStockError) as error:
        reserve({tea.pk: 2, mug.pk: 4, no_stock_row.pk: 1})

    # Every short product is reported with what is left, so the cart can show it all at once.
    assert error.value.shortages == {mug.pk: 3, no_stock_row.pk: 0}
    assert stock(tea) == (10, 0)
    assert not Reservation.objects.exists()


def test_available_units_shrink_as_reservations_are_made(tea):
    reserve({tea.pk: 6})

    with pytest.raises(InsufficientStockError) as error:
        reserve({tea.pk: 5})

    assert error.value.shortages == {tea.pk: 4}


@pytest.mark.parametrize("lines", [{}, {1: 0}, {1: -2}])
def test_invalid_reservation_requests(lines):
    with pytest.raises(ValueError, match=r"nothing to reserve|quantities must be positive"):
        reserve(lines)


@override_settings(INVENTORY_RESERVATION_MINUTES=5)
def test_reservation_time_comes_from_settings(tea, clock):
    result = reserve({tea.pk: 1}, clock=clock)

    assert (result.expires_at - clock.now()).total_seconds() == 300


# --- committing and releasing ------------------------------------------------------


def test_commit_sells_the_units(tea):
    token = reserve({tea.pk: 4}).token

    commit_reservation(token)

    assert stock(tea) == (6, 0)
    assert set(Reservation.objects.values_list("status", flat=True)) == {Status.COMMITTED}
    assert kinds(tea)[-1] == Kind.SALE


def test_commit_twice_does_nothing_the_second_time(tea):
    token = reserve({tea.pk: 4}).token
    commit_reservation(token)
    movements = StockMovement.objects.count()

    commit_reservation(token)  # e.g. a payment callback delivered twice

    assert stock(tea) == (6, 0)
    assert StockMovement.objects.count() == movements


def test_release_returns_the_units_and_is_idempotent(tea):
    token = reserve({tea.pk: 4}).token

    release_reservation(token)
    release_reservation(token)

    assert stock(tea) == (10, 0)
    assert kinds(tea) == [Kind.RESTOCK, Kind.RESERVE, Kind.RELEASE]


def test_a_released_reservation_cannot_be_committed(tea):
    token = reserve({tea.pk: 4}).token
    release_reservation(token)

    with pytest.raises(ReservationNotActiveError) as error:
        commit_reservation(token)

    assert error.value.status == Status.RELEASED
    assert stock(tea) == (10, 0)


def test_a_committed_reservation_cannot_be_released(tea):
    token = reserve({tea.pk: 4}).token
    commit_reservation(token)

    with pytest.raises(ReservationNotActiveError):
        release_reservation(token)


def test_unknown_tokens_are_reported():
    with pytest.raises(ReservationNotFoundError):
        commit_reservation(uuid.uuid4())


# --- expiry ------------------------------------------------------------------------


def test_nothing_expires_before_its_time(tea, clock):
    reserve({tea.pk: 4}, clock=clock)
    clock.advance(minutes=29)

    assert expire_reservations(clock=clock) == []
    assert stock(tea) == (10, 4)


def test_expiry_returns_the_units_of_overdue_reservations_only(tea, mug, clock):
    old = reserve({tea.pk: 4, mug.pk: 1}, clock=clock).token
    clock.advance(minutes=20)
    recent = reserve({tea.pk: 1}, clock=clock).token
    clock.advance(minutes=10)

    assert expire_reservations(clock=clock) == [old]

    assert stock(tea) == (10, 1)
    assert stock(mug) == (3, 0)
    assert set(Reservation.objects.filter(token=old).values_list("status", flat=True)) == {
        Status.EXPIRED
    }
    assert Reservation.objects.get(token=recent).status == Status.ACTIVE
    assert kinds(mug)[-1] == Kind.EXPIRE


def test_an_overdue_reservation_can_still_be_committed_before_the_job_runs(tea, clock):
    """Its units are still held, so selling them is correct (payment arrived just late)."""
    token = reserve({tea.pk: 4}, clock=clock).token
    clock.advance(hours=1)

    commit_reservation(token)

    assert stock(tea) == (6, 0)
    assert expire_reservations(clock=clock) == []


def test_an_expired_reservation_cannot_be_committed(tea, clock):
    token = reserve({tea.pk: 4}, clock=clock).token
    clock.advance(minutes=31)
    expire_reservations(clock=clock)

    with pytest.raises(ReservationNotActiveError) as error:
        commit_reservation(token)

    assert error.value.status == Status.EXPIRED


# --- consistency check -------------------------------------------------------------


def test_check_command_passes_when_everything_matches(tea, capsys):
    reserve({tea.pk: 2})

    call_command("check_stock_ledger")

    assert "matches" in capsys.readouterr().out


def test_check_finds_changes_made_outside_the_services(tea, mug, capsys):
    # A direct UPDATE: allowed for stock items, but it bypasses the ledger.
    StockItem.objects.filter(product=tea).update(on_hand=50)
    StockItem.objects.filter(product=mug).update(reserved=1)

    mismatches = {(m.product_id, m.field, m.stored, m.expected) for m in stock_mismatches()}

    assert mismatches == {
        (tea.pk, "on_hand", 50, 10),
        (mug.pk, "reserved", 1, 0),
        (mug.pk, "reserved vs reservations", 1, 0),
    }
    with pytest.raises(CommandError, match="3 stock mismatch"):
        call_command("check_stock_ledger")
    # Put things back so the autouse consistency check passes.
    StockItem.objects.filter(product=tea).update(on_hand=10)
    StockItem.objects.filter(product=mug).update(reserved=0)


def test_available_quantities_is_one_query(tea, mug, make_product, django_assert_num_queries):
    unknown = make_product(name="Not stocked")

    with django_assert_num_queries(1):
        found = available_quantities([tea.pk, mug.pk, unknown.pk])

    assert found == {tea.pk: 10, mug.pk: 3, unknown.pk: 0}
