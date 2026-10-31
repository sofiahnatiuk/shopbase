"""Values the accounts app keeps in the visitor's session."""

from apps.common.middleware import TIMEZONE_SESSION_KEY

from .models import CustomerProfile


def remember_timezone(request, profile: CustomerProfile) -> None:
    """Make later requests use the profile's timezone (read by ``TimezoneMiddleware``)."""
    request.session[TIMEZONE_SESSION_KEY] = profile.timezone
