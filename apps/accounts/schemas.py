"""Typed input objects for account services (decision D17).

Forms validate what the browser sent, then build one of these commands; services
accept only the command, never raw form data or ``request`` objects.
"""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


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
