import uuid

from django import forms
from django.utils.translation import gettext_lazy as _

from .schemas import CheckoutCommand


class AddressChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, address):
        # Address.__str__ deliberately has no street details (it can end up in logs); the
        # customer choosing where to deliver needs to see them.
        parts = [
            address.recipient_name,
            address.line1,
            address.line2,
            address.postal_code,
            address.city,
        ]
        return ", ".join(part for part in parts if part)


class CheckoutForm(forms.Form):
    address = AddressChoiceField(
        label=_("Deliver to"),
        queryset=None,  # the customer's own addresses, set in __init__
        widget=forms.RadioSelect,
        empty_label=None,
    )
    coupon_code = forms.CharField(label=_("Coupon code"), max_length=32, required=False)
    checkout_key = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        addresses = user.addresses.all()
        self.fields["address"].queryset = addresses
        # Pre-select the default address (listed first by Address.Meta.ordering).
        default = next((address for address in addresses if address.is_default), None)
        if default is not None:
            self.fields["address"].initial = default.pk
        # A fresh key each time the page is rendered; a resubmit of the same page sends it again.
        self.fields["checkout_key"].initial = uuid.uuid4()

    def to_command(self) -> CheckoutCommand:
        data = self.cleaned_data
        return CheckoutCommand(
            checkout_key=data["checkout_key"],
            address_id=data["address"].pk,
            coupon_code=data["coupon_code"],
        )
