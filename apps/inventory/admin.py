from django import forms
from django.contrib import admin
from django.db.models import F
from django.utils.translation import gettext_lazy as _

from .models import Reservation, StockItem, StockMovement
from .selectors import LOW_STOCK_LEVEL
from .services import adjust_stock, receive_stock


class StockItemForm(forms.ModelForm):
    """Quantities are never typed in directly: staff enter a change, which goes through the
    services and therefore into the ledger."""

    CHANGE_KINDS = [
        (StockMovement.Kind.RESTOCK, _("Restock (goods received)")),
        (StockMovement.Kind.ADJUSTMENT, _("Adjustment (stocktake, damage, loss)")),
    ]

    change = forms.IntegerField(
        label=_("Change on hand by"),
        required=False,
        help_text=_("Positive to add units, negative to remove them. Leave empty for no change."),
    )
    change_kind = forms.ChoiceField(
        label=_("Reason"), choices=CHANGE_KINDS, initial=StockMovement.Kind.RESTOCK
    )
    note = forms.CharField(label=_("Note"), max_length=200, required=False)

    class Meta:
        model = StockItem
        fields = ("product",)

    def clean(self):
        super().clean()
        cleaned_data = self.cleaned_data
        change, kind = cleaned_data.get("change"), cleaned_data.get("change_kind")
        if change is None or change == 0:
            return cleaned_data
        if kind == StockMovement.Kind.RESTOCK and change < 0:
            self.add_error("change", _("A restock adds units; use an adjustment to remove them."))
        elif change < 0 and self.instance.pk and -change > self.instance.available:
            # A first check for a friendly message; the service checks again under the lock.
            self.add_error(
                "change",
                _("Only %(available)d unreserved units can be removed.")
                % {"available": self.instance.available},
            )
        return cleaned_data


class StockLevelFilter(admin.SimpleListFilter):
    title = _("stock level")
    parameter_name = "level"

    def lookups(self, request, model_admin):
        return [("out", _("Out of stock")), ("low", _("Low stock"))]

    def queryset(self, request, queryset):
        free = F("on_hand") - F("reserved")
        queryset = queryset.alias(free=free)
        if self.value() == "out":
            return queryset.filter(free__lte=0)
        if self.value() == "low":
            return queryset.filter(free__gt=0, free__lte=LOW_STOCK_LEVEL)
        return queryset


@admin.register(StockItem)
class StockItemAdmin(admin.ModelAdmin):
    form = StockItemForm
    list_display = ("product", "on_hand", "reserved", "available", "updated_at")
    list_select_related = ("product",)
    list_filter = (StockLevelFilter,)
    search_fields = ("product__sku", "product__name")
    autocomplete_fields = ("product",)
    readonly_fields = ("on_hand", "reserved", "available", "updated_at")

    @admin.display(description=_("available"))
    def available(self, obj):
        return obj.available

    def get_readonly_fields(self, request, obj=None):
        # The product of an existing stock item never changes.
        return (*self.readonly_fields, "product") if obj else self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        # An existing row is not saved from the form: its quantities on the form may be out of
        # date, and writing them back would undo changes made meanwhile by checkouts.
        if not change:
            obj.save()
        delta = form.cleaned_data.get("change")
        if not delta:
            return
        note = form.cleaned_data.get("note", "")
        if form.cleaned_data["change_kind"] == StockMovement.Kind.RESTOCK:
            receive_stock(obj.product, delta, actor=request.user, note=note)
        else:
            adjust_stock(obj.product, delta, actor=request.user, note=note)
        obj.refresh_from_db()


class ReadOnlyAdmin(admin.ModelAdmin):
    """History and checkout state: visible to staff, changed only by the services."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyAdmin):
    list_display = (
        "created_at",
        "stock_item",
        "kind",
        "on_hand_delta",
        "reserved_delta",
        "reference",
        "actor",
    )
    list_select_related = ("stock_item", "actor")
    list_filter = ("kind",)
    search_fields = ("reference", "stock_item__product__sku")
    date_hierarchy = "created_at"


@admin.register(Reservation)
class ReservationAdmin(ReadOnlyAdmin):
    list_display = ("token", "product", "quantity", "status", "created_at", "expires_at")
    list_select_related = ("product",)
    list_filter = ("status",)
    search_fields = ("=token", "product__sku")
