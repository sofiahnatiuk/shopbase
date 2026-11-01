"""The order status machine: which status may follow which, in one place.

Every status change goes through ``change_status()``, which refuses anything not in
``TRANSITIONS`` and records the change in ``OrderStatusHistory``. Once an order has shipped it
can no longer be cancelled (returns would be a separate process).
"""

from django.utils.translation import gettext_noop

from apps.common.clock import Clock, system_clock

from .exceptions import InvalidStatusTransition
from .models import Order, OrderStatusHistory

Status = Order.Status

TRANSITIONS: dict[str, frozenset[str]] = {
    Status.PENDING_PAYMENT: frozenset({Status.PAID, Status.CANCELLED}),
    Status.PAID: frozenset({Status.SHIPPED, Status.CANCELLED}),
    Status.SHIPPED: frozenset({Status.DELIVERED}),
    Status.DELIVERED: frozenset(),  # final
    Status.CANCELLED: frozenset(),  # final
}


def can_change(current: str, new: str) -> bool:
    return new in TRANSITIONS[current]


def record_placed(order: Order, *, clock: Clock = system_clock, actor=None) -> None:
    """The first history entry, written when the order is created."""
    OrderStatusHistory.objects.create(
        order=order,
        from_status="",
        to_status=order.status,
        reason=gettext_noop("Order placed"),
        actor=actor,
        created_at=clock.now(),
    )


def change_status(
    order: Order, new: str, *, reason: str = "", actor=None, clock: Clock = system_clock
) -> None:
    """Move ``order`` to ``new`` and record it. The caller must hold a lock on the order row
    (``select_for_update``), so two changes cannot both start from the same old status."""
    if not can_change(order.status, new):
        raise InvalidStatusTransition(order.status, new)
    now = clock.now()
    previous = order.status
    order.status = new
    if new == Status.PAID:
        order.paid_at = now
    elif new == Status.CANCELLED:
        order.cancelled_at = now
    order.save(update_fields=["status", "paid_at", "cancelled_at"])
    OrderStatusHistory.objects.create(
        order=order,
        from_status=previous,
        to_status=new,
        reason=reason,
        actor=actor,
        created_at=now,
    )
