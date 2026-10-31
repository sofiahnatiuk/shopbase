from apps.common.exceptions import ShopBaseError


class ProductUnavailableError(ShopBaseError):
    """The product does not exist or is no longer sold."""


class CartItemNotFoundError(ShopBaseError):
    """The product is not in this customer's cart."""


class NotEnoughStockError(ShopBaseError):
    def __init__(self, available: int) -> None:
        self.available = available
        super().__init__(f"Only {available} available.")


class CartLimitError(ShopBaseError):
    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"At most {limit} units per product.")
