"""Project middleware."""

import logging
import zoneinfo

from django.utils import timezone

logger = logging.getLogger(__name__)

# Session entry holding the IANA timezone name to show times in. Written by the accounts
# app (at login and when the profile is saved); this module only reads it, so ``common``
# does not depend on ``accounts``.
TIMEZONE_SESSION_KEY = "shopbase_timezone"


class TimezoneMiddleware:
    """Show dates and times in the visitor's own timezone.

    Values are always stored in UTC (``USE_TZ=True``). Activating a timezone only changes
    how templates and forms display and read them. The name comes from the session rather
    than the user's profile, so this costs no database query per request.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        name = request.session.get(TIMEZONE_SESSION_KEY)
        if name:
            try:
                timezone.activate(zoneinfo.ZoneInfo(name))
            except (zoneinfo.ZoneInfoNotFoundError, ValueError):
                # For example a timezone removed in a tzdata update. Fall back to UTC
                # and forget the bad value instead of failing on every request.
                logger.warning("Unknown timezone in session, falling back to UTC: %r", name)
                del request.session[TIMEZONE_SESSION_KEY]
                timezone.deactivate()
        else:
            timezone.deactivate()
        return self.get_response(request)
