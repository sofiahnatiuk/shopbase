"""Project middleware."""

import logging
import re
import uuid
import zoneinfo

from django.utils import timezone

from .log import current_request_id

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


class RequestIdMiddleware:
    """Give every request an ID, put it on every log line and return it to the client.

    An ``X-Request-ID`` sent by the reverse proxy (or the client) is reused, so one ID
    follows the request through every hop; otherwise a new one is made. A received value
    is used only if it is short and plain, because it is written into log lines.
    """

    HEADER = "X-Request-ID"
    SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        received = request.headers.get(self.HEADER, "")
        request_id = received if self.SAFE_ID.fullmatch(received) else uuid.uuid4().hex
        request.request_id = request_id
        context_token = current_request_id.set(request_id)
        try:
            response = self.get_response(request)
        finally:
            # Threads are reused between requests; never leave this ID behind.
            current_request_id.reset(context_token)
        response[self.HEADER] = request_id
        return response
