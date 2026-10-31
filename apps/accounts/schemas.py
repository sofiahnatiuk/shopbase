"""Typed input objects for account services (decision D17).

Forms validate what the browser sent, then build one of these commands; services
accept only the command, never raw form data or ``request`` objects.
"""

from django.conf import settings
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .validators import PHONE_OR_EMPTY_PATTERN, timezone_names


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
    language: str
    timezone: str

    @field_validator("language")
    @classmethod
    def known_language(cls, value: str) -> str:
        if value not in {code for code, _name in settings.LANGUAGES}:
            raise ValueError("unsupported language")
        return value

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        if value not in timezone_names():
            raise ValueError("unknown timezone")
        return value
