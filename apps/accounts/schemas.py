"""Typed input objects for account services (decision D17).

Forms validate what the browser sent, then build one of these commands; services
accept only the command, never raw form data or ``request`` objects.
"""

from typing import Annotated

from django.conf import settings
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, field_validator

from .validators import PHONE_OR_EMPTY_PATTERN, timezone_names


def check_language(value: str) -> str:
    """Accept only a code from ``settings.LANGUAGES`` (used by the ``Language`` type)."""
    if value not in {code for code, _name in settings.LANGUAGES}:
        raise ValueError("unsupported language")
    return value


# A code from settings.LANGUAGES, e.g. "uk".
Language = Annotated[str, AfterValidator(check_language)]


class RegistrationCommand(BaseModel):
    """Everything needed to create a customer account."""

    # frozen: a command is a value, not something services should mutate.
    model_config = ConfigDict(frozen=True)

    # Field lengths match the User model columns (EmailField is 254, names are 150).
    email: str = Field(min_length=3, max_length=254)
    # SecretStr keeps the password out of repr(), logs and tracebacks.
    password: SecretStr = Field(min_length=1)
    first_name: str = Field(default="", max_length=150)
    last_name: str = Field(default="", max_length=150)
    # The language the visitor was browsing in becomes the profile's preferred language.
    language: Language = settings.LANGUAGE_CODE

    @field_validator("email", "first_name", "last_name", mode="before")
    @classmethod
    def strip_whitespace(cls, value: object) -> object:
        # Not done for the password: leading/trailing spaces there are significant.
        return value.strip() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        # Same canonical form as UserManager.normalize_email, so the command can be
        # compared with stored emails directly.
        return value.lower()


class ProfileUpdateCommand(BaseModel):
    """New values for a customer's profile. ``phone`` is already normalised ("" = none)."""

    model_config = ConfigDict(frozen=True)

    # "" or E.164, the same rule as the model field's validator.
    phone: str = Field(default="", pattern=PHONE_OR_EMPTY_PATTERN)
    language: Language
    timezone: str

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        if value not in timezone_names():
            raise ValueError("unknown timezone")
        return value


class AddressCommand(BaseModel):
    """A delivery address as entered by the customer."""

    # str_strip_whitespace: "  Kyiv " and "Kyiv" are the same city.
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    recipient_name: str = Field(min_length=1, max_length=150)
    # The encrypted columns are unlimited text; this keeps input to a sensible size.
    line1: str = Field(min_length=1, max_length=200)
    line2: str = Field(default="", max_length=200)
    city: str = Field(min_length=1, max_length=100)
    postal_code: str = Field(min_length=1, max_length=20)
    country: str
    is_default: bool = False

    @field_validator("country")
    @classmethod
    def shipping_country(cls, value: str) -> str:
        if value not in {code for code, _name in settings.SHOP_SHIPPING_COUNTRIES}:
            raise ValueError("the shop does not deliver to this country")
        return value
