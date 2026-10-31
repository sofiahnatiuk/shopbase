from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    """Read-only: payments change only through the payment services."""

    list_display = ("id", "order", "status", "amount", "gateway", "created_at", "completed_at")
    list_select_related = ("order",)
    list_filter = ("status", "gateway")
    search_fields = ("order__number", "provider_reference", "=idempotency_key")
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
