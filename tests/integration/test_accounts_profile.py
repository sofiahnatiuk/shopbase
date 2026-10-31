"""Customer profile: services, the profile page and the timezone kept in the session."""

import datetime
import logging

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import CustomerProfile
from apps.accounts.schemas import ProfileUpdateCommand, RegistrationCommand
from apps.accounts.services import ensure_profile, register_user, update_profile
from apps.common.middleware import TIMEZONE_SESSION_KEY

User = get_user_model()
PASSWORD = "Tr1cky-passw0rd-xyz"
PHONE = "+380671234567"

pytestmark = pytest.mark.django_db

ACCOUNT = "accounts:account"
PROFILE = "accounts:profile"
LOGIN = "accounts:login"


@pytest.fixture
def customer():
    return register_user(RegistrationCommand(email="jane@example.com", password=PASSWORD))


def profile_data(**overrides):
    data = {"phone": "+380 67 123 4567", "language": "uk", "timezone": "Europe/Kyiv"}
    data.update(overrides)
    return data


# --- services --------------------------------------------------------------------


def test_registration_creates_a_profile_with_defaults(customer):
    profile = CustomerProfile.objects.get(user=customer)

    assert (profile.phone, profile.language, profile.timezone) == ("", "en", "UTC")


def test_ensure_profile_creates_one_for_users_made_outside_registration():
    admin_made = User.objects.create_user("staff@example.com", PASSWORD)

    profile = ensure_profile(admin_made)

    assert profile.pk is not None
    assert ensure_profile(admin_made) == profile  # the second call creates nothing


def test_update_profile_saves_the_new_values(customer):
    command = ProfileUpdateCommand(phone=PHONE, language="uk", timezone="Europe/Kyiv")

    update_profile(customer, command)

    profile = CustomerProfile.objects.get(user=customer)
    assert (profile.phone, profile.language, profile.timezone) == (PHONE, "uk", "Europe/Kyiv")


def test_update_profile_logs_the_user_id_but_not_the_phone(customer, caplog):
    command = ProfileUpdateCommand(phone=PHONE, language="en", timezone="UTC")

    with caplog.at_level(logging.INFO, logger="apps.accounts"):
        update_profile(customer, command)

    assert f"id={customer.pk}" in caplog.text
    assert PHONE not in caplog.text


# --- views -----------------------------------------------------------------------


def test_profile_page_requires_login(client):
    response = client.get(reverse(PROFILE))

    assert response.status_code == 302
    assert response.url == f"{reverse(LOGIN)}?next={reverse(PROFILE)}"


def test_profile_page_shows_the_current_values(client, customer):
    update_profile(
        customer, ProfileUpdateCommand(phone=PHONE, language="uk", timezone="Asia/Tokyo")
    )
    client.force_login(customer)

    form = client.get(reverse(PROFILE)).context["form"]

    assert form.initial == {"phone": PHONE, "language": "uk", "timezone": "Asia/Tokyo"}


def test_saving_the_profile_stores_normalized_values(client, customer):
    client.force_login(customer)

    response = client.post(reverse(PROFILE), profile_data())

    assert response.status_code == 302
    assert response.url == reverse(ACCOUNT)
    profile = CustomerProfile.objects.get(user=customer)
    assert (profile.phone, profile.language, profile.timezone) == (PHONE, "uk", "Europe/Kyiv")


def test_saving_the_profile_switches_the_session_timezone(client, customer):
    client.force_login(customer)

    client.post(reverse(PROFILE), profile_data(timezone="America/New_York"))

    assert client.session[TIMEZONE_SESSION_KEY] == "America/New_York"


def test_invalid_phone_is_reported_and_nothing_is_saved(client, customer):
    client.force_login(customer)

    response = client.post(reverse(PROFILE), profile_data(phone="067 123"))

    assert response.status_code == 200
    assert "phone" in response.context["form"].errors
    assert CustomerProfile.objects.get(user=customer).phone == ""


def test_account_page_shows_the_profile(client, customer):
    update_profile(customer, ProfileUpdateCommand(phone=PHONE, language="uk", timezone="UTC"))
    client.force_login(customer)

    content = client.get(reverse(ACCOUNT)).content.decode()

    assert PHONE in content
    assert "Українська" in content


def test_account_page_works_for_a_user_without_a_profile(client):
    admin_made = User.objects.create_user("staff@example.com", PASSWORD)
    client.force_login(admin_made)

    response = client.get(reverse(ACCOUNT))

    assert response.status_code == 200
    assert CustomerProfile.objects.filter(user=admin_made).exists()


def test_account_page_shows_dates_in_the_customers_timezone(client, customer):
    customer.date_joined = datetime.datetime(2026, 1, 1, 22, 30, tzinfo=datetime.UTC)
    customer.save()
    update_profile(customer, ProfileUpdateCommand(language="en", timezone="Europe/Kyiv"))

    client.post(reverse(LOGIN), {"username": "jane@example.com", "password": PASSWORD})
    content = client.get(reverse(ACCOUNT)).content.decode()

    # 22:30 UTC is 00:30 the next day in Kyiv (UTC+2 in winter).
    assert "Jan. 2, 2026, 12:30 a.m." in content
    assert "Europe/Kyiv" in content


# --- login -----------------------------------------------------------------------


def test_logging_in_puts_the_profile_timezone_in_the_session(client, customer):
    update_profile(customer, ProfileUpdateCommand(language="en", timezone="Asia/Tokyo"))

    client.post(reverse(LOGIN), {"username": "jane@example.com", "password": PASSWORD})

    assert client.session[TIMEZONE_SESSION_KEY] == "Asia/Tokyo"


def test_registration_logs_the_customer_in_with_utc(client):
    client.post(
        reverse("accounts:register"),
        {"email": "new@example.com", "password1": PASSWORD, "password2": PASSWORD},
    )

    assert client.session[TIMEZONE_SESSION_KEY] == "UTC"


def test_logging_out_forgets_the_timezone(client, customer):
    client.post(reverse(LOGIN), {"username": "jane@example.com", "password": PASSWORD})

    client.post(reverse("accounts:logout"))

    assert TIMEZONE_SESSION_KEY not in client.session
