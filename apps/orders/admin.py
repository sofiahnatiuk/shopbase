from django.contrib import admin
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.payments.models import Payment
from apps.shipping.models import Shipment

from .models import Coupon, Order, OrderItem, OrderStatusHistory


class CurrentlyValidFilter(admin.SimpleListFilter):
    """Which coupons a customer could use right now (ignoring the minimum order)."""

    title = _("usable now")
    parameter_name = "usable"

    def lookups(self, request, model_admin):
        return [("yes", _("Yes")), ("no", _("No"))]

    def queryset(self, request, queryset):
        now = timezone.now()
        usable = (
            Q(is_active=True)
            & Q(valid_from__lte=now)
            & (Q(valid_until__isnull=True) | Q(valid_until__gt=now))
        )
        if self.value() == "yes":
            return queryset.filter(usable)
        if self.value() == "no":
            return queryset.exclude(usable)
        return queryset


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "kind",
        "value",
        "min_subtotal",
        "is_active",
        "valid_from",
        "valid_until",
    )
    list_filter = (CurrentlyValidFilter, "is_active", "kind")
    search_fields = ("code",)
    readonly_fields = ("created_at",)


class ReadOnlyInline(admin.TabularInline):
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class OrderItemInline(ReadOnlyInline):
    model = OrderItem
    fields = ("product_name", "sku", "unit_price", "quantity", "line_total")
    readonly_fields = fields


class OrderStatusHistoryInline(ReadOnlyInline):
    model = OrderStatusHistory
    fields = ("created_at", "from_status", "to_status", "reason", "actor")
    readonly_fields = fields


class PaymentInline(ReadOnlyInline):
    model = Payment
    fields = ("created_at", "status", "amount", "gateway", "failure_code", "provider_reference")
    readonly_fields = fields


class ShipmentInline(admin.StackedInline):
    model = Shipment
    fields = ("recipient_name", "line1", "line2", "postal_code", "city", "country", "status")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """Read-only for now: orders change only through services (placing, cancelling, payment).
    Staff actions (cancel, ship) come with the shipping and admin step."""

    list_display = ("number", "user", "status", "total", "placed_at")
    list_select_related = ("user",)
    list_filter = ("status",)
    search_fields = ("number", "user__email")
    date_hierarchy = "placed_at"
    inlines = (OrderItemInline, PaymentInline, ShipmentInline, OrderStatusHistoryInline)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
