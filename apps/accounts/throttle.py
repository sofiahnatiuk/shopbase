"""Login throttling: too many failed attempts for one email lock its password check for a while.

Brute-force protection for both the shop's and the admin's login (they share Django's
``authenticate()``). Counted per email address, not per IP: behind the reverse proxy every
request comes from the proxy's address, and an attacker can change IPs anyway. The lock
applies to whatever was typed, existing account or not, so it reveals nothing about which
accounts exist. Failures live in PostgreSQL, so every gunicorn worker sees the same count.

Trade-off: someone who knows a customer's email can keep that account locked by failing on
purpose; the lock lasts only ``LOGIN_LOCKOUT_MINUTES`` and blocks password checks only.
"""

import hashlib
import logging
from datetime import timedelta

from django.conf import settings

from apps.common.clock import Clock, system_clock

from .models import FailedLogin

logger = logging.getLogger(__name__)


def _hash(email: str) -> str:
    # The same normalisation as login itself: emails are case-insensitive (D2).
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _window_start(clock: Clock):
    return clock.now() - timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)


def login_is_locked(email: str, *, clock: Clock = system_clock) -> bool:
    """Whether ``email`` failed ``LOGIN_FAILURE_LIMIT`` times within the lockout window."""
    recent = FailedLogin.objects.filter(
        email_hash=_hash(email), created_at__gte=_window_start(clock)
    )
    return recent.count() >= settings.LOGIN_FAILURE_LIMIT


def record_failed_login(email: str, *, clock: Clock = system_clock) -> None:
    """Count one failed attempt. Attempts made while locked are not counted, so the lock
    ends ``LOGIN_LOCKOUT_MINUTES`` after the last counted failure instead of never."""
    if login_is_locked(email, clock=clock):
        return
    FailedLogin.objects.create(email_hash=_hash(email), created_at=clock.now())
    # Rows older than the window no longer matter for anyone.
    FailedLogin.objects.filter(created_at__lt=_window_start(clock)).delete()
    if login_is_locked(email, clock=clock):
        # The hash, not the address: logs are no place for personal data.
        logger.warning("Login locked after repeated failures: email hash=%s", _hash(email)[:12])


def clear_failed_logins(email: str) -> None:
    """Forget the failures for ``email`` (after a successful login)."""
    FailedLogin.objects.filter(email_hash=_hash(email)).delete()
