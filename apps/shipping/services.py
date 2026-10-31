from dataclasses import dataclass

from .models import Shipment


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
    return Shipment.objects.create(
        order_id=order_id,
        recipient_name=address.recipient_name,
        line1=address.line1,
        line2=address.line2,
        city=address.city,
        postal_code=address.postal_code,
        country=address.country,
    )
