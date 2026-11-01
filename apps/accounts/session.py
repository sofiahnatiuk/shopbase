"""Values the accounts app keeps for the visitor between requests: the timezone in the
session, the language in Django's language cookie."""

from django.conf import settings
from django.utils import translation

from apps.common.middleware import TIMEZONE_SESSION_KEY

from .models import CustomerProfile


def remember_timezone(request, profile: CustomerProfile) -> None:
    """Make later requests use the profile's timezone (read by ``TimezoneMiddleware``)."""
    request.session[TIMEZONE_SESSION_KEY] = profile.timezone


def use_language(request, language: str) -> None:
    """Switch the rest of this request to ``language``.

    Needed before adding a flash message after a language change: the message text is
    translated when it is stored, at the end of this request.
    """
    translation.activate(language)
    request.LANGUAGE_CODE = language


def remember_language(response, language: str):
    """Make later requests use ``language`` (read by Django's ``LocaleMiddleware``).

    A cookie, not the session, because the choice must survive logging out and work for
    visitors who are not logged in.
    """
    response.set_cookie(
        settings.LANGUAGE_COOKIE_NAME,
        language,
        max_age=settings.LANGUAGE_COOKIE_AGE,
        path=settings.LANGUAGE_COOKIE_PATH,
        domain=settings.LANGUAGE_COOKIE_DOMAIN,
        secure=settings.LANGUAGE_COOKIE_SECURE,
        httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
        samesite=settings.LANGUAGE_COOKIE_SAMESITE,
    )
    return response
