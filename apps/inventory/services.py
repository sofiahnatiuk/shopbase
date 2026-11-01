"""Every change to stock. Each function runs in one transaction, locks what it changes and
writes a ledger row (StockMovement) per change.

Locking rules (decision D7):
- StockItem rows are locked with SELECT ... FOR UPDATE, always in product-id order. Two
  transactions that need the same rows then queue up instead of deadlocking (A holding 1 and
  waiting for 2 while B holds 2 and waits for 1 cannot happen when both lock 1 first).
- Reservation rows are locked after the stock rows, never before, for the same reason.
- The CHECK constraints on StockItem are the backstop if a bug ever skips these rules.

Functions may be called inside a caller's transaction (checkout will do that); the inner
``atomic`` then becomes a savepoint and the locks last until the outer transaction ends.
"""

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction

from apps.catalog.models import Product
from apps.common.clock import Clock, system_clock

from .exceptions import (
    InsufficientStockError,
    ReservationNotActiveError,
    ReservationNotFoundError,
    StockAdjustmentError,
)
from .models import Reservation, StockItem, StockMovement

logger = logging.getLogger(__name__)

Kind = StockMovement.Kind
Status = Reservation.Status


@dataclass(frozen=True)
class ReservationResult:
    """A new reservation: its token (stored on the order) and when it expires."""

    token: uuid.UUID
    expires_at: datetime


# --- helpers ---------------------------------------------------------------------


def _lock_stock(product_ids) -> dict[int, StockItem]:
    """Lock the stock rows of these products, in product-id order. Missing rows are absent."""
    items = (
        StockItem.objects.select_for_update()
        .filter(product_id__in=product_ids)
        .order_by("product_id")
    )
    return {item.product_id: item for item in items}


def _record(item, kind, *, on_hand=0, reserved=0, reference="", note="", actor=None):
    """Apply a change to a locked stock item and write its ledger row."""
    item.on_hand += on_hand
    item.reserved += reserved
    item.save(update_fields=["on_hand", "reserved", "updated_at"])
    StockMovement.objects.create(
        stock_item=item,
        kind=kind,
        on_hand_delta=on_hand,
        reserved_delta=reserved,
        reference=reference,
        note=note,
        actor=actor,
    )


def _lock_reservation(token) -> tuple[dict[int, StockItem], list[Reservation]]:
    """Lock the stock rows, then the reservation rows, of one reservation token."""
    product_ids = list(Reservation.objects.filter(token=token).values_list("product_id", flat=True))
    if not product_ids:
        raise ReservationNotFoundError(token)
    items = _lock_stock(product_ids)
    lines = list(Reservation.objects.select_for_update().filter(token=token).order_by("product_id"))
    return items, lines


# --- staff changes ---------------------------------------------------------------


@transaction.atomic
def receive_stock(product: Product, quantity: int, *, actor=None, note: str = "") -> StockItem:
    """Goods arrived: add ``quantity`` units on hand."""
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    # get_or_create copes with two first deliveries at once: the unique product_id makes one
    # INSERT fail, and Django then reads the row the other one created.
    StockItem.objects.get_or_create(product=product)
    item = _lock_stock([product.pk])[product.pk]
    _record(item, Kind.RESTOCK, on_hand=quantity, note=note, actor=actor)
    logger.info("Stock received: product id=%s quantity=%s", product.pk, quantity)
    return item


@transaction.atomic
def adjust_stock(product: Product, delta: int, *, actor=None, note: str = "") -> StockItem:
    """Correct the count (stocktake, damage, loss). Cannot go below the reserved units."""
    if delta == 0:
        raise ValueError("delta must not be zero")
    StockItem.objects.get_or_create(product=product)
    item = _lock_stock([product.pk])[product.pk]
    if item.on_hand + delta < item.reserved:
        raise StockAdjustmentError(
            f"Only {item.available} unreserved units can be removed "
            f"({item.on_hand} on hand, {item.reserved} reserved)."
        )
    _record(item, Kind.ADJUSTMENT, on_hand=delta, note=note, actor=actor)
    logger.info("Stock adjusted: product id=%s delta=%s", product.pk, delta)
    return item


@transaction.atomic
def set_on_hand(product: Product, target: int, *, actor=None, note: str = "") -> int:
    """Make the units on hand equal a counted number (stocktake, product import).

    Recorded as an ADJUSTMENT of the difference, worked out under the row lock so a checkout
    running at the same moment cannot make it wrong. Returns the difference (0 = no change,
    nothing recorded). Cannot go below the reserved units.
    """
    if target < 0:
        raise ValueError("target must not be negative")
    StockItem.objects.get_or_create(product=product)
    item = _lock_stock([product.pk])[product.pk]
    delta = target - item.on_hand
    if delta == 0:
        return 0
    if target < item.reserved:
        raise StockAdjustmentError(
            f"{item.reserved} units are reserved for open orders; on hand cannot be {target}."
        )
    _record(item, Kind.ADJUSTMENT, on_hand=delta, note=note, actor=actor)
    logger.info("Stock set: product id=%s on hand=%s (%+d)", product.pk, target, delta)
    return delta


@transaction.atomic
def return_sold_units(lines: Mapping[int, int], *, reference: str, actor=None) -> None:
    """Put sold units back on hand: ``lines`` maps product id -> quantity.

    For a sale that is undone before the goods left, e.g. staff cancelling a paid order that
    was not shipped. A RETURN movement rather than a RESTOCK, so reports can tell undone sales
    from new deliveries. ``reference`` is free text such as an order number: inventory still
    knows nothing about orders (D8).
    """
    if any(quantity <= 0 for quantity in lines.values()):
        raise ValueError("quantities must be positive")
    items = _lock_stock(lines)
    for product_id, quantity in sorted(lines.items()):
        _record(items[product_id], Kind.RETURN, on_hand=quantity, reference=reference, actor=actor)
    logger.info("Sold units returned: reference=%s lines=%s", reference, len(lines))


# --- checkout --------------------------------------------------------------------


@transaction.atomic
def reserve(
    lines: Mapping[int, int], *, token: uuid.UUID | None = None, clock: Clock = system_clock
) -> ReservationResult:
    """Hold stock for a checkout: ``lines`` maps product id -> quantity.

    All or nothing: every line is checked before anything is reserved, and if any is short,
    ``InsufficientStockError`` lists every short product and nothing changes.
    """
    if not lines:
        raise ValueError("nothing to reserve")
    if any(quantity <= 0 for quantity in lines.values()):
        raise ValueError("quantities must be positive")

    items = _lock_stock(lines)
    shortages = {
        product_id: items[product_id].available if product_id in items else 0
        for product_id, quantity in sorted(lines.items())
        if product_id not in items or items[product_id].available < quantity
    }
    if shortages:
        raise InsufficientStockError(shortages)

    token = token or uuid.uuid4()
    now = clock.now()
    expires_at = now + timedelta(minutes=settings.INVENTORY_RESERVATION_MINUTES)
    for product_id, quantity in sorted(lines.items()):
        Reservation.objects.create(
            token=token,
            product_id=product_id,
            quantity=quantity,
            created_at=now,
            expires_at=expires_at,
        )
        _record(items[product_id], Kind.RESERVE, reserved=quantity, reference=str(token))
    logger.info("Stock reserved: token=%s lines=%s", token, len(lines))
    return ReservationResult(token=token, expires_at=expires_at)


@transaction.atomic
def commit_reservation(token: uuid.UUID) -> None:
    """Payment succeeded: the reserved units are sold and leave the warehouse.

    Safe to call again for the same token (a retried payment callback does nothing).
    An active reservation can be committed even shortly after ``expires_at`` if the expiry
    job has not run yet: its units are still held, so selling them is correct. A released or
    expired one raises ``ReservationNotActiveError``: its units may already be sold to
    someone else, and the order must decide what to do (for example refund).
    """
    items, lines = _lock_reservation(token)
    if all(line.status == Status.COMMITTED for line in lines):
        return
    for line in lines:
        if line.status != Status.ACTIVE:
            raise ReservationNotActiveError(token, line.status)
    for line in lines:
        _record(
            items[line.product_id],
            Kind.SALE,
            on_hand=-line.quantity,
            reserved=-line.quantity,
            reference=str(token),
        )
        line.status = Status.COMMITTED
        line.save(update_fields=["status"])
    logger.info("Reservation committed: token=%s", token)


@transaction.atomic
def release_reservation(token: uuid.UUID) -> None:
    """Checkout cancelled: return the held units. Does nothing if already released/expired."""
    items, lines = _lock_reservation(token)
    if any(line.status == Status.COMMITTED for line in lines):
        raise ReservationNotActiveError(token, Status.COMMITTED)
    _return_units(items, lines, Kind.RELEASE, Status.RELEASED)
    logger.info("Reservation released: token=%s", token)


def expire_reservations(*, clock: Clock = system_clock) -> list[uuid.UUID]:
    """Return the units of every active reservation past its time. Returns their tokens.

    Each token is handled in its own transaction, so one slow or failing reservation does
    not hold locks on all the others. Called by a scheduled management command that will
    also cancel the matching orders (orders step); this app does not know about orders (D8).
    """
    now = clock.now()
    tokens = list(
        Reservation.objects.filter(status=Status.ACTIVE, expires_at__lte=now)
        .values_list("token", flat=True)
        .distinct()
        .order_by("token")
    )
    expired = []
    for token in tokens:
        with transaction.atomic():
            items, lines = _lock_reservation(token)
            # Checked again under the lock: payment may have committed it in the meantime.
            if any(line.status != Status.ACTIVE or line.expires_at > now for line in lines):
                continue
            _return_units(items, lines, Kind.EXPIRE, Status.EXPIRED)
            expired.append(token)
    if expired:
        logger.info("Reservations expired: %s", len(expired))
    return expired


def _return_units(items, lines, kind, new_status) -> None:
    for line in lines:
        if line.status != Status.ACTIVE:
            continue
        _record(items[line.product_id], kind, reserved=-line.quantity, reference=str(line.token))
        line.status = new_status
        line.save(update_fields=["status"])
