"""Report input and output as Pydantic models (structured data between SQL and pages/CSV)."""

import zoneinfo
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Self

from django.utils.translation import gettext as _
from pydantic import BaseModel, ConfigDict, model_validator

MAX_RANGE_DAYS = 366


class ReportRange(BaseModel):
    """A period of whole days, both ends included, in a given timezone."""

    model_config = ConfigDict(frozen=True)

    start: date
    end: date
    timezone: str = "UTC"

    @model_validator(mode="after")
    def check(self) -> Self:
        # Translated: the report form shows these messages to staff as they are (validation
        # runs inside the request, so the viewer's language is active).
        if self.end < self.start:
            raise ValueError(_("The end date is before the start date."))
        if (self.end - self.start).days >= MAX_RANGE_DAYS:
            raise ValueError(
                _("A report can cover at most %(days)d days.") % {"days": MAX_RANGE_DAYS}
            )
        try:
            zoneinfo.ZoneInfo(self.timezone)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            # ZoneInfoNotFoundError is a KeyError, which Pydantic would not report as a
            # validation error; turn it into one.
            raise ValueError(_("Unknown timezone %(name)r.") % {"name": self.timezone}) from None
        return self

    def utc_bounds(self) -> tuple[datetime, datetime]:
        """[start of the first day, start of the day after the last) as aware datetimes.

        "A day" is a day in ``timezone``: in Kyiv (UTC+2 in winter) 1 January starts at
        2025-12-31 22:00 UTC. Passing exact instants keeps the SQL a simple range on paid_at.
        """
        tz = zoneinfo.ZoneInfo(self.timezone)
        return (
            datetime.combine(self.start, time.min, tzinfo=tz),
            datetime.combine(self.end + timedelta(days=1), time.min, tzinfo=tz),
        )


class DailySales(BaseModel):
    model_config = ConfigDict(frozen=True)

    day: date
    orders: int
    revenue: Decimal
    discounts: Decimal


class SalesSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    orders: int
    revenue: Decimal
    discounts: Decimal
    average_order: Decimal


class ProductSales(BaseModel):
    model_config = ConfigDict(frozen=True)

    product_id: int
    sku: str
    name: str
    units: int
    orders: int
    revenue: Decimal


class StockLevel(BaseModel):
    model_config = ConfigDict(frozen=True)

    product_id: int
    sku: str
    name: str
    on_hand: int
    reserved: int
    available: int
