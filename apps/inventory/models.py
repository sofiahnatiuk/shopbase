"""Stock quantities, the stock-movement ledger and reservations.

Every change to a StockItem goes through ``services.py``, which locks the row, changes it and
writes one StockMovement in the same transaction. The ledger is append-only (a database
trigger rejects UPDATE and DELETE), so the sum of a stock item's movements always explains its
current quantities; ``selectors.ledger_mismatches()`` checks exactly that.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import Product


class StockItem(models.Model):
    """How many units of a product the shop has, and how many are held for checkouts."""

    # PROTECT: stock history must not disappear with a product (products are never deleted
    # anyway; they are deactivated).
    product = models.OneToOneField(
        Product, on_delete=models.PROTECT, related_name="stock", verbose_name=_("product")
    )
    # Units physically in the warehouse, including reserved ones.
    on_hand = models.IntegerField(_("on hand"), default=0)
    # Units held by active reservations (checkouts waiting for payment).
    reserved = models.IntegerField(_("reserved"), default=0)
    updated_at = models.DateTimeField(_("updated"), auto_now=True)

    class Meta:
        verbose_name = _("stock item")
        verbose_name_plural = _("stock items")
        ordering = ["product_id"]
        constraints = [
            # The backstop behind the row locks in services.py (decision D7): even a bug or a
            # raw SQL statement cannot oversell or leave negative stock.
            models.CheckConstraint(
                condition=models.Q(on_hand__gte=0), name="inventory_stock_on_hand_not_negative"
            ),
            models.CheckConstraint(
                condition=models.Q(reserved__gte=0), name="inventory_stock_reserved_not_negative"
            ),
            models.CheckConstraint(
                condition=models.Q(reserved__lte=models.F("on_hand")),
                name="inventory_stock_reserved_within_on_hand",
            ),
        ]

    def __str__(self):
        return f"Stock of product {self.product_id}"

    @property
    def available(self) -> int:
        """Units a new checkout can still reserve."""
        return self.on_hand - self.reserved


class StockMovement(models.Model):
    """One change to a stock item. Rows are never updated or deleted."""

    class Kind(models.TextChoices):
        RESTOCK = "restock", _("Restock")  # goods received
        ADJUSTMENT = "adjustment", _("Adjustment")  # stocktake correction, damage, loss
        RESERVE = "reserve", _("Reserve")  # held for a checkout
        RELEASE = "release", _("Release")  # checkout cancelled, hold returned
        EXPIRE = "expire", _("Expire")  # hold ran out of time, returned
        SALE = "sale", _("Sale")  # paid: leaves the warehouse
        RETURN = "return", _("Return")  # a sale undone (e.g. paid order cancelled before shipping)

    stock_item = models.ForeignKey(
        StockItem, on_delete=models.PROTECT, related_name="movements", verbose_name=_("stock item")
    )
    kind = models.CharField(_("kind"), max_length=16, choices=Kind.choices)
    # Two deltas because a reservation changes only "reserved", while a sale lowers both.
    on_hand_delta = models.IntegerField(_("on hand change"), default=0)
    reserved_delta = models.IntegerField(_("reserved change"), default=0)
    # The reservation token for checkout movements; empty for staff changes.
    reference = models.CharField(_("reference"), max_length=64, blank=True)
    note = models.CharField(_("note"), max_length=200, blank=True)
    # PROTECT, not SET_NULL: setting the column to NULL would be an UPDATE, which the
    # append-only trigger rejects. Staff accounts with history are deactivated, not deleted.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("changed by"),
    )
    created_at = models.DateTimeField(_("time"), auto_now_add=True)

    class Meta:
        verbose_name = _("stock movement")
        verbose_name_plural = _("stock movements")
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(on_hand_delta=0, reserved_delta=0),
                name="inventory_movement_changes_something",
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} {self.on_hand_delta:+}/{self.reserved_delta:+}"


class Reservation(models.Model):
    """Units of one product held for one checkout until ``expires_at``.

    All lines of a checkout share a ``token``. The order stores only that token (decision D8),
    so this app never needs to know about orders.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        COMMITTED = "committed", _("Committed")  # paid; the units were sold
        RELEASED = "released", _("Released")  # cancelled before payment
        EXPIRED = "expired", _("Expired")  # not paid in time

    token = models.UUIDField(_("token"))
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="+", verbose_name=_("product")
    )
    quantity = models.IntegerField(_("quantity"))
    status = models.CharField(
        _("status"), max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    created_at = models.DateTimeField(_("created"))
    expires_at = models.DateTimeField(_("expires"))

    class Meta:
        verbose_name = _("reservation")
        verbose_name_plural = _("reservations")
        ordering = ["-created_at", "token", "product_id"]
        constraints = [
            # Its index also serves lookups by token (the token is the first column).
            models.UniqueConstraint(
                fields=["token", "product"], name="inventory_reservation_one_line_per_product"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="inventory_reservation_quantity_positive"
            ),
        ]
        indexes = [
            # Partial index: the expiry job only ever looks for active rows past their time,
            # and finished reservations (the vast majority over time) stay out of the index.
            models.Index(
                fields=["expires_at"],
                condition=models.Q(status="active"),
                name="inventory_resv_active_expiry",
            ),
        ]

    def __str__(self):
        return f"Reservation {self.token} for product {self.product_id}"
