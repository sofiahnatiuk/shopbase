"""Typed environment configuration, loaded once at start-up (decision D3).

Django settings modules read everything environment-specific from here, so a
missing or malformed variable fails fast with a readable message instead of
surfacing later as an obscure error.
"""

from pathlib import Path
from typing import Annotated, Literal

from django.core.exceptions import ImproperlyConfigured
from pydantic import Field, SecretStr, ValidationError, field_validator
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

    # Only read by config.settings.prod.
    secure_ssl_redirect: bool = True
    trust_forwarded_proto: bool = False

    @field_validator("allowed_hosts", "csrf_trusted_origins", mode="before")
    @classmethod
    def split_comma_separated(cls, value: object) -> object:
        """Turn "a, b,c" into ["a", "b", "c"]; empty items are dropped."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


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
