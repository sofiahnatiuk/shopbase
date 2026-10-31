"""Receivers for Django's authentication signals."""

from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .services import ensure_profile
from .session import remember_timezone


@receiver(user_logged_in)
def store_timezone_on_login(sender, request, user, **kwargs):
    """Put the customer's timezone in the session for ``TimezoneMiddleware``.

    A signal is used because users log in from several places (the login page, right
    after registration, the admin) and this must happen for all of them. One query at
    login saves one query on every later request.
    """
    remember_timezone(request, ensure_profile(user))
