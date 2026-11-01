"""Report queries: hand-written SQL run through SQLAlchemy Core (D5).

They read only the reporting views (migration 0002) and use bound parameters (``:name``)
for every value, never string formatting. ``reports`` imports no other app's code; only the
shared helpers in ``apps.common``.
"""

from decimal import Decimal

from sqlalchemy import text

from apps.common.money import to_money
from infrastructure.database.engine import get_engine

from .schemas import DailySales, ProductSales, ReportRange, SalesSummary, StockLevel

# Every day of the range appears, also days without sales: generate_series makes the list of
# days, and the LEFT JOIN fills in zeros where there were no orders. Orders are grouped by the
# day they were paid on in the report's timezone (AT TIME ZONE turns the stored UTC instant
# into local wall-clock time).
DAILY_SALES_SQL = text(
    """
    WITH days AS (
        SELECT generate_series(
                   CAST(:first_day AS date), CAST(:last_day AS date), interval '1 day'
               )::date AS day
    ),
    sales AS (
        SELECT (paid_at AT TIME ZONE :tz)::date AS day,
               COUNT(*) AS orders,
               SUM(total) AS revenue,
               SUM(discount_total) AS discounts
        FROM reporting_sales_orders
        WHERE paid_at >= :since AND paid_at < :until
        GROUP BY 1
    )
    SELECT days.day,
           COALESCE(sales.orders, 0) AS orders,
           COALESCE(sales.revenue, 0) AS revenue,
           COALESCE(sales.discounts, 0) AS discounts
    FROM days
    LEFT JOIN sales ON sales.day = days.day
    ORDER BY days.day
    """
)

# Products ranked by revenue in the period. The name shown is the one the product was most
# recently sold under (order lines keep the name at the time of sale).
TOP_PRODUCTS_SQL = text(
    """
    SELECT product_id,
           sku,
           (ARRAY_AGG(product_name ORDER BY paid_at DESC))[1] AS name,
           SUM(quantity) AS units,
           COUNT(DISTINCT order_id) AS orders,
           SUM(line_total) AS revenue
    FROM reporting_sales_lines
    WHERE paid_at >= :since AND paid_at < :until
    GROUP BY product_id, sku
    ORDER BY revenue DESC, units DESC, sku
    LIMIT :limit
    """
)

LOW_STOCK_SQL = text(
    """
    SELECT product_id, sku, name, on_hand, reserved, available
    FROM reporting_stock_levels
    WHERE is_active AND available <= :threshold
    ORDER BY available, sku
    """
)


def daily_sales(period: ReportRange) -> list[DailySales]:
    """Orders, revenue and discounts for every day of ``period``, days without sales included."""
    since, until = period.utc_bounds()
    params = {
        "first_day": period.start,
        "last_day": period.end,
        "tz": period.timezone,
        "since": since,
        "until": until,
    }
    with get_engine().connect() as connection:
        rows = connection.execute(DAILY_SALES_SQL, params).mappings()
        return [DailySales.model_validate(dict(row)) for row in rows]


def summarize(days: list[DailySales]) -> SalesSummary:
    """Totals of a daily sales list, with the average order value."""
    orders = sum(day.orders for day in days)
    revenue = sum((day.revenue for day in days), Decimal(0))
    return SalesSummary(
        orders=orders,
        revenue=to_money(revenue),
        discounts=to_money(sum((day.discounts for day in days), Decimal(0))),
        average_order=to_money(revenue / orders) if orders else to_money(0),
    )


def top_products(period: ReportRange, limit: int = 20) -> list[ProductSales]:
    """The best-selling products in ``period`` by revenue, at most ``limit``."""
    since, until = period.utc_bounds()
    with get_engine().connect() as connection:
        rows = connection.execute(
            TOP_PRODUCTS_SQL, {"since": since, "until": until, "limit": limit}
        ).mappings()
        return [ProductSales.model_validate(dict(row)) for row in rows]


def low_stock(threshold: int) -> list[StockLevel]:
    """Active products with at most ``threshold`` units available, fewest first."""
    with get_engine().connect() as connection:
        rows = connection.execute(LOW_STOCK_SQL, {"threshold": threshold}).mappings()
        return [StockLevel.model_validate(dict(row)) for row in rows]
