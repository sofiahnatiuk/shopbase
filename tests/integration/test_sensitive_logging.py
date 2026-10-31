"""Request IDs and sensitive data through the whole stack: client, middleware, error reports."""

import sys
from unittest import mock

import pytest
from django.urls import reverse
from django.views.debug import ExceptionReporter, SafeExceptionReporterFilter

from apps.accounts.schemas import AddressCommand
from apps.accounts.services import add_address

pytestmark = pytest.mark.django_db

STREET = "Khreshchatyk St 22"


def test_every_response_carries_a_request_id(client):
    response = client.get(reverse("health"))

    assert len(response["X-Request-ID"]) == 32


def test_registration_passwords_are_hidden_from_error_reports(client):
    response = client.post(
        reverse("accounts:register"),
        {"email": "jane@example.com", "password1": "Tr1cky-pass", "password2": "Tr1cky-pass"},
    )

    shown = SafeExceptionReporterFilter().get_post_parameters(response.wsgi_request)

    assert (
        shown["password1"] == shown["password2"] == SafeExceptionReporterFilter.cleansed_substitute
    )
    assert shown["email"] == "jane@example.com"


@pytest.mark.parametrize(
    ("url", "fields"),
    [("accounts:profile", ("phone",)), ("accounts:address_add", ("line1", "line2"))],
)
def test_phone_and_street_are_hidden_from_error_reports(client, django_user_model, url, fields):
    client.force_login(django_user_model.objects.create_user("jane@example.com", "x"))

    response = client.post(reverse(url), dict.fromkeys(fields, "secret value"))

    shown = SafeExceptionReporterFilter().get_post_parameters(response.wsgi_request)
    assert all(shown[field] == SafeExceptionReporterFilter.cleansed_substitute for field in fields)


def test_the_street_in_a_failing_service_is_hidden_from_error_reports(django_user_model):
    user = django_user_model.objects.create_user("jane@example.com", "x")
    command = AddressCommand(
        recipient_name="Jane", line1=STREET, city="Kyiv", postal_code="01001", country="UA"
    )

    with mock.patch("apps.accounts.services._lock_address_book", side_effect=RuntimeError):
        try:
            add_address(user, command)
        except RuntimeError:
            frames = ExceptionReporter(None, *sys.exc_info()).get_traceback_frames()

    # The local variables an error report would show (the debug page, mails to admins),
    # from add_address down; this test's own frame holds the command, of course.
    below_test = frames[1:]
    assert any(frame["function"] == "add_address" for frame in below_test)
    assert not any(STREET in str(value) for frame in below_test for _, value in frame["vars"])
