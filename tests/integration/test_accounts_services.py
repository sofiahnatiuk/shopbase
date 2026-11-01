import logging
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction

from apps.accounts.exceptions import EmailAlreadyRegisteredError
from apps.accounts.schemas import RegistrationCommand
from apps.accounts.services import register_user
from apps.common.exceptions import ShopBaseError

User = get_user_model()
PASSWORD = "Tr1cky-passw0rd-xyz"

pytestmark = pytest.mark.django_db


def command(**overrides):
    data = {"email": "jane@example.com", "password": PASSWORD, "first_name": "Jane"}
    data.update(overrides)
    return RegistrationCommand(**data)


def test_register_user_creates_an_account_with_a_hashed_password():
    user = register_user(command(last_name="Doe"))

    saved = User.objects.get(pk=user.pk)
    assert saved.email == "jane@example.com"
    assert (saved.first_name, saved.last_name) == ("Jane", "Doe")
    assert saved.check_password(PASSWORD)
    assert saved.password != PASSWORD
    assert (saved.is_staff, saved.is_superuser, saved.is_active) == (False, False, True)


@pytest.mark.parametrize(
    "second_email", ["jane@example.com", "JANE@example.com", "Jane@Example.COM"]
)
def test_duplicate_email_is_rejected_regardless_of_case(second_email):
    register_user(command())

    with pytest.raises(EmailAlreadyRegisteredError) as error:
        register_user(command(email=second_email))

    assert User.objects.count() == 1
    assert error.value.email == "jane@example.com"
    # The message must not carry personal data into logs and tracebacks.
    assert "jane@example.com" not in str(error.value)


def test_already_registered_error_is_a_shopbase_error():
    assert issubclass(EmailAlreadyRegisteredError, ShopBaseError)


def test_the_service_still_works_after_a_rejected_duplicate():
    register_user(command())
    with pytest.raises(EmailAlreadyRegisteredError):
        register_user(command())

    # The failed INSERT must not leave the surrounding transaction broken.
    register_user(command(email="other@example.com"))

    assert User.objects.count() == 2


def test_unrelated_integrity_errors_are_not_reported_as_duplicate_email():
    with (
        mock.patch.object(User.objects, "create_user", side_effect=IntegrityError("boom")),
        pytest.raises(IntegrityError, match="boom"),
    ):
        register_user(command())


def test_registration_is_logged_without_the_email_address(caplog):
    with caplog.at_level(logging.INFO, logger="apps.accounts.services"):
        user = register_user(command())

    assert f"id={user.pk}" in caplog.text
    assert "jane@example.com" not in caplog.text


def test_database_itself_rejects_emails_that_differ_only_by_case():
    """The constraint holds even for code that bypasses the manager and the service."""
    User.objects.create_user("case@example.com", PASSWORD)

    with (
        pytest.raises(IntegrityError) as error,
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "INSERT INTO accounts_user"
            " (password, is_superuser, email, first_name, last_name,"
            "  is_staff, is_active, date_joined)"
            " VALUES (%s, false, %s, '', '', false, true, now())",
            ["unusable", "CASE@example.com"],
        )

    assert "accounts_user_email_ci_unique" in str(error.value)


def test_model_validation_rejects_a_case_variant_of_an_existing_email():
    """This is what the admin's forms run, so staff get a message instead of a crash."""
    User.objects.create_user("dup@example.com", PASSWORD)

    with pytest.raises(ValidationError) as error:
        User(email="DUP@example.com").full_clean(exclude=["password"])

    assert "email" in error.value.message_dict
