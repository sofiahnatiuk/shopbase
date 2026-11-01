"""Read queries for stock."""

from dataclasses import dataclass

from django.conf import settings
from django.db import connection
from django.db.models import F

from .models import Reservation, StockItem

# Up to this many available units, the shop shows "Only N left" (also the low stock report).
LOW_STOCK_LEVEL = settings.SHOP_LOW_STOCK_LEVEL


def available_quantities(product_ids) -> dict[int, int]:
    """Product id -> units available to reserve, in one query. Products without stock get 0."""
    found = dict(
        StockItem.objects.filter(product_id__in=product_ids)
        .annotate(free=F("on_hand") - F("reserved"))
        .values_list("product_id", "free")
    )
    return {product_id: found.get(product_id, 0) for product_id in product_ids}


@dataclass(frozen=True)
class Mismatch:
    """A stock figure that does not match what the ledger and reservations say it should be."""

    product_id: int
    field: str  # "on_hand" or "reserved"
    stored: int
    expected: int


# The ledger must explain every stock item: the sum of its movements' deltas equals the
# stored quantities. GROUP BY the stock item, HAVING keeps only the ones that disagree.
_LEDGER_SQL = """
    SELECT s.product_id,
           s.on_hand,
           COALESCE(SUM(m.on_hand_delta), 0) AS ledger_on_hand,
           s.reserved,
           COALESCE(SUM(m.reserved_delta), 0) AS ledger_reserved
    FROM inventory_stockitem AS s
    LEFT JOIN inventory_stockmovement AS m ON m.stock_item_id = s.id
    GROUP BY s.id, s.product_id, s.on_hand, s.reserved
    HAVING s.on_hand <> COALESCE(SUM(m.on_hand_delta), 0)
        OR s.reserved <> COALESCE(SUM(m.reserved_delta), 0)
    ORDER BY s.product_id
"""

# "reserved" must equal the units of the product's active reservations.
_RESERVED_SQL = """
    SELECT s.product_id, s.reserved, COALESCE(SUM(r.quantity), 0) AS held
    FROM inventory_stockitem AS s
    LEFT JOIN inventory_reservation AS r
           ON r.product_id = s.product_id AND r.status = %s
    GROUP BY s.id, s.product_id, s.reserved
    HAVING s.reserved <> COALESCE(SUM(r.quantity), 0)
    ORDER BY s.product_id
"""


def stock_mismatches() -> list[Mismatch]:
    """Stock items whose stored quantities disagree with the ledger or the reservations.

    Should always be empty; anything else means data was changed outside services.py.
    """
    mismatches = []
    with connection.cursor() as cursor:
        cursor.execute(_LEDGER_SQL)
        for product_id, on_hand, ledger_on_hand, reserved, ledger_reserved in cursor.fetchall():
            if on_hand != ledger_on_hand:
                mismatches.append(Mismatch(product_id, "on_hand", on_hand, ledger_on_hand))
            if reserved != ledger_reserved:
                mismatches.append(Mismatch(product_id, "reserved", reserved, ledger_reserved))

        cursor.execute(_RESERVED_SQL, [Reservation.Status.ACTIVE.value])
        for product_id, reserved, held in cursor.fetchall():
            mismatches.append(Mismatch(product_id, "reserved vs reservations", reserved, held))
    return mismatches
