from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _

from .schemas import CartLineCommand


def _quantity_field(minimum):
    return forms.IntegerField(
        label=_("Quantity"),
        min_value=minimum,
        max_value=settings.CART_MAX_QUANTITY,
        initial=1,
        widget=forms.NumberInput(attrs={"inputmode": "numeric", "class": "quantity-input"}),
    )


class AddToCartForm(forms.Form):
    quantity = _quantity_field(minimum=1)

    def to_command(self, product_id: int) -> CartLineCommand:
        return CartLineCommand(product_id=product_id, quantity=self.cleaned_data["quantity"])


class UpdateQuantityForm(forms.Form):
    """Change a cart line. 0 removes it."""

    quantity = _quantity_field(minimum=0)

    def to_command(self, product_id: int) -> CartLineCommand:
        return CartLineCommand(product_id=product_id, quantity=self.cleaned_data["quantity"])
