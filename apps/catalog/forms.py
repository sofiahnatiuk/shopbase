"""Forms for the storefront."""

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from infrastructure.storage.images import InvalidImageError, prepare_image

from .models import Category, ProductImage
from .schemas import ProductQuery, ProductSort


class ProductFilterForm(forms.Form):
    """Search, filter and sort the product list. Submitted with GET, so results can be linked."""

    q = forms.CharField(
        label=_("Search"),
        max_length=200,
        required=False,
        widget=forms.SearchInput(attrs={"placeholder": _("Search products")}),
    )
    # Looked up by slug, so URLs read ?category=chai rather than ?category=17.
    category = forms.ModelChoiceField(
        label=_("Category"),
        queryset=Category.objects.all(),
        to_field_name="slug",
        required=False,
        empty_label=_("All categories"),
    )
    min_price = forms.DecimalField(
        label=_("Price from"), min_value=0, max_digits=12, decimal_places=2, required=False
    )
    max_price = forms.DecimalField(
        label=_("Price to"), min_value=0, max_digits=12, decimal_places=2, required=False
    )
    sort = forms.ChoiceField(
        label=_("Sort by"),
        required=False,
        choices=[
            ("", _("Best match / newest")),
            (ProductSort.PRICE_ASC.value, _("Price: low to high")),
            (ProductSort.PRICE_DESC.value, _("Price: high to low")),
            (ProductSort.NAME.value, _("Name")),
            (ProductSort.NEWEST.value, _("Newest")),
        ],
    )

    def clean(self):
        super().clean()
        cleaned_data = self.cleaned_data
        min_price, max_price = cleaned_data.get("min_price"), cleaned_data.get("max_price")
        if min_price is not None and max_price is not None and min_price > max_price:
            self.add_error(
                "max_price",
                ValidationError(
                    _("The upper price must not be lower than the lower price."),
                    code="price_range",
                ),
            )
        return cleaned_data

    # Shown in the collapsible "More filters" panel; the search box stays visible.
    EXTRA_FILTERS = ("category", "min_price", "max_price", "sort")

    def extra_filters_in_use(self) -> bool:
        """Whether the panel should start open: a filter in it is set or has an error.

        Hiding an active filter, or an error message, behind a closed panel would leave the
        customer wondering why the results look the way they do.
        """
        return any(self.data.get(name) for name in self.EXTRA_FILTERS) or any(
            name in self.errors for name in self.EXTRA_FILTERS
        )

    def to_query(self) -> ProductQuery:
        """Build the selector input. Only valid after ``is_valid()`` returned True."""
        data = self.cleaned_data
        return ProductQuery(
            text=data["q"],
            category_id=data["category"].pk if data["category"] else None,
            min_price=data["min_price"],
            max_price=data["max_price"],
            sort=data["sort"] or None,
        )


class ProductImageForm(forms.ModelForm):
    """Admin form for product images: every new upload is checked and re-encoded."""

    class Meta:
        model = ProductImage
        fields = ("image", "alt_text", "position", "is_primary")

    def clean_image(self):
        image = self.cleaned_data["image"]
        if "image" in self.changed_data and image:
            try:
                return prepare_image(image)
            except InvalidImageError as error:
                raise ValidationError(error.message, code="invalid_image") from None
        return image
