"""A clock that only moves when told to."""

from datetime import UTC, datetime, timedelta


class FakeClock:
    def __init__(self, start: datetime | None = None):
        self._now = start or datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta) -> None:
        """``clock.advance(minutes=31)``; accepts the same arguments as ``timedelta``."""
        self._now += timedelta(**delta)
