"""Where an order goes. A leaf app (CLAUDE.md section 4): it never imports orders code; the
order is referenced by its model label ("orders.Order") only.

A shipment is the delivery address copied at checkout (D26) plus the warehouse workflow:
PENDING -> PACKED -> SHIPPED (with a tracking number) -> DELIVERED, or CANCELLED before it
ships. Allowed moves are in ``services.TRANSITIONS``.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.fields import EncryptedTextField


class Shipment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        PACKED = "packed", _("Packed")
        SHIPPED = "shipped", _("Shipped")
        DELIVERED = "delivered", _("Delivered")
        CANCELLED = "cancelled", _("Cancelled")

    order = models.OneToOneField(
        "orders.Order", on_delete=models.CASCADE, related_name="shipment", verbose_name=_("order")
    )
    # A copy, not a link to the customer's address book: editing or deleting an address later
    # must not change where an existing order was sent.
    recipient_name = models.CharField(_("recipient name"), max_length=150)
    line1 = EncryptedTextField(_("address line 1"))  # personal data, encrypted (D18)
    line2 = EncryptedTextField(_("address line 2"), blank=True)
    city = models.CharField(_("city"), max_length=100)
    postal_code = models.CharField(_("postal code"), max_length=20)
    country = models.CharField(_("country"), max_length=2, choices=settings.SHOP_SHIPPING_COUNTRIES)
    status = models.CharField(
        _("status"), max_length=16, choices=Status.choices, default=Status.PENDING
    )
    tracking_number = models.CharField(_("tracking number"), max_length=64, blank=True)
    created_at = models.DateTimeField(_("created"), auto_now_add=True)
    packed_at = models.DateTimeField(_("packed"), null=True, blank=True)
    shipped_at = models.DateTimeField(_("shipped"), null=True, blank=True)
    delivered_at = models.DateTimeField(_("delivered"), null=True, blank=True)
    cancelled_at = models.DateTimeField(_("cancelled"), null=True, blank=True)

    class Meta:
        verbose_name = _("shipment")
        verbose_name_plural = _("shipments")
        constraints = [
            # A parcel that has left the warehouse can always be traced.
            models.CheckConstraint(
                condition=~models.Q(status__in=["shipped", "delivered"])
                | ~models.Q(tracking_number=""),
                name="shipping_shipped_has_tracking",
                violation_error_message=_("A shipped parcel needs a tracking number."),
            ),
        ]

    def __str__(self):
        return f"Shipment for order {self.order_id}"
