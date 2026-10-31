"""Reporting views: the stable, read-only shape that report queries use.

Reports never read the apps' tables directly. These views decide once what counts as a sale
(orders that are paid, shipped or delivered, dated by when they were paid; cancelled and
refunded orders are not sales) and how stock is summed up, so every report agrees.

Raw SQL, because Django cannot express views (decision D19), written as a reversible RunSQL
(D5). A later migration that changes a table used here must drop and re-create the view.
"""

from django.db import migrations

# Written out in full (no string formatting of SQL, CLAUDE.md section 3).
CREATE_SQL = """
CREATE VIEW reporting_sales_orders AS
SELECT o.id AS order_id,
       o.number AS order_number,
       o.paid_at,
       o.subtotal,
       o.discount_total,
       o.total
FROM orders_order AS o
WHERE o.status IN ('paid', 'shipped', 'delivered')
  AND o.paid_at IS NOT NULL;

CREATE VIEW reporting_sales_lines AS
SELECT o.id AS order_id,
       o.paid_at,
       i.product_id,
       i.sku,
       i.product_name,
       i.quantity,
       i.line_total
FROM orders_order AS o
JOIN orders_orderitem AS i ON i.order_id = o.id
WHERE o.status IN ('paid', 'shipped', 'delivered')
  AND o.paid_at IS NOT NULL;

CREATE VIEW reporting_stock_levels AS
SELECT p.id AS product_id,
       p.sku,
       p.name,
       p.is_active,
       COALESCE(s.on_hand, 0) AS on_hand,
       COALESCE(s.reserved, 0) AS reserved,
       COALESCE(s.on_hand - s.reserved, 0) AS available
FROM catalog_product AS p
LEFT JOIN inventory_stockitem AS s ON s.product_id = p.id;
"""

DROP_SQL = """
DROP VIEW reporting_stock_levels;
DROP VIEW reporting_sales_lines;
DROP VIEW reporting_sales_orders;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("reports", "0001_initial"),
        ("orders", "0003_shipping_statuses_and_staff_permissions"),
        ("inventory", "0003_stockmovement_return_kind"),
        ("catalog", "0002_product_image"),
    ]

    operations = [
        migrations.RunSQL(sql=CREATE_SQL, reverse_sql=DROP_SQL),
    ]
