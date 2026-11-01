"""Cart errors. The views turn them into translated messages for the customer."""

from apps.common.exceptions import ShopBaseError


class ProductUnavailableError(ShopBaseError):
    """The product does not exist or is no longer sold."""


class CartItemNotFoundError(ShopBaseError):
    """The product is not in this customer's cart."""


class NotEnoughStockError(ShopBaseError):
    """Fewer units are available than the customer asked for (``available`` says how many)."""

    def __init__(self, available: int) -> None:
        self.available = available
        super().__init__(f"Only {available} available.")


class CartLimitError(ShopBaseError):
    """More than ``CART_MAX_QUANTITY`` units of one product were asked for."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"At most {limit} units per product.")
