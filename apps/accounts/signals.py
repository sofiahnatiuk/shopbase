"""Receivers for Django's authentication signals."""

from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from .services import ensure_profile
from .session import remember_timezone
from .throttle import clear_failed_logins, record_failed_login


@receiver(user_logged_in)
def store_timezone_on_login(sender, request, user, **kwargs):
    """Put the customer's timezone in the session for ``TimezoneMiddleware``.

    A signal is used because users log in from several places (the login page, right
    after registration, the admin) and this must happen for all of them. One query at
    login saves one query on every later request.
    """
    remember_timezone(request, ensure_profile(user))


@receiver(user_login_failed)
def count_failed_login(sender, credentials, request=None, **kwargs):
    """Count every failed attempt, from any login page, towards the login throttle."""
    email = credentials.get("username")
    if email:
        record_failed_login(email)


@receiver(user_logged_in)
def reset_failed_logins(sender, request, user, **kwargs):
    """A successful login starts the count from zero."""
    clear_failed_logins(user.email)
