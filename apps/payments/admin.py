from django.contrib import admin

from apps.common.admin import ReadOnlyModelAdmin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(ReadOnlyModelAdmin):
    """Read-only: payments change only through the payment services."""

    list_display = ("id", "order", "status", "amount", "gateway", "created_at", "completed_at")
    list_select_related = ("order",)
    list_filter = ("status", "gateway")
    search_fields = ("order__number", "provider_reference", "=idempotency_key")
    date_hierarchy = "created_at"
