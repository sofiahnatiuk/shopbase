"""AddressCommand and AddressForm rules (no database needed)."""

import pytest
from pydantic import ValidationError

from apps.accounts.forms import AddressForm
from apps.accounts.models import Address
from apps.accounts.schemas import AddressCommand

VALID = {
    "recipient_name": "Jane Doe",
    "line1": "vul. Khreshchatyk 22",
    "city": "Kyiv",
    "postal_code": "01001",
    "country": "UA",
}


def test_command_strips_whitespace_and_defaults_optional_fields():
    command = AddressCommand(**{**VALID, "city": "  Kyiv  "})

    assert command.city == "Kyiv"
    assert (command.line2, command.is_default) == ("", False)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("recipient_name", "   "),
        ("line1", ""),
        ("line1", "x" * 201),
        ("city", ""),
        ("postal_code", "1" * 21),
        ("country", "FR"),  # not a shipping country
        ("country", "ua"),
    ],
)
def test_command_rejects_invalid_values(field, value):
    with pytest.raises(ValidationError):
        AddressCommand(**{**VALID, field: value})


def test_form_builds_the_command():
    form = AddressForm(data={**VALID, "is_default": "on"})

    assert form.is_valid(), form.errors
    assert form.to_command() == AddressCommand(**VALID, is_default=True)


def test_form_prefills_from_an_address():
    address = Address(**VALID, line2="apt. 5", is_default=False)

    form = AddressForm(address=address)

    assert form.initial["line2"] == "apt. 5"
    assert not form.fields["is_default"].disabled


def test_default_flag_cannot_be_switched_off_through_the_form():
    """A disabled field keeps its initial value whatever the browser submits."""
    address = Address(**VALID, is_default=True)

    form = AddressForm(data=VALID, address=address)  # "is_default" not submitted

    assert form.is_valid(), form.errors
    assert form.cleaned_data["is_default"] is True
