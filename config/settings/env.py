"""Typed environment configuration, loaded once at start-up (decision D3).

Django settings modules read everything environment-specific from here, so a
missing or malformed variable fails fast with a readable message instead of
surfacing later as an obscure error.
"""

from pathlib import Path
from typing import Annotated, Literal

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from pydantic import Field, HttpUrl, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE = BASE_DIR / ".env"


class EnvSettings(BaseSettings):
    """Environment variables understood by ShopBase (names are case-insensitive).

    Real environment variables take priority over values in the ``.env`` file.
    """

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    secret_key: SecretStr
    # Fernet keys for encrypted columns (decision D18), comma-separated. The first key
    # encrypts; every key can decrypt. Rotate by putting a new key first.
    field_encryption_keys: Annotated[list[SecretStr], NoDecode] = Field(min_length=1)
    # Comma-separated in the environment, e.g. "localhost,127.0.0.1".
    allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    csrf_trusted_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    postgres_db: str = "shopbase"
    postgres_user: str = "shopbase"
    postgres_password: SecretStr
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)

    # One currency for the whole shop (decision D6).
    shop_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    media_root: Path = BASE_DIR / "media"
    # The shop's public address, for links in emails (which may be sent outside a request,
    # e.g. by the expiry command, so it cannot come from the request's host).
    site_url: HttpUrl = HttpUrl("http://localhost:8000")

    # Outgoing email (production uses SMTP; dev prints emails, tests keep them in memory).
    email_host: str = "localhost"
    email_port: int = Field(default=25, ge=1, le=65535)
    email_host_user: str = ""
    email_host_password: SecretStr = SecretStr("")
    email_use_tls: bool = False
    default_from_email: str = "ShopBase <shop@localhost>"

    # Only read by config.settings.prod.
    secure_ssl_redirect: bool = True
    trust_forwarded_proto: bool = False

    @field_validator(
        "allowed_hosts", "csrf_trusted_origins", "field_encryption_keys", mode="before"
    )
    @classmethod
    def split_comma_separated(cls, value: object) -> object:
        """Turn "a, b,c" into ["a", "b", "c"]; empty items are dropped."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("field_encryption_keys")
    @classmethod
    def check_fernet_keys(cls, keys: list[SecretStr]) -> list[SecretStr]:
        """Reject a malformed key at start-up instead of on the first encrypted save."""
        for position, key in enumerate(keys, start=1):
            try:
                Fernet(key.get_secret_value())
            except ValueError:
                # The message names the position only; it must never contain the key.
                raise ValueError(
                    f"key {position} is not a valid Fernet key (32 url-safe base64-encoded bytes)"
                ) from None
        return keys


def load_env_settings(env_file: Path | None = ENV_FILE) -> EnvSettings:
    """Read and validate the environment, raising ImproperlyConfigured on problems.

    Pass ``env_file=None`` to ignore the ``.env`` file (used by tests).
    """
    try:
        return EnvSettings(_env_file=env_file)
    except ValidationError as exc:
        problems = "\n".join(
            f"  - {'.'.join(str(part) for part in error['loc']).upper()}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False)
        )
        # "from None" matters: pydantic's own error text echoes the raw input,
        # which can contain other variables' values (including secrets).
        raise ImproperlyConfigured(f"Invalid environment configuration:\n{problems}") from None
