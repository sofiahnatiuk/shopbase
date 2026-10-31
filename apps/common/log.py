"""Logging filters: request IDs on every line, and redaction of sensitive values.

Both are attached to the handlers in ``settings.LOGGING`` (not to loggers), so they also
apply to Django's own loggers and to anything a third-party library logs.
"""

import contextvars
import logging
import re

# The ID of the request being handled on this thread (or asyncio task). Set by
# ``apps.common.middleware.RequestIdMiddleware``; "-" outside a request, e.g. in a
# management command.
current_request_id = contextvars.ContextVar("current_request_id", default="-")


class RequestIdFilter(logging.Filter):
    """Adds ``%(request_id)s`` to every record, so one request's lines can be found together."""

    def filter(self, record):
        record.request_id = current_request_id.get()
        return True


# Keys whose values must never reach the logs: passwords and secrets, cookies and session
# IDs, and the fields stored encrypted (D18: phone, street lines). Bare "token" is left out
# on purpose: reservation tokens identify a reservation and are no secret, while access and
# CSRF tokens all have a prefix (``csrf_token``, ``access_token``).
_SENSITIVE_KEY = (
    r"[\w-]*(?:password|passwd|secret|api[_-]?key|authorization|cookie|session_?id|csrf"
    r"|phone|street|line[12]|card_?number|cvc|cvv)[\w-]*"
    r"|[\w-]+_token"
)
# key=value, key: value, 'key': 'value' and "key": "value" (dict reprs and JSON). The value
# is a quoted string, a list (a QueryDict repr), an HTTP auth scheme plus credentials, or
# one unquoted word.
_KEY_VALUE = re.compile(
    rf"""(?P<key>(?P<quote>['"]?)\b(?:{_SENSITIVE_KEY})(?P=quote)\s*[:=]\s*)"""
    r"""(?P<value>'[^']*'|"[^"]*"|\[[^\]]*\]|(?:Bearer|Basic|Token)\s+[^\s,;&}]+|[^\s,;&}]+)""",
    re.IGNORECASE,
)
# Emails keep their first letter and domain: enough to tell two customers apart while
# debugging, not enough to contact them. PostgreSQL puts them in unique-violation details,
# e.g. ``Key (lower(email))=(jane@example.com) already exists``.
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")

REDACTED = "[redacted]"


def redact(text):
    """Return ``text`` with sensitive values and email addresses masked."""

    def mask_value(match):
        value = match["value"]
        quote = value[0] if value[0] in "'\"" else ""
        return f"{match['key']}{quote}{REDACTED}{quote}"

    text = _KEY_VALUE.sub(mask_value, text)
    return _EMAIL.sub(r"\1***@\2", text)


class RedactingFilter(logging.Filter):
    """Masks sensitive values in the message, the exception text and the stack info.

    Our own log calls only log IDs; this is the safety net for everything else, such as
    database errors that quote the offending value. The message is formatted here (args
    merged in), redacted and stored back, so every handler prints the redacted text.
    """

    def filter(self, record):
        try:
            record.msg = redact(record.getMessage())
            record.args = None
            if record.exc_info and not record.exc_text:
                # Formatters reuse exc_text when it is set, so the traceback is printed
                # in its redacted form.
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            if record.exc_text:
                record.exc_text = redact(record.exc_text)
            if record.stack_info:
                record.stack_info = redact(record.stack_info)
        except Exception:
            # Never lose a log line and never let logging crash the request. Without a
            # successful redaction nothing of the original text is safe to print.
            record.msg = "[log message withheld: redaction failed]"
            record.args = None
            record.exc_info = record.exc_text = record.stack_info = None
        return True
