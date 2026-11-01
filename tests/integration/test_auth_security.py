"""Authentication hardening: login throttling, password change, and who may grant rights in
the user admin."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import Permission
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts.models import FailedLogin, User
from apps.accounts.throttle import login_is_locked, record_failed_login
from tests.fakes.clock import FakeClock

pytestmark = pytest.mark.django_db

PASSWORD = "Correct-horse-battery-1"
LOGIN = reverse("accounts:login")
LIMIT = settings.LOGIN_FAILURE_LIMIT


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user("jane@example.com", PASSWORD)


def log_in(client, email, password, url=LOGIN):
    return client.post(url, {"username": email, "password": password})


def fail_until_locked(client, email):
    for _ in range(LIMIT):
        log_in(client, email, "wrong password")


# --- login throttling --------------------------------------------------------------


def test_the_right_password_is_refused_once_the_email_is_locked(client, customer):
    fail_until_locked(client, "jane@example.com")

    response = log_in(client, "jane@example.com", PASSWORD)

    assert "_auth_user_id" not in client.session
    assert "Too many failed attempts. Try again in 15 minutes." in response.content.decode()


def test_fewer_failures_than_the_limit_do_not_lock(client, customer):
    for _ in range(LIMIT - 1):
        log_in(client, "jane@example.com", "wrong password")

    log_in(client, "jane@example.com", PASSWORD)

    assert client.session["_auth_user_id"] == str(customer.pk)


def test_a_successful_login_starts_the_count_again(client, customer):
    for _ in range(LIMIT - 1):
        log_in(client, "jane@example.com", "wrong password")
    log_in(client, "jane@example.com", PASSWORD)

    assert FailedLogin.objects.count() == 0


def test_the_lock_is_per_email_and_ignores_case(client, customer, django_user_model):
    django_user_model.objects.create_user("bob@example.com", PASSWORD)
    fail_until_locked(client, "JANE@example.com")

    assert login_is_locked("jane@example.com")
    log_in(client, "bob@example.com", PASSWORD)
    assert client.session["_auth_user_id"]  # someone else's address is not affected


def test_unknown_emails_lock_the_same_way_so_nothing_is_revealed(client):
    fail_until_locked(client, "nobody@example.com")

    response = log_in(client, "nobody@example.com", "anything")

    assert "Too many failed attempts" in response.content.decode()


def test_the_admin_login_is_throttled_too(client, django_user_model):
    django_user_model.objects.create_superuser("boss@example.com", PASSWORD)
    admin_login = reverse("admin:login")
    for _ in range(LIMIT):
        log_in(client, "boss@example.com", "wrong password", admin_login)

    log_in(client, "boss@example.com", PASSWORD, admin_login)

    assert "_auth_user_id" not in client.session


def test_the_lock_ends_after_the_window():
    clock = FakeClock()
    for _ in range(LIMIT):
        record_failed_login("jane@example.com", clock=clock)
    assert login_is_locked("jane@example.com", clock=clock)

    clock.advance(minutes=settings.LOGIN_LOCKOUT_MINUTES, seconds=1)

    assert not login_is_locked("jane@example.com", clock=clock)


def test_attempts_while_locked_do_not_extend_the_lock():
    clock = FakeClock()
    for _ in range(LIMIT):
        record_failed_login("jane@example.com", clock=clock)
    clock.advance(minutes=10)
    record_failed_login("jane@example.com", clock=clock)  # while locked: not counted

    clock.advance(minutes=6)

    assert not login_is_locked("jane@example.com", clock=clock)


def test_only_a_hash_of_the_email_is_stored(client):
    log_in(client, "jane@example.com", "wrong password")

    stored = FailedLogin.objects.get().email_hash
    assert "jane" not in stored
    assert len(stored) == 64


# --- password change ---------------------------------------------------------------

CHANGE = reverse("accounts:password_change")


def test_changing_the_password_needs_a_login(client):
    assert reverse("accounts:login") in client.get(CHANGE).url


def test_changing_the_password_logs_out_other_devices_only(client, customer):
    other_device = Client()
    other_device.force_login(customer)
    client.force_login(customer)

    response = client.post(
        CHANGE,
        {
            "old_password": PASSWORD,
            "new_password1": "A-new-and-long-password-2",
            "new_password2": "A-new-and-long-password-2",
        },
        follow=True,
    )

    assert "Your password has been changed." in response.content.decode()
    customer.refresh_from_db()
    assert customer.check_password("A-new-and-long-password-2")
    assert client.get(reverse("accounts:account")).status_code == 200  # this device stays
    assert reverse("accounts:login") in other_device.get(reverse("accounts:account")).url


def test_the_old_password_is_required(client, customer):
    client.force_login(customer)

    client.post(
        CHANGE,
        {
            "old_password": "not my password",
            "new_password1": "A-new-and-long-password-2",
            "new_password2": "A-new-and-long-password-2",
        },
    )

    customer.refresh_from_db()
    assert customer.check_password(PASSWORD)


# --- who may grant rights in the user admin ---------------------------------------


@pytest.fixture
def user_editor(django_user_model):
    """Staff allowed to edit users (e.g. to fix a customer's name), not a superuser."""
    editor = django_user_model.objects.create_user("editor@example.com", PASSWORD, is_staff=True)
    editor.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_user", "change_user", "delete_user"])
    )
    return editor


def admin_request(user):
    request = RequestFactory().get("/")
    request.user = user
    return request


def test_staff_who_edit_users_cannot_grant_rights(user_editor):
    user_admin = admin.site._registry[User]

    readonly = user_admin.get_readonly_fields(admin_request(user_editor), user_editor)

    assert {"is_staff", "is_superuser", "groups", "user_permissions"} <= set(readonly)


def test_a_superuser_can_still_grant_rights(admin_user):
    user_admin = admin.site._registry[User]

    readonly = user_admin.get_readonly_fields(admin_request(admin_user), admin_user)

    assert "is_superuser" not in readonly


def test_promoting_yourself_through_the_admin_has_no_effect(client, user_editor):
    client.force_login(user_editor)
    url = reverse("admin:accounts_user_change", args=[user_editor.pk])
    page = client.get(url)
    assert page.status_code == 200
    form = page.context["adminform"].form
    data = {name: form.initial.get(name) or "" for name in ("email", "first_name", "last_name")}
    data.update(is_active="on", is_staff="on", is_superuser="on")
    for prefix in ("profile", "addresses"):
        data.update({f"{prefix}-TOTAL_FORMS": "0", f"{prefix}-INITIAL_FORMS": "0"})

    client.post(url, data)

    user_editor.refresh_from_db()
    assert not user_editor.is_superuser


def test_staff_cannot_open_a_superusers_account_or_password_form(client, user_editor, admin_user):
    client.force_login(user_editor)

    password_page = reverse("admin:auth_user_password_change", args=[admin_user.pk])
    assert client.get(password_page).status_code in (403, 404)
    assert (
        client.post(reverse("admin:accounts_user_change", args=[admin_user.pk]), {}).status_code
        == 403
    )
    assert (
        client.post(
            reverse("admin:accounts_user_delete", args=[admin_user.pk]), {"post": "yes"}
        ).status_code
        == 403
    )
    assert User.objects.filter(pk=admin_user.pk).exists()


def test_failed_login_window_settings_are_sane():
    assert LIMIT >= 3
    assert timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES) <= timedelta(hours=1)
