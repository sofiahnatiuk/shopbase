"""Reading orders for customers."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from django.db.models import QuerySet

from apps.payments.models import Payment

from .models import Order


def orders_for(user) -> QuerySet[Order]:
    """The customer's orders, newest first. One query (plus one per page for counting)."""
    return Order.objects.filter(user=user).only(
        "number", "status", "total", "currency", "placed_at"
    )


def orders_with_details(user) -> QuerySet[Order]:
    """The customer's orders with lines, shipment, history and payments: four queries for one.

    Scoped to the owner, so a view looking up a number in it gives 404 for another
    customer's order, exactly like for a number that does not exist.
    """
    return (
        Order.objects.filter(user=user)
        .select_related("shipment")
        .prefetch_related("items", "history", "payments")
    )


@dataclass(frozen=True)
class TimelineStep:
    """One entry of the customer's order history, with the time since the previous one."""

    label: str
    reason: str
    at: datetime
    # The previous step's time and the gap since it; None for the first step.
    previous_at: datetime | None
    after: timedelta | None


def status_timeline(order: Order) -> list[TimelineStep]:
    """The order's status history as steps with the time each one took after the previous.

    ``pairwise`` walks the history as (previous, current) pairs: (placed, paid),
    (paid, cancelled)... which is exactly what "time since the previous step" needs, without
    index arithmetic.
    """
    history = list(order.history.all())
    if not history:
        return []
    first = history[0]
    steps = [
        TimelineStep(first.get_to_status_display(), first.reason, first.created_at, None, None)
    ]
    for previous, current in pairwise(history):
        steps.append(
            TimelineStep(
                label=current.get_to_status_display(),
                reason=current.reason,
                at=current.created_at,
                previous_at=previous.created_at,
                after=current.created_at - previous.created_at,
            )
        )
    return steps


def orders_awaiting_refund() -> QuerySet[Order]:
    """Cancelled orders that still hold a succeeded payment: the refund failed (the gateway
    was down) or was interrupted, and must be tried again. Oldest cancellation first."""
    return (
        Order.objects.filter(
            status=Order.Status.CANCELLED, payments__status=Payment.Status.SUCCEEDED
        )
        .distinct()
        .order_by("cancelled_at")
    )
