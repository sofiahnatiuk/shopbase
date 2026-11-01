import uuid
from typing import cast

from django import forms
from django.utils.translation import gettext_lazy as _

from infrastructure.payments.factory import gateway_choices
from infrastructure.payments.gateways import SCENARIOS

from .schemas import CheckoutCommand, PayCommand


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
        cast(forms.ModelChoiceField, self.fields["address"]).queryset = addresses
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


class PayForm(forms.Form):
    gateway = forms.ChoiceField(label=_("Pay with"), widget=forms.RadioSelect)
    # Test mode only: the shop has no real payment provider (CLAUDE.md section 3), so the
    # customer picks the outcome to simulate. There are no card fields, by design.
    scenario = forms.ChoiceField(
        label=_("Test mode: simulate"), choices=SCENARIOS, initial="approve"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        gateway = cast(forms.ChoiceField, self.fields["gateway"])
        gateway.choices = gateway_choices()
        gateway.initial = gateway.choices[0][0]

    def to_command(self) -> PayCommand:
        return PayCommand(**self.cleaned_data)


class ShipForm(forms.Form):
    tracking_number = forms.CharField(label=_("Tracking number"), max_length=64)


class CancelOrderForm(forms.Form):
    reason = forms.CharField(
        label=_("Reason"),
        max_length=200,
        help_text=_(
            "Shown in the order history. A paid order is refunded and its items restocked."
        ),
    )
