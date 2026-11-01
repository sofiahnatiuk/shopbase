from django.contrib import admin

from apps.common.admin import ReadOnlyModelAdmin, ReadOnlyTabularInline

from .models import Cart, CartItem


class CartItemInline(ReadOnlyTabularInline):
    model = CartItem
    fields = ("product", "quantity", "price_when_added", "added_at")
    readonly_fields = fields


@admin.register(Cart)
class CartAdmin(ReadOnlyModelAdmin):
    """Read-only: lets staff see what a customer has in their cart when helping them."""

    list_display = ("user", "updated_at")
    list_select_related = ("user",)
    search_fields = ("user__email",)
    readonly_fields = ("user", "created_at", "updated_at")
    inlines = (CartItemInline,)
