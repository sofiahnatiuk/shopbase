"""Report range and summary. No database."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from apps.reports.queries import summarize
from apps.reports.schemas import DailySales, ReportRange


def test_day_boundaries_follow_the_reports_timezone():
    period = ReportRange(start=date(2026, 1, 1), end=date(2026, 1, 1), timezone="Europe/Kyiv")

    since, until = period.utc_bounds()

    # Kyiv is UTC+2 in winter: 1 January runs from 31 December 22:00 UTC to 1 January 22:00 UTC.
    assert since.astimezone(UTC) == datetime(2025, 12, 31, 22, 0, tzinfo=UTC)
    assert until.astimezone(UTC) == datetime(2026, 1, 1, 22, 0, tzinfo=UTC)


def test_summer_time_is_handled_by_the_timezone_database():
    period = ReportRange(start=date(2026, 7, 1), end=date(2026, 7, 1), timezone="Europe/Kyiv")

    assert period.utc_bounds()[0].astimezone(UTC).hour == 21  # UTC+3 in summer


@pytest.mark.parametrize(
    "fields",
    [
        {"start": date(2026, 2, 1), "end": date(2026, 1, 1)},
        {"start": date(2025, 1, 1), "end": date(2026, 1, 2)},  # 367 days
        {"start": date(2026, 1, 1), "end": date(2026, 1, 2), "timezone": "Mars/Base"},
    ],
    ids=["reversed", "too-long", "unknown-timezone"],
)
def test_invalid_ranges(fields):
    with pytest.raises(ValidationError):
        ReportRange(**fields)


def test_summary_adds_up_with_exact_decimals():
    days = [
        DailySales(day=date(2026, 1, 1), orders=2, revenue=Decimal("0.10"), discounts=Decimal("0")),
        DailySales(
            day=date(2026, 1, 2), orders=1, revenue=Decimal("0.20"), discounts=Decimal("0.05")
        ),
        DailySales(day=date(2026, 1, 3), orders=0, revenue=Decimal("0"), discounts=Decimal("0")),
    ]

    summary = summarize(days)

    assert (summary.orders, summary.revenue, summary.discounts) == (
        3,
        Decimal("0.30"),
        Decimal("0.05"),
    )
    assert summary.average_order == Decimal("0.10")


def test_summary_of_no_sales():
    assert summarize([]).average_order == Decimal("0.00")
