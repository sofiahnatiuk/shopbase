import pytest
from django.conf import settings
from django.core.management import call_command

from config.settings import base


def test_datetimes_are_timezone_aware_and_stored_in_utc():
    assert settings.USE_TZ is True
    assert settings.TIME_ZONE == "UTC"


def test_custom_user_model_is_configured():
    assert settings.AUTH_USER_MODEL == "accounts.User"


def test_argon2_is_the_only_hasher_in_base_settings():
    # The test settings swap in a fast hasher, so inspect the base module directly.
    assert base.PASSWORD_HASHERS == ["django.contrib.auth.hashers.Argon2PasswordHasher"]


def test_database_is_postgresql():
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"


def test_supported_languages():
    assert [code for code, _name in settings.LANGUAGES] == ["en", "uk"]


def test_shop_currency_is_a_three_letter_code():
    assert len(settings.SHOP_CURRENCY) == 3


def test_django_system_checks_pass():
    call_command("check")


@pytest.mark.django_db
def test_models_and_migrations_are_in_sync():
    # Exits with an error (failing the test) if a model change has no migration.
    call_command("makemigrations", check=True, dry_run=True, verbosity=0)
