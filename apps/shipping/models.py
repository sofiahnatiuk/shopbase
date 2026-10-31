"""Where an order goes. A leaf app (CLAUDE.md section 4): it never imports orders code; the
order is referenced by its model label ("orders.Order") only.

For now a shipment is the delivery address copied at checkout (D26); packing, dispatch and
tracking come with the shipping step.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.fields import EncryptedTextField


class Shipment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")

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
    created_at = models.DateTimeField(_("created"), auto_now_add=True)

    class Meta:
        verbose_name = _("shipment")
        verbose_name_plural = _("shipments")

    def __str__(self):
        return f"Shipment for order {self.order_id}"
