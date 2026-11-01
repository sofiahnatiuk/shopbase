"""Where code gets "now" from, so tests can control time.

Services that make decisions based on time (reservation expiry, later report ranges) take a
``clock`` argument defaulting to ``system_clock``. Tests pass ``tests.fakes.clock.FakeClock``
and move it forward instead of sleeping or patching ``timezone.now``.
"""

from datetime import datetime
from typing import Protocol

from django.utils import timezone


class Clock(Protocol):
    """Where services get the current time from (decision D23); tests pass a ``FakeClock``."""

    def now(self) -> datetime:
        """The current time, timezone-aware (UTC)."""
        ...


class SystemClock:
    """The real clock: Django's ``timezone.now()``."""

    def now(self) -> datetime:
        return timezone.now()


system_clock = SystemClock()
