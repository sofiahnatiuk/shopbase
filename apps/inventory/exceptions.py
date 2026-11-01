"""Inventory errors."""

from uuid import UUID

from apps.common.exceptions import ShopBaseError


class InsufficientStockError(ShopBaseError):
    """Some requested quantities are not available. Nothing was reserved."""

    def __init__(self, shortages: dict[int, int]) -> None:
        # product id -> units still available (may be 0)
        self.shortages = shortages
        super().__init__(f"Not enough stock for products {sorted(shortages)}.")


class ReservationNotFoundError(ShopBaseError):
    """No reservation has this token."""

    def __init__(self, token: UUID) -> None:
        self.token = token
        super().__init__(f"No reservation with token {token}.")


class ReservationNotActiveError(ShopBaseError):
    """The reservation was already released or expired, so its units may be sold elsewhere."""

    def __init__(self, token: UUID, status: str) -> None:
        self.token = token
        self.status = status
        super().__init__(f"Reservation {token} is {status}, not active.")


class StockAdjustmentError(ShopBaseError):
    """A stock change would leave fewer units on hand than are reserved, or below zero."""
