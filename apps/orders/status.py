"""The order status machine: which status may follow which, in one place.

Every status change goes through ``change_status()``, which refuses anything not in
``TRANSITIONS`` and records the change in ``OrderStatusHistory``. Once an order has shipped it
can no longer be cancelled (returns would be a separate process). Every change, and the
placing of an order, also emails the customer once the transaction commits.
"""

from django.db import transaction
from django.utils.translation import gettext_noop

from apps.common.clock import Clock, system_clock
from apps.common.transitions import TransitionTable

from .emails import send_status_email
from .exceptions import InvalidStatusTransition
from .models import Order, OrderStatusHistory

Status = Order.Status

TRANSITIONS = TransitionTable(
    Status,
    {
        Status.PENDING_PAYMENT: {Status.PAID, Status.CANCELLED},
        Status.PAID: {Status.SHIPPED, Status.CANCELLED},
        Status.SHIPPED: {Status.DELIVERED},
        Status.DELIVERED: set(),  # final
        Status.CANCELLED: set(),  # final
    },
)


def can_change(current: str, new: str) -> bool:
    """Whether the transition table allows going from ``current`` to ``new``."""
    return TRANSITIONS.allows(current, new)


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
    _email_after_commit(order)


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
    _email_after_commit(order)


def _email_after_commit(order: Order) -> None:
    """Email the customer about the order's new status, but only if it is really saved: a
    rolled-back transaction drops the callback, so no email describes a change that never
    happened. Ids, not the instance, because the callback runs after the locks are gone."""
    order_id, status = order.pk, order.status
    transaction.on_commit(lambda: send_status_email(order_id, status))
