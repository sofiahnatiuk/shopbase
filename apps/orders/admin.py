from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext_lazy

from apps.common.admin import (
    ReadOnlyModelAdmin,
    ReadOnlyStackedInline,
    ReadOnlyTabularInline,
)
from apps.payments.models import Payment
from apps.shipping.exceptions import InvalidShipmentTransition
from apps.shipping.models import Shipment

from .exceptions import (
    InvalidStatusTransition,
    OrderNotCancellableError,
    OrderNotFulfillableError,
)
from .forms import CancelOrderForm, ShipForm
from .models import Coupon, Order, OrderItem, OrderStatusHistory
from .services import (
    deliver_order,
    pack_order,
    retry_refund,
    ship_order,
    staff_cancel_order,
)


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


class OrderItemInline(ReadOnlyTabularInline):
    model = OrderItem
    fields = ("product_name", "sku", "unit_price", "quantity", "line_total")
    readonly_fields = fields


class OrderStatusHistoryInline(ReadOnlyTabularInline):
    model = OrderStatusHistory
    fields = ("created_at", "from_status", "to_status", "reason", "actor")
    readonly_fields = fields


class PaymentInline(ReadOnlyTabularInline):
    model = Payment
    fields = ("created_at", "status", "amount", "gateway", "failure_code", "provider_reference")
    readonly_fields = fields


class ShipmentInline(ReadOnlyStackedInline):
    model = Shipment
    fields = (
        "status",
        "tracking_number",
        "recipient_name",
        "line1",
        "line2",
        "postal_code",
        "city",
        "country",
        "packed_at",
        "shipped_at",
        "delivered_at",
    )
    readonly_fields = fields


class ShipmentStatusFilter(admin.ChoicesFieldListFilter):
    """Django titles a filter after the field ("status"), which would read "By status" twice."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.title = _("shipment status")


@admin.register(Order)
class OrderAdmin(ReadOnlyModelAdmin):
    """Orders are never edited field by field. Staff act on them through buttons on the order
    page and bulk actions on the list, each calling an orders service (D10). Who may do what
    is controlled by two permissions: ``fulfil_order`` and ``cancel_paid_order``."""

    list_display = ("number", "user", "status", "shipment_status", "total", "placed_at")
    list_select_related = ("user", "shipment")
    list_filter = ("status", ("shipment__status", ShipmentStatusFilter))
    search_fields = ("number", "user__email", "shipment__tracking_number")
    date_hierarchy = "placed_at"
    inlines = (OrderItemInline, PaymentInline, ShipmentInline, OrderStatusHistoryInline)
    actions = ("mark_packed", "mark_delivered")
    change_form_template = "admin/orders/order/change_form.html"

    class Media:
        # Sticky header row for long order lists (checklist item 8).
        css = {"all": ("css/admin.css",)}

    @admin.display(description=_("shipment"), ordering="shipment__status")
    def shipment_status(self, order):
        return order.shipment.get_status_display()

    # Used by @admin.action(permissions=[...]) below.
    def has_fulfil_permission(self, request):
        return request.user.has_perm("orders.fulfil_order")

    def has_cancel_paid_permission(self, request):
        return request.user.has_perm("orders.cancel_paid_order")

    # --- bulk actions on the list --------------------------------------------------

    def _bulk(self, request, queryset, service, done_message):
        """``done_message`` is an ``ngettext_lazy`` with a ``count`` placeholder."""
        done, skipped = 0, []
        for order in queryset:
            try:
                service(order, actor=request.user)
                done += 1
            except STAFF_ERRORS:
                skipped.append(order.number)
        if done:
            # A lazy plural picks its form from the "count" value when formatted.
            self.message_user(request, done_message % {"count": done}, messages.SUCCESS)
        if skipped:
            self.message_user(
                request,
                _("Skipped (not in the right status): %(numbers)s")
                % {"numbers": ", ".join(skipped)},
                messages.WARNING,
            )

    @admin.action(permissions=["fulfil"], description=_("Mark selected orders packed"))
    def mark_packed(self, request, queryset):
        self._bulk(
            request,
            queryset,
            pack_order,
            ngettext_lazy(
                "%(count)d order marked packed.", "%(count)d orders marked packed.", "count"
            ),
        )

    @admin.action(permissions=["fulfil"], description=_("Mark selected orders delivered"))
    def mark_delivered(self, request, queryset):
        self._bulk(
            request,
            queryset,
            deliver_order,
            ngettext_lazy(
                "%(count)d order marked delivered.", "%(count)d orders marked delivered.", "count"
            ),
        )

    # --- buttons on the order page -------------------------------------------------

    def get_urls(self):
        view = self.admin_site.admin_view
        return [
            path("<int:pk>/pack/", view(self.pack_view), name="orders_order_pack"),
            path("<int:pk>/ship/", view(self.ship_view), name="orders_order_ship"),
            path("<int:pk>/deliver/", view(self.deliver_view), name="orders_order_deliver"),
            path("<int:pk>/cancel/", view(self.cancel_view), name="orders_order_cancel"),
            path(
                "<int:pk>/retry-refund/",
                view(self.retry_refund_view),
                name="orders_order_retry_refund",
            ),
            *super().get_urls(),
        ]

    def change_view(self, request, object_id, form_url="", extra_context=None):
        order = Order.objects.select_related("shipment").filter(pk=object_id).first()
        extra_context = {
            **(extra_context or {}),
            "staff_actions": self._staff_actions(request, order),
        }
        return super().change_view(request, object_id, form_url, extra_context)

    def _staff_actions(self, request, order):
        """Which buttons to show: allowed by the status tables and the user's permissions."""
        if order is None:
            return {}
        fulfil = self.has_fulfil_permission(request)
        shipment = order.shipment.status
        return {
            "pack": fulfil and order.status == Status.PAID and shipment == Shipment.Status.PENDING,
            "ship": fulfil and order.status == Status.PAID and shipment == Shipment.Status.PACKED,
            "deliver": fulfil and order.status == Status.SHIPPED,
            "cancel": self.has_cancel_paid_permission(request)
            and order.status in (Status.PENDING_PAYMENT, Status.PAID),
            # A cancelled order whose payment is still not refunded (the gateway failed).
            "retry_refund": self.has_cancel_paid_permission(request)
            and order.status == Status.CANCELLED
            and order.payments.filter(status=Payment.Status.SUCCEEDED).exists(),
        }

    def _order_or_denied(self, request, pk, permission):
        if not permission(request):
            raise PermissionDenied
        return get_object_or_404(Order, pk=pk)

    def _back(self, order):
        return redirect("admin:orders_order_change", order.pk)

    def _run(self, request, order, call, success):
        try:
            call()
        except STAFF_ERRORS as error:
            self.message_user(request, str(error), messages.ERROR)
        else:
            self.message_user(request, success, messages.SUCCESS)
        return self._back(order)

    def pack_view(self, request, pk):
        order = self._order_or_denied(request, pk, self.has_fulfil_permission)
        if request.method != "POST":
            return self._back(order)
        return self._run(
            request, order, lambda: pack_order(order, actor=request.user), _("Marked packed.")
        )

    def deliver_view(self, request, pk):
        order = self._order_or_denied(request, pk, self.has_fulfil_permission)
        if request.method != "POST":
            return self._back(order)
        return self._run(
            request, order, lambda: deliver_order(order, actor=request.user), _("Marked delivered.")
        )

    def ship_view(self, request, pk):
        order = self._order_or_denied(request, pk, self.has_fulfil_permission)
        form = ShipForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            tracking = form.cleaned_data["tracking_number"]
            return self._run(
                request,
                order,
                lambda: ship_order(order, tracking, actor=request.user),
                _("Shipped with tracking number %(tracking)s.") % {"tracking": tracking},
            )
        return self._form_page(request, order, form, _("Ship order %(number)s"))

    def cancel_view(self, request, pk):
        order = self._order_or_denied(request, pk, self.has_cancel_paid_permission)
        form = CancelOrderForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            try:
                result = staff_cancel_order(
                    order, reason=form.cleaned_data["reason"], actor=request.user
                )
            except STAFF_ERRORS as error:
                self.message_user(request, str(error), messages.ERROR)
                return self._back(order)
            if result is not None and result.failure_code == "refund_failed":
                self.message_user(
                    request,
                    _(
                        "Order cancelled and stock returned, but the refund failed. Use "
                        "“Retry refund” on this page."
                    ),
                    messages.WARNING,
                )
            else:
                self.message_user(request, _("Order cancelled."), messages.SUCCESS)
            return self._back(order)
        return self._form_page(request, order, form, _("Cancel order %(number)s"))

    def retry_refund_view(self, request, pk):
        order = self._order_or_denied(request, pk, self.has_cancel_paid_permission)
        if request.method != "POST":
            return self._back(order)
        try:
            result = retry_refund(order)
        except STAFF_ERRORS as error:
            self.message_user(request, str(error), messages.ERROR)
        else:
            if result is None:
                self.message_user(request, _("Nothing is left to refund."), messages.INFO)
            elif result.status == Payment.Status.REFUNDED:
                self.message_user(request, _("The payment has been refunded."), messages.SUCCESS)
            else:
                self.message_user(
                    request,
                    _("The refund failed again. Try later; the gateway may be down."),
                    messages.WARNING,
                )
        return self._back(order)

    def _form_page(self, request, order, form, title):
        context = {
            **self.admin_site.each_context(request),
            "title": title % {"number": order.number},
            "order": order,
            "form": form,
            "opts": self.opts,
        }
        return TemplateResponse(request, "admin/orders/order/action_form.html", context)


STAFF_ERRORS = (
    OrderNotFulfillableError,
    OrderNotCancellableError,
    InvalidShipmentTransition,
    InvalidStatusTransition,
)
Status = Order.Status
