"""Shipping errors."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from apps.common.exceptions import ShopBaseError

from .models import Shipment


class InvalidShipmentTransition(ShopBaseError):
    """A shipment status change the shipping transition table does not allow."""

    def __init__(self, current: str, requested: str) -> None:
        self.current = current
        self.requested = requested
        # Lazy, so staff see it in their language (shown in the admin through str()).
        super().__init__(
            format_lazy(
                _("A shipment cannot go from “{current}” to “{requested}”."),
                current=Shipment.Status(current).label,
                requested=Shipment.Status(requested).label,
            )
        )
