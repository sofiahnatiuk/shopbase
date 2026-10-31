"""Payment attempts. A leaf app (CLAUDE.md section 4): it never imports orders code; the order
is referenced by its model label ("orders.Order") only, and it never changes order status."""

import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _


class Payment(models.Model):
    """One attempt to pay for an order. No card data is ever stored (or seen)."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")  # created; the gateway answer is not recorded yet
        SUCCEEDED = "succeeded", _("Succeeded")
        DECLINED = "declined", _("Declined")
        FAILED = "failed", _("Failed")  # the gateway gave no usable answer
        REFUNDED = "refunded", _("Refunded")

    order = models.ForeignKey(
        "orders.Order", on_delete=models.PROTECT, related_name="payments", verbose_name=_("order")
    )
    amount = models.DecimalField(_("amount"), max_digits=12, decimal_places=2)
    currency = models.CharField(_("currency"), max_length=3)
    status = models.CharField(
        _("status"), max_length=16, choices=Status.choices, default=Status.PENDING
    )
    gateway = models.CharField(_("gateway"), max_length=32)
    scenario = models.CharField(_("test scenario"), max_length=16, blank=True)
    # Sent with every request for this attempt: a repeated request (a retry after a timeout)
    # is recognised by the provider and never charges twice.
    idempotency_key = models.UUIDField(_("idempotency key"), unique=True, default=uuid.uuid4)
    provider_reference = models.CharField(_("provider reference"), max_length=64, blank=True)
    refund_reference = models.CharField(_("refund reference"), max_length=64, blank=True)
    failure_code = models.CharField(_("failure code"), max_length=32, blank=True)
    created_at = models.DateTimeField(_("created"))
    completed_at = models.DateTimeField(_("completed"), null=True, blank=True)

    class Meta:
        verbose_name = _("payment")
        verbose_name_plural = _("payments")
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="payments_payment_amount_positive"
            ),
            # Partial unique indexes: the database itself refuses a second attempt running at
            # the same time, and a second successful charge for the same order.
            models.UniqueConstraint(
                fields=["order"],
                condition=models.Q(status="pending"),
                name="payments_one_pending_per_order",
            ),
            models.UniqueConstraint(
                fields=["order"],
                condition=models.Q(status="succeeded"),
                name="payments_one_success_per_order",
            ),
        ]

    def __str__(self):
        return f"Payment {self.pk} for order {self.order_id}"
