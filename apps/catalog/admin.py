from django.contrib import admin, messages
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from apps.common.admin import SingleFlagInlineFormSet

from .forms import ProductImageForm
from .models import Category, Product, ProductImage


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "parent", "slug")
    list_select_related = ("parent",)
    search_fields = ("name", "slug")
    autocomplete_fields = ("parent",)


class ProductImageFormSet(SingleFlagInlineFormSet):
    flag_field = "is_primary"


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    form = ProductImageForm
    formset = ProductImageFormSet
    extra = 1
    readonly_fields = ("preview",)
    fields = ("preview", "image", "alt_text", "position", "is_primary")

    @admin.display(description=_("Preview"))
    def preview(self, obj):
        if not obj.image:
            return "-"
        return format_html('<img src="{}" alt="" style="max-height: 80px">', obj.image.url)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("sku", "name", "category", "price", "is_active", "updated_at")
    list_select_related = ("category",)
    list_filter = ("is_active", "category")
    search_fields = ("sku", "name")
    autocomplete_fields = ("category",)
    readonly_fields = ("created_at", "updated_at")
    actions = ("activate", "deactivate")
    inlines = (ProductImageInline,)

    def has_delete_permission(self, request, obj=None):
        # Products are never deleted (orders will refer to them); deactivate instead.
        return False

    @admin.action(description=_("Activate selected products"))
    def activate(self, request, queryset):
        self._set_active(request, queryset, True)

    @admin.action(description=_("Deactivate selected products"))
    def deactivate(self, request, queryset):
        self._set_active(request, queryset, False)

    def _set_active(self, request, queryset, active):
        # update() skips save(), so updated_at is set explicitly.
        count = queryset.update(is_active=active, updated_at=timezone.now())
        message = (
            ngettext("%(count)d product activated.", "%(count)d products activated.", count)
            if active
            else ngettext(
                "%(count)d product deactivated.", "%(count)d products deactivated.", count
            )
        )
        self.message_user(request, message % {"count": count}, messages.SUCCESS)
