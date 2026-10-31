"""Phone, language and timezone rules: validators, ProfileForm and ProfileUpdateCommand."""

import pytest
from django.core.exceptions import ValidationError
from pydantic import ValidationError as PydanticValidationError

from apps.accounts.forms import ProfileForm
from apps.accounts.schemas import ProfileUpdateCommand
from apps.accounts.validators import (
    normalize_phone_number,
    validate_phone_number,
    validate_timezone_name,
)


@pytest.mark.parametrize(
    ("typed", "normalized"),
    [
        ("+380 67 123 4567", "+380671234567"),
        ("+380 (67) 123-45-67", "+380671234567"),
        ("+1.212.555.0100", "+12125550100"),
        ("", ""),
    ],
)
def test_phone_separators_are_removed(typed, normalized):
    assert normalize_phone_number(typed) == normalized


@pytest.mark.parametrize("phone", ["+380671234567", "+12125550100", "+441234567890123"])
def test_valid_phone_numbers(phone):
    validate_phone_number(phone)


@pytest.mark.parametrize(
    "phone",
    [
        "0671234567",  # no country code
        "+0671234567",  # country codes never start with 0
        "+3806712",  # too short
        "+3806712345678901",  # longer than E.164 allows
        "+38067abc4567",
    ],
)
def test_invalid_phone_numbers(phone):
    with pytest.raises(ValidationError):
        validate_phone_number(phone)


@pytest.mark.parametrize("name", ["UTC", "Europe/Kyiv", "America/New_York"])
def test_known_timezones(name):
    validate_timezone_name(name)


@pytest.mark.parametrize("name", ["Mars/Olympus_Mons", "", "../../etc/passwd"])
def test_unknown_timezones(name):
    with pytest.raises(ValidationError):
        validate_timezone_name(name)


# --- form ------------------------------------------------------------------------


def form(**overrides):
    data = {"phone": "+380 67 123 4567", "language": "uk", "timezone": "Europe/Kyiv"}
    data.update(overrides)
    return ProfileForm(data=data)


def test_form_normalizes_the_phone_and_builds_a_command():
    profile_form = form()

    assert profile_form.is_valid(), profile_form.errors
    assert profile_form.to_command() == ProfileUpdateCommand(
        phone="+380671234567", language="uk", timezone="Europe/Kyiv"
    )


def test_form_accepts_an_empty_phone():
    profile_form = form(phone="  ")

    assert profile_form.is_valid(), profile_form.errors
    assert profile_form.to_command().phone == ""


@pytest.mark.parametrize(
    ("field", "value"),
    [("phone", "067 123 4567"), ("language", "de"), ("timezone", "Mars/Olympus_Mons")],
)
def test_form_rejects_invalid_values(field, value):
    profile_form = form(**{field: value})

    assert not profile_form.is_valid()
    assert field in profile_form.errors


# --- command ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("phone", "+380 67 123 4567"),  # services expect the normalised form
        ("phone", "x+380671234567"),
        ("language", "de"),
        ("timezone", "Nowhere/Special"),
    ],
)
def test_command_rejects_invalid_values(field, value):
    data = {"phone": "", "language": "en", "timezone": "UTC", field: value}

    with pytest.raises(PydanticValidationError):
        ProfileUpdateCommand(**data)


def test_command_is_immutable():
    command = ProfileUpdateCommand(language="en", timezone="UTC")

    with pytest.raises(PydanticValidationError):
        command.timezone = "Europe/Kyiv"
