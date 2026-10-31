from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Coupon(models.Model):
    """A discount code customers enter at checkout. How it is applied: ``pricing.py``."""

    class Kind(models.TextChoices):
        PERCENT = "percent", _("Percentage of the order")
        FIXED = "fixed", _("Fixed amount off the order")

    # Stored in upper case; customers may type it in any case.
    code = models.CharField(_("code"), max_length=32)
    kind = models.CharField(_("kind"), max_length=8, choices=Kind.choices)
    # A percentage (e.g. 15.00) or an amount in the shop currency (e.g. 5.00), depending on kind.
    value = models.DecimalField(_("value"), max_digits=12, decimal_places=2)
    is_active = models.BooleanField(_("active"), default=True)
    valid_from = models.DateTimeField(_("valid from"), default=timezone.now)
    valid_until = models.DateTimeField(
        _("valid until"), null=True, blank=True, help_text=_("Leave empty for no end date.")
    )
    min_subtotal = models.DecimalField(
        _("minimum order"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("The coupon applies only to orders of at least this amount."),
    )
    created_at = models.DateTimeField(_("created"), auto_now_add=True)

    class Meta:
        verbose_name = _("coupon")
        verbose_name_plural = _("coupons")
        ordering = ["code"]
        constraints = [
            # "SPRING" and "spring" are the same coupon, even if inserted bypassing save().
            models.UniqueConstraint(
                Lower("code"),
                name="orders_coupon_code_ci_unique",
                violation_error_message=_("A coupon with this code already exists."),
            ),
            models.CheckConstraint(
                condition=models.Q(value__gt=0), name="orders_coupon_value_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(kind="fixed") | models.Q(value__lte=100),
                name="orders_coupon_percent_at_most_100",
                violation_error_message=_("A percentage cannot be more than 100."),
            ),
            models.CheckConstraint(
                condition=models.Q(valid_until__isnull=True)
                | models.Q(valid_until__gt=models.F("valid_from")),
                name="orders_coupon_valid_window",
                violation_error_message=_("The end date must be after the start date."),
            ),
            models.CheckConstraint(
                condition=models.Q(min_subtotal__isnull=True) | models.Q(min_subtotal__gte=0),
                name="orders_coupon_min_subtotal_not_negative",
            ),
        ]

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        self.code = self.code.strip().upper()


class Order(models.Model):
    """A customer's order. Its lines, prices and address are copies made at checkout, so later
    changes to products, prices or the address book never alter an existing order."""

    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", _("Awaiting payment")
        PAID = "paid", _("Paid")
        SHIPPED = "shipped", _("Shipped")
        DELIVERED = "delivered", _("Delivered")
        CANCELLED = "cancelled", _("Cancelled")

    # Shown to customers and used in URLs; random, so it reveals nothing (see services.py).
    number = models.CharField(_("number"), max_length=16, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name=_("customer"),
    )
    status = models.CharField(
        _("status"), max_length=20, choices=Status.choices, default=Status.PENDING_PAYMENT
    )
    currency = models.CharField(_("currency"), max_length=3)
    subtotal = models.DecimalField(_("subtotal"), max_digits=12, decimal_places=2)
    discount_total = models.DecimalField(_("discount"), max_digits=12, decimal_places=2)
    total = models.DecimalField(_("total"), max_digits=12, decimal_places=2)
    coupon_code = models.CharField(_("coupon"), max_length=32, blank=True)
    # Links the order to its stock reservation without inventory knowing about orders (D8).
    reservation_token = models.UUIDField(_("reservation token"), unique=True)
    # From the checkout page: submitting the same page twice finds this order instead of
    # placing a second one (D26).
    checkout_key = models.UUIDField(_("checkout key"), unique=True)
    placed_at = models.DateTimeField(_("placed"))
    paid_at = models.DateTimeField(_("paid"), null=True, blank=True)
    cancelled_at = models.DateTimeField(_("cancelled"), null=True, blank=True)

    class Meta:
        verbose_name = _("order")
        verbose_name_plural = _("orders")
        ordering = ["-placed_at", "-id"]
        # Staff act on orders through services, never by editing fields, so these are separate
        # from Django's "change order" permission (which nobody needs).
        permissions = [
            ("fulfil_order", _("Can pack, ship and mark orders delivered")),
            ("cancel_paid_order", _("Can cancel paid orders and refund them")),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(subtotal__gte=0, discount_total__gte=0, total__gte=0),
                name="orders_order_amounts_not_negative",
            ),
            # The stored total can never disagree with its parts.
            models.CheckConstraint(
                condition=models.Q(total=models.F("subtotal") - models.F("discount_total")),
                name="orders_order_total_adds_up",
            ),
        ]

    def __str__(self):
        return self.number


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="items", verbose_name=_("order")
    )
    # Kept for reports and links; the snapshot fields below are what the order shows.
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="+", verbose_name=_("product")
    )
    product_name = models.CharField(_("product name"), max_length=200)
    sku = models.CharField(_("SKU"), max_length=64)
    unit_price = models.DecimalField(_("unit price"), max_digits=12, decimal_places=2)
    quantity = models.IntegerField(_("quantity"))
    line_total = models.DecimalField(_("line total"), max_digits=12, decimal_places=2)

    class Meta:
        verbose_name = _("order item")
        verbose_name_plural = _("order items")
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="orders_item_quantity_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(line_total=models.F("unit_price") * models.F("quantity")),
                name="orders_item_line_total_adds_up",
            ),
            models.UniqueConstraint(
                fields=["order", "product"], name="orders_item_one_per_product"
            ),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.sku}"


class OrderStatusHistory(models.Model):
    """Every status change, written by ``status.change_status()`` in the same transaction."""

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="history", verbose_name=_("order")
    )
    from_status = models.CharField(
        _("from"), max_length=20, choices=Order.Status.choices, blank=True
    )  # empty for the first entry (order placed)
    to_status = models.CharField(_("to"), max_length=20, choices=Order.Status.choices)
    reason = models.CharField(_("reason"), max_length=200, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("changed by"),
    )
    created_at = models.DateTimeField(_("time"))

    class Meta:
        verbose_name = _("status change")
        verbose_name_plural = _("status history")
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.order_id}: {self.from_status or '-'} -> {self.to_status}"
