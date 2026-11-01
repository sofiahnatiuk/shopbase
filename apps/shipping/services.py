"""Creating shipments and moving them through the warehouse workflow.

Functions take an order id and plain values, never order objects: this app does not know
about orders (CLAUDE.md section 4). The caller (orders) runs them inside its own transaction
and has already locked the order row; each function also locks the shipment row.
"""

from dataclasses import dataclass

from apps.common.clock import Clock, system_clock
from apps.common.transitions import TransitionTable

from .exceptions import InvalidShipmentTransition
from .models import Shipment

Status = Shipment.Status

TRANSITIONS = TransitionTable(
    Status,
    {
        Status.PENDING: {Status.PACKED, Status.CANCELLED},
        Status.PACKED: {Status.SHIPPED, Status.CANCELLED},
        Status.SHIPPED: {Status.DELIVERED},  # no cancelling once it has left
        Status.DELIVERED: set(),
        Status.CANCELLED: set(),
    },
)


@dataclass(frozen=True)
class DeliveryAddress:
    """The address to copy onto a shipment. Plain values, so callers need no shipping models
    and this app needs no accounts models."""

    recipient_name: str
    line1: str
    line2: str
    city: str
    postal_code: str
    country: str


def create_shipment(order_id: int, address: DeliveryAddress) -> Shipment:
    """Create the PENDING shipment for an order with a copy of the delivery address."""
    return Shipment.objects.create(
        order_id=order_id,
        recipient_name=address.recipient_name,
        line1=address.line1,
        line2=address.line2,
        city=address.city,
        postal_code=address.postal_code,
        country=address.country,
    )


def _move(order_id: int, new: str, *, clock: Clock, **fields) -> Shipment:
    shipment = Shipment.objects.select_for_update().get(order_id=order_id)
    if not TRANSITIONS.allows(shipment.status, new):
        raise InvalidShipmentTransition(shipment.status, new)
    shipment.status = new
    for name, value in fields.items():
        setattr(shipment, name, value)
    timestamp_fields: dict[str, str] = {
        Status.PACKED: "packed_at",
        Status.SHIPPED: "shipped_at",
        Status.DELIVERED: "delivered_at",
        Status.CANCELLED: "cancelled_at",
    }
    timestamp_field = timestamp_fields[new]
    setattr(shipment, timestamp_field, clock.now())
    shipment.save(update_fields=["status", timestamp_field, *fields])
    return shipment


def mark_packed(order_id: int, *, clock: Clock = system_clock) -> Shipment:
    """Move the order's shipment to PACKED."""
    return _move(order_id, Status.PACKED, clock=clock)


def mark_shipped(order_id: int, tracking_number: str, *, clock: Clock = system_clock) -> Shipment:
    """Move the order's shipment to SHIPPED with its tracking number.

    Raises:
        ValueError: the tracking number is empty.
    """
    tracking_number = tracking_number.strip()
    if not tracking_number:
        raise ValueError("a tracking number is required")
    return _move(order_id, Status.SHIPPED, clock=clock, tracking_number=tracking_number)


def mark_delivered(order_id: int, *, clock: Clock = system_clock) -> Shipment:
    """Move the order's shipment to DELIVERED."""
    return _move(order_id, Status.DELIVERED, clock=clock)


def cancel_shipment(order_id: int, *, clock: Clock = system_clock) -> Shipment:
    """Cancel a shipment that has not left. Already cancelled: nothing to do."""
    shipment = Shipment.objects.select_for_update().get(order_id=order_id)
    if shipment.status == Status.CANCELLED:
        return shipment
    return _move(order_id, Status.CANCELLED, clock=clock)
