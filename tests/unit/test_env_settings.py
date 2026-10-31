import traceback

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

from config.settings.env import EnvSettings, load_env_settings

SECRET = "unit-test-secret-value"
DB_PASSWORD = "unit-test-db-password"
ENCRYPTION_KEY = Fernet.generate_key().decode()


@pytest.fixture
def clean_env(monkeypatch):
    """Start every test with none of the variables the settings model reads."""
    for name in EnvSettings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    return monkeypatch


@pytest.fixture
def required_env(clean_env):
    clean_env.setenv("SECRET_KEY", SECRET)
    clean_env.setenv("POSTGRES_PASSWORD", DB_PASSWORD)
    clean_env.setenv("FIELD_ENCRYPTION_KEYS", ENCRYPTION_KEY)
    return clean_env


def test_defaults_apply_when_only_required_variables_are_set(required_env):
    settings = load_env_settings(env_file=None)

    assert settings.postgres_host == "localhost"
    assert settings.postgres_port == 5432
    assert settings.shop_currency == "USD"
    assert settings.log_level == "INFO"
    assert settings.allowed_hosts == []
    assert settings.secure_ssl_redirect is True
    assert settings.trust_forwarded_proto is False


def test_comma_separated_lists_are_split_and_trimmed(required_env):
    required_env.setenv("ALLOWED_HOSTS", " shop.example.com, www.example.com ,,")
    required_env.setenv("CSRF_TRUSTED_ORIGINS", "https://shop.example.com")

    settings = load_env_settings(env_file=None)

    assert settings.allowed_hosts == ["shop.example.com", "www.example.com"]
    assert settings.csrf_trusted_origins == ["https://shop.example.com"]


def test_empty_list_variable_gives_empty_list(required_env):
    required_env.setenv("ALLOWED_HOSTS", "")

    assert load_env_settings(env_file=None).allowed_hosts == []


def test_missing_required_variables_are_reported_by_name(clean_env):
    with pytest.raises(ImproperlyConfigured) as error:
        load_env_settings(env_file=None)

    message = str(error.value)
    assert "SECRET_KEY" in message
    assert "POSTGRES_PASSWORD" in message
    assert "FIELD_ENCRYPTION_KEYS" in message


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("SHOP_CURRENCY", "usd"),
        ("SHOP_CURRENCY", "DOLLARS"),
        ("POSTGRES_PORT", "0"),
        ("POSTGRES_PORT", "not-a-number"),
        ("LOG_LEVEL", "LOUD"),
    ],
)
def test_invalid_values_are_rejected(required_env, name, value):
    required_env.setenv(name, value)

    with pytest.raises(ImproperlyConfigured, match=name):
        load_env_settings(env_file=None)


def test_error_output_never_contains_secret_values(required_env):
    required_env.setenv("SHOP_CURRENCY", "usd")

    with pytest.raises(ImproperlyConfigured) as error:
        load_env_settings(env_file=None)

    # The full traceback is what ends up in logs, so check that rather than just str().
    rendered = "".join(traceback.format_exception(error.value))
    assert SECRET not in rendered
    assert DB_PASSWORD not in rendered


def test_secrets_are_masked_in_repr(required_env):
    settings = load_env_settings(env_file=None)

    assert SECRET not in repr(settings)
    assert DB_PASSWORD not in repr(settings)
    assert settings.secret_key.get_secret_value() == SECRET


def test_env_file_is_read_and_real_environment_wins(clean_env, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "SECRET_KEY=from-file\nPOSTGRES_PASSWORD=from-file\nPOSTGRES_HOST=file-host\n"
        f"FIELD_ENCRYPTION_KEYS={ENCRYPTION_KEY}\n",
        encoding="utf-8",
    )
    clean_env.setenv("POSTGRES_HOST", "environment-host")

    settings = load_env_settings(env_file=env_file)

    assert settings.secret_key.get_secret_value() == "from-file"
    assert settings.postgres_host == "environment-host"


def test_several_encryption_keys_are_read_in_order(required_env):
    new_key = Fernet.generate_key().decode()
    required_env.setenv("FIELD_ENCRYPTION_KEYS", f" {new_key} , {ENCRYPTION_KEY},")

    keys = load_env_settings(env_file=None).field_encryption_keys

    assert [key.get_secret_value() for key in keys] == [new_key, ENCRYPTION_KEY]


@pytest.mark.parametrize("value", ["", " , ", "not-a-fernet-key"])
def test_missing_or_malformed_encryption_keys_are_rejected(required_env, value):
    required_env.setenv("FIELD_ENCRYPTION_KEYS", value)

    with pytest.raises(ImproperlyConfigured, match="FIELD_ENCRYPTION_KEYS"):
        load_env_settings(env_file=None)


def test_malformed_encryption_key_is_not_echoed(required_env):
    """The error names the bad key's position, never the key itself."""
    bad_key = "almost-a-key-but-not-quite-" + ENCRYPTION_KEY[:10]
    required_env.setenv("FIELD_ENCRYPTION_KEYS", f"{ENCRYPTION_KEY},{bad_key}")

    with pytest.raises(ImproperlyConfigured) as error:
        load_env_settings(env_file=None)

    rendered = "".join(traceback.format_exception(error.value))
    assert "key 2" in rendered
    assert bad_key not in rendered
    assert ENCRYPTION_KEY not in rendered


def test_encryption_keys_are_masked_in_repr(required_env):
    assert ENCRYPTION_KEY not in repr(load_env_settings(env_file=None))
