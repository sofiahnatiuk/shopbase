"""EncryptedTextField, tested through CustomerProfile.phone (decision D18)."""

import pytest
from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import FieldError, ImproperlyConfigured
from django.db import connection
from django.test import override_settings

from apps.accounts.models import CustomerProfile

User = get_user_model()
PHONE = "+380671234567"

pytestmark = pytest.mark.django_db


@pytest.fixture
def profile():
    user = User.objects.create_user("jane@example.com", "Tr1cky-passw0rd-xyz")
    return CustomerProfile.objects.create(user=user, phone=PHONE)


def raw_phone(profile):
    """The phone column exactly as stored, bypassing the field's decryption."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT phone FROM accounts_customerprofile WHERE id = %s", [profile.pk])
        return cursor.fetchone()[0]


def test_value_round_trips_as_plain_text(profile):
    assert CustomerProfile.objects.get(pk=profile.pk).phone == PHONE


def test_database_holds_a_fernet_token_not_the_plain_value(profile):
    stored = raw_phone(profile)

    assert PHONE not in stored
    current_key = Fernet(settings.FIELD_ENCRYPTION_KEYS[0])
    assert current_key.decrypt(stored.encode()).decode() == PHONE


def test_same_value_encrypts_differently_each_time(profile):
    """Fernet uses a random IV, so equal values cannot be spotted in the table."""
    first = raw_phone(profile)
    profile.save()

    assert raw_phone(profile) != first


def test_empty_value_is_stored_unencrypted(profile):
    profile.phone = ""
    profile.save()

    assert raw_phone(profile) == ""
    assert CustomerProfile.objects.get(pk=profile.pk).phone == ""


def test_rows_written_with_an_old_key_stay_readable_after_rotation(profile):
    old_key = settings.FIELD_ENCRYPTION_KEYS[0]
    new_key = Fernet.generate_key().decode()

    with override_settings(FIELD_ENCRYPTION_KEYS=[new_key, old_key]):
        reloaded = CustomerProfile.objects.get(pk=profile.pk)
        assert reloaded.phone == PHONE

        # Saving re-encrypts with the first (newest) key.
        reloaded.save()
        assert Fernet(new_key).decrypt(raw_phone(profile).encode()).decode() == PHONE


def test_missing_key_is_reported_without_the_stored_value(profile):
    with (
        override_settings(FIELD_ENCRYPTION_KEYS=[Fernet.generate_key().decode()]),
        pytest.raises(ImproperlyConfigured) as error,
    ):
        CustomerProfile.objects.get(pk=profile.pk)

    assert "CustomerProfile.phone" in str(error.value)
    assert raw_phone(profile) not in str(error.value)


def test_filtering_on_the_value_is_refused(profile):
    """An equality filter would compare against a fresh token and silently match nothing."""
    with pytest.raises(FieldError, match="encrypted"):
        CustomerProfile.objects.filter(phone=PHONE).exists()


def test_isnull_lookup_is_allowed(profile):
    assert CustomerProfile.objects.filter(phone__isnull=False).count() == 1
