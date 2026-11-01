"""Catalog errors."""

from apps.common.exceptions import ShopBaseError


class ProductDataError(ShopBaseError):
    """Product data that cannot be saved, e.g. a new product without a price."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")
