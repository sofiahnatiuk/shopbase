import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from config.settings import base

User = get_user_model()
PASSWORD = "S3cret-pass-phrase"

pytestmark = pytest.mark.django_db


def test_create_user_normalizes_email_and_hashes_password():
    user = User.objects.create_user("Jane.Doe@Example.COM", PASSWORD)

    assert user.email == "jane.doe@example.com"
    assert user.check_password(PASSWORD)
    assert user.password != PASSWORD
    assert (user.is_staff, user.is_superuser, user.is_active) == (False, False, True)


def test_create_user_without_email_is_rejected():
    with pytest.raises(ValueError, match="email"):
        User.objects.create_user("", PASSWORD)


def test_create_user_without_password_gets_unusable_password():
    user = User.objects.create_user("nopassword@example.com")

    assert user.has_usable_password() is False


def test_create_superuser_sets_staff_and_superuser_flags():
    user = User.objects.create_superuser("root@example.com", PASSWORD)

    assert user.is_staff is True
    assert user.is_superuser is True


@pytest.mark.parametrize("flag", ["is_staff", "is_superuser"])
def test_create_superuser_rejects_missing_privileges(flag):
    with pytest.raises(ValueError, match=flag):
        User.objects.create_superuser("root@example.com", PASSWORD, **{flag: False})


def test_email_must_be_unique_regardless_of_case():
    User.objects.create_user("same@example.com", PASSWORD)

    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user("SAME@example.com", PASSWORD)


def test_clean_lowercases_email_for_forms_that_bypass_the_manager():
    user = User(email="Mixed@Case.Example")

    user.clean()

    assert user.email == "mixed@case.example"


def test_string_representation_is_the_email():
    assert str(User(email="shown@example.com")) == "shown@example.com"


def test_passwords_are_hashed_with_argon2_under_production_hashers(settings):
    settings.PASSWORD_HASHERS = base.PASSWORD_HASHERS

    user = User.objects.create_user("argon@example.com", PASSWORD)

    assert user.password.startswith("argon2$")
    assert user.check_password(PASSWORD)
